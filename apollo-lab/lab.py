"""APOLLO optimisation pipeline: decision quality per joule.

Stages, cheapest first. Only candidates that pass one stage reach the next.
  positions  build the position set, split train/val/test by source game
  trace      record what single-thread Stockfish knows after every iteration
  truth      price moves with a deep search (cached, reused by every stage)
  screen     stage 1: evaluate hundreds of stopping rules offline on traces
  bench      stage 2: fixed-position benchmark, measured joules and regret
  match      stage 3: short match on one game at a time (no CPU competition)
  board      rebuild LEADERBOARD.md from data/leaderboard.jsonl

Every heavy command takes one lock, so experiments never run at the same
time, and energy measurements wait until the rest of the Mac is quiet.
Standard library only.  Example:
  python3 lab.py positions --games ../runs/*.jsonl --count 3000
  python3 lab.py trace --split train --limit 1500
  python3 lab.py screen
  python3 lab.py bench configs/sf_grid.json --split val --limit 150
"""
import argparse, bisect, fcntl, glob, hashlib, json, math, os, random, re, subprocess, sys, time
from contextlib import contextmanager

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import energy
from arena import Engine, Referee

DATA = os.environ.get("APOLLO_LAB_DATA", os.path.join(HERE, "data"))
ROOT = os.path.dirname(HERE)
STOCKFISH = os.environ.get("APOLLO_STOCKFISH", os.path.join(ROOT, "src", "stockfish"))
TRUTH_NODES = int(os.environ.get("APOLLO_TRUTH_NODES", 2_000_000))
TRACE_NODES = int(os.environ.get("APOLLO_TRACE_NODES", 1_000_000))
MIN_STOP_DEPTH = 8  # no stopping rule may act on a shallower search, so shallower moves need no price

# ---------------------------------------------------------------- utilities
def path(name): os.makedirs(DATA, exist_ok=True); return os.path.join(DATA, name)
def read(name):
    p = path(name); out = []
    if os.path.exists(p):
        for l in open(p):
            try: out.append(json.loads(l))
            except ValueError: pass  # a line cut short by an interrupted run
    return out
def append(name, rec):
    with open(path(name), "a") as f: f.write(json.dumps(rec) + "\n")

@contextmanager
def lock(what):
    """One heavy experiment at a time, machine-wide."""
    f = open(path(".lock"), "w")
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: sys.exit(f"another experiment holds the lab lock; not starting {what}")
    try: yield
    finally: fcntl.flock(f, fcntl.LOCK_UN)

def sh(cmd):
    """Run a small system query; never let a stuck one hang an experiment."""
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except subprocess.TimeoutExpired: return ""

def conditions():
    b, g = sh(["pmset", "-g", "batt"]), sh(["pmset", "-g"])
    t = sh(["notifyutil", "-g", "com.apple.system.thermalpressurelevel"])
    m = re.search(r"(\d+)%", b); lp = re.search(r"lowpowermode\s+(\d)", g)
    return {"ac": "AC Power" in b, "battery": int(m.group(1)) if m else None,
            "low_power": lp.group(1) == "1" if lp else None,
            "thermal": int(t.split()[-1]) if t.split() else None}

def other_cpu(exclude=()):
    """CPU used by everything except our engines, in % of one core (ps averages ~1 min)."""
    out = sh(["ps", "-A", "-o", "pid=,ppid=,%cpu="])
    if not out: return 999.0  # unknown: treat as busy
    rows = [l.split() for l in out.splitlines()]
    mine = {os.getpid(), os.getppid(), *exclude}
    for _ in range(3): mine |= {int(p) for p, pp, _ in rows if int(pp) in mine}  # our engines and their children
    return sum(float(c) for p, _, c in rows if int(p) not in mine)

def cpu_seconds():
    """CPU seconds used so far by each process outside our own tree."""
    out = sh(["ps", "-A", "-o", "pid=,ppid=,time="])
    rows = [l.split() for l in out.splitlines() if len(l.split()) == 3]
    mine = {os.getpid(), os.getppid()}
    for _ in range(3): mine |= {int(p) for p, pp, _ in rows if int(pp) in mine}
    secs = lambda t: sum(float(x) * 60 ** i for i, x in enumerate(reversed(t.split(":"))))
    return {int(p): secs(t) for p, _, t in rows if int(p) not in mine}

def background(before, after, seconds):
    """Average CPU used by other programs between two cpu_seconds() snapshots, in % of one core."""
    used = sum(max(0.0, t - before.get(p, 0.0)) for p, t in after.items())
    return 100 * used / max(seconds, 1e-6)

def wait_quiet(exclude=(), limit=60.0, patience=900):
    """Wait until other programs are idle and the Mac is not under thermal pressure."""
    t0 = time.time()
    while (load := other_cpu(exclude)) > limit or (conditions()["thermal"] or 0) > 0:
        if time.time() - t0 > patience: return load, False
        print(f"  waiting: other programs {load:.0f}% CPU (limit {limit:.0f}%), thermal {conditions()['thermal']}", flush=True)
        time.sleep(20)
    return load, True

def git_rev():
    return sh(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"]).strip()

def mean_ci(xs, n=1000, seed=1):
    if not xs: return 0, 0, 0
    rng = random.Random(seed); m = sum(xs) / len(xs)
    bs = sorted(sum(rng.choices(xs, k=len(xs))) / len(xs) for _ in range(n))
    return m, bs[int(.025 * n)], bs[int(.975 * n)]

INFO = re.compile(r"^info depth (\d+) .*?score (cp|mate) (-?\d+)( lowerbound| upperbound)?(?: wdl (\d+) (\d+) (\d+))? .*?nodes (\d+).*? pv (\S+)")
TRACE = re.compile(r"trace depth (\d+) nodes (\d+) effort (\d+) entropy (\d+) stable (-?\d+) changes (\d+) legal (\d+)")

def parse_search(lines):
    """Exact (non-bound) iteration results, joined with trace lines when present."""
    its, last = [], None
    for l in lines:
        m = INFO.match(l)
        if m and not m.group(4):
            v = int(m.group(3))
            w, dr, ls = (int(m.group(k)) if m.group(k) else 0 for k in (5, 6, 7))
            last = {"d": int(m.group(1)), "cp": v if m.group(2) == "cp" else (20000 if v > 0 else -20000),
                    "w": w, "l": ls, "e": (w + dr / 2) / 1000 if m.group(5) else None,
                    "n": int(m.group(8)), "m": m.group(9)}
        t = TRACE.search(l)
        if t and last and last["d"] == int(t.group(1)):
            its.append(dict(last, n=int(t.group(2)), eff=int(t.group(3)) / 1000, H=int(t.group(4)) / 1000,
                            st=int(t.group(5)), ch=int(t.group(6)), legal=int(t.group(7))))
    return its, last

def phase_of(fen, ply):
    npm = sum({"n": 3, "b": 3, "r": 5, "q": 9}.get(c, 0) for c in fen.split()[0].lower())
    return "end" if npm <= 26 else "open" if ply < 20 else "mid"

# ---------------------------------------------------------------- positions
def cmd_positions(a):
    """Positions from played games, deduplicated; split by source game so no
    game contributes to two splits (positions of one game are correlated)."""
    book = [l.strip() for l in open(os.path.join(HERE, "openings.txt"))]
    have = {p["fen4"] for p in read("positions.jsonl")}
    ref, rng, added = Referee(STOCKFISH), random.Random(a.seed), 0
    games = [(f, json.loads(l)) for f in a.games for l in open(f)]
    rng.shuffle(games)
    per_game = max(1, math.ceil(a.count / max(1, len(games))) + 1)
    for f, g in games:
        if added >= a.count: break
        mv = [x[0] for x in g["log"]]
        for ply in sorted(rng.sample(range(len(mv)), min(per_game, len(mv)))):
            pos = book[g["pair"] % len(book)] + (" moves " + " ".join(mv[:ply]) if ply else "")
            fen, chk, n = ref.state(pos)
            fen4 = " ".join(fen.split()[:4])
            if n == 0 or fen4 in have: continue
            have.add(fen4); added += 1
            key = f"{os.path.basename(f)}:{g['pair']}"
            s = int(hashlib.sha1(key.encode()).hexdigest(), 16) % 10
            split = "train" if s < 6 else "val" if s < 8 else "test"
            append("positions.jsonl", {"id": hashlib.sha1(fen4.encode()).hexdigest()[:12], "fen": fen, "fen4": fen4,
                                       "ply": ply + 8, "legal": n, "phase": phase_of(fen, ply + 8), "split": split, "src": key})
    ref.e.quit()
    P = read("positions.jsonl")
    print(f"added {added}; total {len(P)}:", {s: sum(p['split'] == s for p in P) for s in ("train", "val", "test")},
          {s: sum(p['phase'] == s for p in P) for s in ("open", "mid", "end")})

def positions(split, limit=None, seed=0):
    P = [p for p in read("positions.jsonl") if split in (None, "all", p["split"]) and not p.get("legacy")]
    random.Random(seed).shuffle(P)
    return P[:limit] if limit else P

# ---------------------------------------------------------------- traces & truth
def run_parallel(jobs, workers, fn, make_engine):
    """Run fn(engine, job) over jobs with `workers` single-thread engines."""
    import threading, queue
    q = queue.Queue(); [q.put(j) for j in jobs]; err = []
    def work():
        e = make_engine()
        try:
            while True:
                try: j = q.get_nowait()
                except queue.Empty: break
                try: fn(e, j)
                except Exception as x:  # failure detection: log, restart engine, continue
                    err.append((j, repr(x))); e.quit(); e = make_engine()
        finally: e.quit()
    th = [threading.Thread(target=work) for _ in range(workers)]; [t.start() for t in th]; [t.join() for t in th]
    for j, x in err[:5]: print("  failed:", x)
    return err

def lab_engine(): return Engine([STOCKFISH], {"Hash": 64, "Threads": 1, "UCI_ShowWDL": "true", "Trace": "true"})

def cmd_trace(a):
    done = {t["id"] for t in read("traces.jsonl")}
    todo = [p for p in positions(a.split, a.limit) if p["id"] not in done]
    print(f"tracing {len(todo)} positions at {TRACE_NODES} nodes with {a.workers} workers")
    import threading; lk = threading.Lock()
    def one(e, p):
        e.tx("ucinewgame"); e.ready(); e.tx("position fen " + p["fen"]); e.tx(f"go nodes {TRACE_NODES}")
        its, _ = parse_search(e.until("bestmove"))
        with lk: append("traces.jsonl", {"id": p["id"], "nodes": TRACE_NODES, "it": its})
    with lock("trace"): run_parallel(todo, a.workers, one, lab_engine)
    need_truth(a.workers)

class Truth:
    """Cache of deep-search values, keyed by (position, move). '*' = the engine's own best."""
    def __init__(self):
        self.v = {}
        for r in read("truth.jsonl"):
            if r["nodes"] == TRUTH_NODES: self.v[(r["fen4"], r["m"])] = r["e"]
    def regret(self, fen, m):
        f4 = " ".join(fen.split()[:4])
        if (f4, m) not in self.v: return None
        best = max(v for (f, _), v in self._by(f4))
        return best - self.v[(f4, m)]
    def _by(self, f4):
        if not hasattr(self, "_idx"):
            self._idx = {}
            for (f, m), v in self.v.items(): self._idx.setdefault(f, []).append(((f, m), v))
        return self._idx.get(f4, [])
    def missing(self, fen, moves):
        f4 = " ".join(fen.split()[:4])
        return [m for m in ["*", *moves] if (f4, m) not in self.v]

def need_truth(workers, extra=()):
    """Compute truth for every move any trace or bench run has played."""
    T, P = Truth(), {p["id"]: p for p in read("positions.jsonl")}
    jobs = []
    for t in read("traces.jsonl"):
        p = P.get(t["id"])
        if p and "regret" not in t:
            jobs += [(p["fen"], m) for m in T.missing(p["fen"], sorted({x["m"] for x in t["it"] if x["d"] >= MIN_STOP_DEPTH}))]
    for fen, m in extra: jobs += [(fen, mm) for mm in T.missing(fen, [m])]
    jobs = sorted(set(jobs))
    if not jobs: return
    print(f"computing {len(jobs)} truth values at {TRUTH_NODES} nodes")
    import threading; lk = threading.Lock()
    def one(e, job):
        fen, m = job
        e.tx("ucinewgame"); e.ready(); e.tx("position fen " + fen)
        e.tx(f"go nodes {TRUTH_NODES}" + ("" if m == "*" else f" searchmoves {m}"))
        _, last = parse_search(e.until("bestmove"))
        if last is None: raise RuntimeError("no score for " + fen + " " + m)
        f4 = " ".join(fen.split()[:4])
        with lk:
            append("truth.jsonl", {"fen4": f4, "m": m, "e": last["e"], "nodes": TRUTH_NODES})
            if m == "*": append("truth.jsonl", {"fen4": f4, "m": last["m"], "e": last["e"], "nodes": TRUTH_NODES})
    run_parallel(jobs, workers, one, lambda: Engine([STOCKFISH], {"Hash": 64, "Threads": 1, "UCI_ShowWDL": "true"}))

# ---------------------------------------------------------------- stage 1: stopping rules
def clamp(x, lo, hi): return max(lo, min(hi, x))
def lerp(x, x0, x1, y0, y1): return y0 + (x - x0) * (y1 - y0) / (x1 - x0)

def features(trace, regret):
    """Per iteration: nodes, regret of the move held, Stockfish's own time multiplier
    (reconstructed from its time manager), and candidate signals."""
    out, tot, prev = [], 0.0, 0
    for i, x in enumerate(trace):
        tot = tot / 2 + max(0, x["ch"] - prev); prev = x["ch"]
        tr = clamp(lerp(x["st"], 4.96, 18.79, .639, 1.712), .629, 1.544)
        old = trace[max(0, i - 4)]
        fall = clamp((11.48 + 3.3 * (old["cp"] - x["cp"])) / 100, .576, 1.728) if abs(x["cp"]) < 10000 else .576
        sf = fall * (1.468 + 1.0) / (2.284 * tr) * (1.077 + 2.229 * tot) * clamp(lerp(x["eff"], .758, 1.0451, .969, .714), .693, .838)
        w, l = x["w"] / 1000, x["l"] / 1000
        out.append({"n": x["n"], "r": regret.get(x["m"]), "sf": sf, "d": x["d"], "st": x["st"], "eff": x["eff"],
                    "H": x["H"], "stakes": w * (1 - w) + l * (1 - l), "acp": abs(x["cp"]), "legal": x["legal"],
                    "tot": tot, "dcp": abs(x["cp"] - trace[i - 1]["cp"]) if i else 0})
    out = [o for o in out if o["d"] >= MIN_STOP_DEPTH] or out[-1:]
    final = out[-1]["r"] if out else 0
    for o in out: o["y"] = 1.0 if o["r"] <= final + 0.001 else 0.0  # stopping here loses nothing
    return out

# ---- a learned predictor: "is the move held now already as good as the final one?"
def fvec(x):
    return [1.0, math.log2(max(x["n"], 1)) / 10, x["d"] / 20, min(x["st"], 20) / 10, x["eff"], x["H"] / 3,
            math.log(x["sf"]), x["stakes"] * 4, min(x["acp"], 1000) / 300, math.log2(max(x["legal"], 1)) / 5,
            min(x["tot"], 4) / 2, min(x["dcp"], 300) / 100]

def fit_logistic(data, l2=1.0, iters=12):
    """Newton's method (IRLS) for logistic regression; plain Python, 12 features."""
    rows = [(fvec(x), x["y"]) for its in data for x in its]
    k = len(rows[0][0]); w = [0.0] * k
    for _ in range(iters):
        H = [[l2 * (i == j) for j in range(k)] for i in range(k)]; g = [l2 * w[i] for i in range(k)]
        for f, y in rows:
            z = sum(a * b for a, b in zip(w, f)); p = 1 / (1 + math.exp(-max(-30, min(30, z)))); q = p * (1 - p)
            for i in range(k):
                g[i] += (p - y) * f[i]; fi = q * f[i]; Hi = H[i]
                for j in range(i, k): Hi[j] += fi * f[j]
        for i in range(k):
            for j in range(i): H[i][j] = H[j][i]
        # solve H d = g by Gaussian elimination
        A = [H[i][:] + [g[i]] for i in range(k)]
        for c in range(k):
            piv = max(range(c, k), key=lambda r: abs(A[r][c])); A[c], A[piv] = A[piv], A[c]
            for r_ in range(k):
                if r_ != c:
                    f_ = A[r_][c] / A[c][c]
                    for j in range(c, k + 1): A[r_][j] -= f_ * A[c][j]
        w = [w[i] - A[i][k] / A[i][i] for i in range(k)]
    return w

def predict(w, x):
    z = sum(a * b for a, b in zip(w, fvec(x))); return 1 / (1 + math.exp(-max(-30, min(30, z))))

def curve(data, g, mind, tfun=None):
    """Exact nodes-vs-regret curve of rule 'stop when nodes > B * sf * g' over all B.
    Each position stops at the first iteration whose threshold exceeds B; the
    record thresholds give a step function, merged across positions."""
    events, n0, r0 = [], 0.0, 0.0
    for its in data:
        best, first = -1.0, True
        for k, x in enumerate(its):
            last = k == len(its) - 1
            t = math.inf if last else ((tfun(x) if tfun else x["n"] / max(1e-9, x["sf"] * g(x))) if x["d"] >= mind else -1.0)
            if t > best:
                if first: n0 += x["n"]; r0 += x["r"]; first = False
                else: events.append((best, x["n"] - pn, x["r"] - pr))
                best, pn, pr = t, x["n"], x["r"]
    events.sort(key=lambda e: e[0]); N = len(data)
    xs, ys, n, r = [n0 / N], [r0 / N], n0, r0
    for _, dn, dr in events:
        n += dn; r += dr; xs.append(n / N); ys.append(r / N)
    return xs, ys

def at(xs, ys, target):
    i = bisect.bisect_left(xs, target)
    if i <= 0: return ys[0]
    if i >= len(xs): return ys[-1]
    f = (target - xs[i - 1]) / max(1e-9, xs[i] - xs[i - 1]); return ys[i - 1] + f * (ys[i] - ys[i - 1])

def nodes_for(xs, ys, regret):
    """Fewest average nodes at which the rule's regret falls to `regret` and stays there."""
    for i in range(len(xs)):
        if ys[i] <= regret: return xs[i]
    return math.inf

def rule_set():
    R = {"stockfish": (lambda x: 1.0)}
    for a in (.1, .2, .3, .5, .8):
        for lo in (.2, .4, .6):
            for hi in (1.0, 1.5):
                R[f"stakes a={a} [{lo},{hi}]"] = lambda x, a=a, lo=lo, hi=hi: clamp((max(x["stakes"], 1e-3) / .05) ** a, lo, hi)
    for b in (-.6, -.3, -.15, .15, .3, .6):
        R[f"entropy b={b}"] = lambda x, b=b: math.exp(b * (x["H"] - 1.3))
        for a in (.2, .3, .5):
            R[f"stakes a={a} [.4,1] x entropy b={b}"] = lambda x, a=a, b=b: clamp((max(x["stakes"], 1e-3) / .05) ** a, .4, 1) * math.exp(b * (x["H"] - 1.3))
    for k in (.5, 1, 2):
        R[f"effort k={k}"] = lambda x, k=k: (1.4 - x["eff"]) ** k
    for T in (300, 500, 800):
        for f in (.1, .3, .5):
            R[f"decided |cp|>{T} x{f}"] = lambda x, T=T, f=f: f if x["acp"] > T else 1.0
            R[f"decided |cp|>{T} x{f} + stakes .3"] = lambda x, T=T, f=f: (f if x["acp"] > T else 1.0) * clamp((max(x["stakes"], 1e-3) / .05) ** .3, .4, 1)
    for s in (4, 8, 12):
        for f in (.3, .6):
            R[f"stable>={s} x{f}"] = lambda x, s=s, f=f: f if x["st"] >= s else 1.0
    R["few legal moves (<=3) x0.3"] = lambda x: .3 if x["legal"] <= 3 else 1.0
    return R

def load_stage1(split):
    T, P = Truth(), {p["id"]: p for p in read("positions.jsonl") if p["split"] == split}
    data = []
    for t in read("traces.jsonl"):
        p = P.get(t["id"])
        if not p or not t["it"]: continue
        reg = t.get("regret") or {m: T.regret(p["fen"], m) for m in {x["m"] for x in t["it"] if x["d"] >= MIN_STOP_DEPTH}}
        if None in reg.values() or not reg: continue
        data.append(features(t["it"], reg))
    return data

LEVELS = (20_000, 60_000, 200_000)

def score_rule(data, g, mind, base):
    xs, ys = curve(data, g[0], mind, g[1]) if isinstance(g, tuple) else curve(data, g, mind)
    return [at(xs, ys, L) - at(*base, L) for L in LEVELS], (xs, ys)

def cmd_screen(a):
    tr, va, te = (load_stage1(s) for s in ("train", "val", "test"))
    print(f"positions with complete traces: train {len(tr)}, val {len(va)}, test {len(te)}")
    R = rule_set()
    t0 = time.time(); w = fit_logistic(tr)
    rows = [(predict(w, x), x["y"]) for its in va for x in its]; rows.sort()
    pos = sum(y for _, y in rows); rank = sum(i for i, (_, y) in enumerate(rows, 1) if y)
    auc = (rank - pos * (pos + 1) / 2) / max(1, pos * (len(rows) - pos))
    print(f"finality predictor fitted on train in {time.time()-t0:.0f}s; validation AUC {auc:.3f} (0.5 = guessing)")
    print("  weights:", " ".join(f"{n}={v:+.2f}" for n, v in zip(
        "bias log2n depth stable effort entropy log(sf) stakes |cp| log2legal changes dcp".split(), w)))
    def logit(x): p_ = min(max(predict(w, x), 1e-4), 1 - 1e-4); return math.log(p_ / (1 - p_))
    for k in (.25, .5, 1, 2):
        R[f"predictor x stockfish k={k}"] = lambda x, k=k: clamp(math.exp(-k * logit(x)), .05, 3)
    R["predictor alone (stop when p > B)"] = (None, lambda x: predict(w, x))
    base = {s: curve(d, R["stockfish"], a.mind) for s, d in (("tr", tr), ("va", va), ("te", te))}
    # Upper bound for ANY stopping rule: stop at the first iteration already holding the final move.
    for name, d in (("train", tr),):
        orc = sum(next(x["n"] for x in its if x["r"] <= its[-1]["r"] + 1e-9) for its in d) / len(d)
        full = sum(its[-1]["n"] for its in d) / len(d)
        print(f"oracle: same moves as a {full:,.0f}-node search with {orc:,.0f} nodes on average -> at most {full/orc:.1f}x from stopping alone")
    print("\nregret (game points x1000) of Stockfish's rule by average nodes:",
          ", ".join(f"{L//1000}k {1000*at(*base['tr'], L):.2f}" for L in LEVELS))
    ranked = []
    for name, g in R.items():
        d, _ = score_rule(tr, g, a.mind, base["tr"]); ranked.append((sum(d) / len(d), name, d))
    ranked.sort()
    print(f"\nstage 1 (train): {len(R)} rules screened; best 10 (negative = less regret than Stockfish at equal nodes):")
    for m, name, d in ranked[:10]: print(f"  {1000*m:+6.2f}  {name:40s}", " ".join(f"{1000*x:+.2f}" for x in d))
    top = [n for _, n, _ in ranked[:a.top] if n != "stockfish"]
    rng = random.Random(5); finalists = []
    print("\nvalidation (95% bootstrap interval of mean difference over the three levels):")
    for name in top:
        diffs = []
        for _ in range(200):
            s = [va[rng.randrange(len(va))] for _ in va]
            d, _ = score_rule(s, R[name], a.mind, curve(s, R["stockfish"], a.mind)); diffs.append(sum(d) / len(d))
        diffs.sort(); lo, hi = diffs[5], diffs[194]
        d, _ = score_rule(va, R[name], a.mind, base["va"]); m = sum(d) / len(d)
        print(f"  {1000*m:+6.2f} [{1000*lo:+.2f}, {1000*hi:+.2f}]  {name}")
        if hi < 0: finalists.append((m, name))
        else: board_add({"stage": "1-offline", "name": name, "split": "val", "positions": len(va), "status": "rejected",
                         "regret_change_x1000": round(1000 * m, 2), "ci95": [round(1000 * lo, 2), round(1000 * hi, 2)]}, quiet=True)
    finalists.sort()
    for m, name in finalists[:1] or [(0, None)]:
        if not name: print("\nno rule beat Stockfish's own rule on validation; nothing reaches the test set"); break
        d, (xs, ys) = score_rule(te, R[name], a.mind, base["te"])
        sav = []
        for L in LEVELS:
            r_sf = at(*base["te"], L); n_rule = nodes_for(xs, ys, r_sf); sav.append(L / n_rule if n_rule else 0)
        print(f"\nheld-out test, '{name}': regret change", " ".join(f"{1000*x:+.2f}" for x in d),
              "| node-efficiency at equal regret:", " ".join(f"{s:.2f}x" for s in sav))
        board_add({"stage": "1-offline", "name": name, "split": "test", "positions": len(te), "status": "passed",
                   "regret_change_x1000": [round(1000 * x, 3) for x in d], "efficiency_x": [round(s, 2) for s in sav],
                   "levels": LEVELS})

# ---------------------------------------------------------------- stage 2: fixed-position energy benchmark
def wait_for_power(a):
    """Energy results depend on the power source, so never mix them: wait for mains power."""
    t0 = time.time()
    while not (cond := conditions())["ac"] and not a.allow_battery:
        if time.time() - t0 > a.power_patience:
            sys.exit("still on battery; stopping. Measured points are saved; rerun the same command to resume.")
        print(f"  paused: on battery ({cond['battery']}%); waiting for mains power", flush=True); time.sleep(30)
    return cond

def cmd_bench(a):
    """Measured joules and decision regret for engine configurations, one search at a time.
    Every configuration/budget is saved as soon as it is measured; rerunning resumes."""
    configs = json.load(open(a.configs)); P = positions(a.split, a.limit, seed=11)
    tag = f"{a.split}:{len(P)}:p2"  # p2: background load measured per block of searches; noisy blocks redone
    done = {(m["name"], m["budget"]) for m in read("bench_runs.jsonl") if m["set"] == tag}
    with lock("bench"):
        for c in configs:
            for budget in c.get("budgets", [c.get("budget")]):
                if (c["name"], budget) in done: continue
                cond = wait_for_power(a)
                e = Engine(c.get("prefix", []) + [c.get("cmd", STOCKFISH)], {"UCI_ShowWDL": "true", **c.get("opts", {})})
                load, ok = wait_quiet([e.pid], a.max_load)
                if not ok: print("  machine never became quiet; result flagged")
                rows, failures, redone, t_run = [], 0, 0, time.time()
                # Other programs speed up the shared core cluster and make every node dearer,
                # so measure their load during each block and redo blocks where it was high.
                k = 0
                while k < len(P):
                    end = None  # a block lasts at least --block-seconds; a redo repeats the same positions
                    for attempt in range(4):
                        block, b0, w0 = [], cpu_seconds(), time.perf_counter()
                        for j in range(k, end or len(P)):
                            if end is None and block and time.perf_counter() - w0 >= a.block_seconds: break
                            p = P[j]
                            try:
                                e.tx("ucinewgame"); e.ready(); e.tx("position fen " + p["fen"])
                                j0 = energy.read(e.pid); t0 = time.perf_counter(); e.tx("go " + budget)
                                out = e.until("bestmove"); t1 = time.perf_counter(); j1 = energy.read(e.pid)
                                _, last = parse_search(out)
                                block.append({"id": p["id"], "fen": p["fen"], "m": out[-1].split()[1], "J": j1["joules"] - j0["joules"],
                                              "s": t1 - t0, "n": last["n"] if last else 0, "fast": j1["p_cpu_s"] - j0["p_cpu_s"],
                                              "cpu": j1["cpu_s"] - j0["cpu_s"]})
                            except Exception as x:
                                failures += 1; print("  engine failure:", repr(x)); e.quit()
                                e = Engine(c.get("prefix", []) + [c.get("cmd", STOCKFISH)], {"UCI_ShowWDL": "true", **c.get("opts", {})})
                        bg = background(b0, cpu_seconds(), time.perf_counter() - w0)
                        end = end or k + len(block)
                        if bg <= a.max_background or attempt == 3: break
                        redone += 1; wait_quiet([e.pid], a.max_load, patience=120)
                    for row in block: row["bg"] = round(bg)
                    rows += block; k = end
                load_after = other_cpu([e.pid]); e.quit(); cond_after = conditions()
                if cond["ac"] != cond_after["ac"]:
                    print(f"  power source changed during {c['name']} / {budget}; discarded, will redo"); continue
                append("bench_runs.jsonl", {"set": tag, "name": c["name"], "budget": budget, "prefix": c.get("prefix", []),
                                            "date": time.strftime("%Y-%m-%d %H:%M"), "rows": rows, "conditions": cond,
                                            "other_cpu_pct": round(max(load, load_after)), "quiet": ok, "failures": failures,
                                            "blocks_redone": redone, "noisy_rows": sum(r["bg"] > a.max_background for r in rows)})
                J = sum(x["J"] for x in rows); watts = J / max(1e-9, sum(x["s"] for x in rows))
                print(f"  measured {c['name']} / {budget}: {J:.1f} J over {len(rows)} positions ({watts:.2f} W), "
                      f"{1e9 * J / max(1, sum(x['n'] for x in rows)):.0f} nJ/node, background {max(x['bg'] for x in rows)}% max, "
                      f"{redone} blocks redone, thermal {cond_after['thermal']}, failures {failures}", flush=True)
                # A fanless Mac heats up under the fast cores; let it settle. Efficiency-core runs barely warm it.
                time.sleep(a.cooldown if watts > 2 else 2)
        # Quality is priced afterwards, so pricing never overlaps an energy measurement.
        runs = [m for m in read("bench_runs.jsonl") if m["set"] == tag]
        need_truth(a.workers, [(r["fen"], r["m"]) for m in runs for r in m["rows"]])
    T = Truth(); ranked = {(r["name"], r["budget"]) for r in read("leaderboard.jsonl") if r.get("set") == tag}
    for m in runs:
        if (m["name"], m["budget"]) in ranked: continue
        rows, cond, failures, name, budget = m["rows"], m["conditions"], m["failures"], m["name"], m["budget"]
        # Placement check: macOS may move a low-priority process to the efficiency
        # cores without telling anyone. A "fast" result that wasn't must not count.
        share = sum(r["fast"] for r in rows) / max(1e-9, sum(r["cpu"] for r in rows))
        wants_eff = "-b" in m["prefix"]
        if rows and ((wants_eff and share > 0.1) or (not wants_eff and share < 0.5)):
            board_add({"stage": "failed", "set": tag, "name": name, "budget": budget, "reason": f"core placement {share:.0%} fast", "conditions": cond})
            print(f"  {name}: FAILED placement check ({share:.0%} on fast cores), not ranked"); continue
        if len(rows) < 0.9 * (len(rows) + failures):
            board_add({"stage": "failed", "set": tag, "name": name, "budget": budget, "failures": failures, "conditions": cond})
            print(f"  {name}: FAILED ({failures} engine failures), not ranked"); continue
        reg = [T.regret(r["fen"], r["m"]) for r in rows]
        J = [r["J"] for r in rows]; n = sum(r["n"] for r in rows)
        rm, rlo, rhi = mean_ci([x for x in reg if x is not None]); jm, jlo, jhi = mean_ci(J)
        rec = {"stage": "2-positions", "set": tag, "name": name, "budget": budget, "split": a.split, "positions": len(rows),
               "J_per_decision": round(jm, 4), "J95": [round(jlo, 4), round(jhi, 4)],
               "regret_x1000": round(1000 * rm, 2), "regret95": [round(1000 * rlo, 2), round(1000 * rhi, 2)],
               "nJ_per_node": round(1e9 * sum(J) / max(1, n), 1), "kn_per_decision": round(n / len(rows) / 1000, 1),
               "fast_core_share": round(share, 2), "s_per_decision": round(sum(r["s"] for r in rows) / len(rows), 3),
               "other_cpu_pct": m["other_cpu_pct"], "quiet": m["quiet"], "failures": failures, "conditions": cond}
        board_add(rec, quiet=True)
        print(f"  {name:28s} {budget:16s} {rec['J_per_decision']:.3f} J/decision  regret {rec['regret_x1000']:6.2f} "
              f"{rec['regret95']}  {rec['nJ_per_node']} nJ/node  fast {rec['fast_core_share']:.0%}")
    cmd_board(None)

# ---------------------------------------------------------------- stage 3: matches
def cmd_match(a):
    """Short paired-opening match, one game at a time, with SPRT."""
    with lock("match"):
        cond = conditions()
        if not cond["ac"] and not a.allow_battery: sys.exit("refusing: on battery (pass --allow-battery to override)")
        out = path(f"match_{a.name}.jsonl")
        wait_quiet(limit=a.max_load); b0, w0 = cpu_seconds(), time.time()
        subprocess.run([sys.executable, os.path.join(HERE, "arena.py"), "--ref", STOCKFISH, "--book", os.path.join(HERE, "openings.txt"),
                        "--a", a.a, "--b", a.b, "--pairs", str(a.pairs), "--conc", "1", "--adj-win", "900", "--out", out,
                        "--seconds", str(a.seconds)], check=True)
        bg = round(background(b0, cpu_seconds(), time.time() - w0)); cond_after = conditions()
        print(f"other programs averaged {bg}% of one core during the match; thermal at end {cond_after['thermal']}")
    from arena import summary
    s = summary([json.loads(l) for l in open(out)])
    for side, spec in (("A", a.a), ("B", a.b)):  # same placement check as stage 2
        sp = json.loads(spec); o = sp.get("opts", {})
        if int(o.get("Overtime Fast Threads", 0)): continue  # mixed placement by design; fast% is reported
        wants_eff = "-b" in sp.get("cmd", []) or str(o.get("Efficiency Cores", "")).lower() == "true"
        if (wants_eff and s[side]["fast%"] > 10) or (not wants_eff and s[side]["fast%"] < 50):
            print(f"WARNING: player {side} ran {s[side]['fast%']}% on fast cores; result flagged")
            s["flag"] = f"placement {side} {s[side]['fast%']}%"
    board_add({"stage": "3-match", "flag": s.get("flag", ""), "name": a.name, "games": s["games"], "elo": s["elo"], "elo95": s["elo95"],
               "energy_ratio": s["energy_ratio"], "energy_ratio95": s["energy_ratio95"], "A": s["A"], "B": s["B"], "conditions": cond,
               "background_pct": bg, "thermal_end": cond_after["thermal"]})

# ---------------------------------------------------------------- energy needed for equal quality
def cmd_frontier(a):
    """For each configuration: joules per decision needed to match the reference's
    decision quality, by interpolating regret against log(joules)."""
    L = [r for r in read("leaderboard.jsonl") if r["stage"] == "2-positions" and r.get("set") == a.set]
    by = {}
    for r in L: by.setdefault(r["name"], []).append((r["J_per_decision"], r["regret_x1000"], r["budget"]))
    def joules_for(pts, target):
        pts = sorted(pts); best = math.inf; m = math.inf
        for (j0, r0, _), (j1, r1, _) in zip(pts, pts[1:]):
            if min(r0, r1) <= target <= max(r0, r1) and r0 != r1:
                f = (r0 - target) / (r0 - r1); best = min(best, math.exp(math.log(j0) + f * (math.log(j1) - math.log(j0))))
        for j, r, _ in pts:
            if r <= target: best = min(best, j)
        return best
    ref = sorted(by[a.reference])
    print(f"energy per decision needed to match '{a.reference}' (x = how many times less energy):\n")
    print(f"{'configuration':30s}" + "".join(f"{b.split()[-1]:>10s}" for _, _, b in ref))
    for name, pts in sorted(by.items()):
        cells = []
        for j, r, _ in ref:
            jc = joules_for(pts, r); cells.append(f"{j / jc:9.1f}x" if jc < math.inf else "        --")
        print(f"{name:30s}" + "".join(cells))
    print(f"\n(reference regret x1000 at its budgets: {', '.join(f'{r:.1f}' for _, r, _ in ref)}; '--' = never reached that quality)")
    self_x = [j / joules_for(ref, r) for j, r, _ in ref]
    if max(abs(x - 1) for x in self_x) > 0.1:
        print(f"WARNING: the reference scores {', '.join(f'{x:.1f}x' for x in self_x)} against itself: its quality curve is not "
              "monotone within noise, so the equal-quality ratios above are NOT reliable. Use the same-budget table below or games.")
    # Robust comparison: same positions, same node budget, paired by position.
    R = {(m["name"], m["budget"]): m for m in read("bench_runs.jsonl") if m["set"] == a.set}
    print(f"\nsame node budget, paired by position: energy ratio vs '{a.reference}' [95% bootstrap], "
          "share of identical moves, time ratio")
    for name in sorted(by):
        cells = []
        for _, _, b in ref:
            if (name, b) not in R or (a.reference, b) not in R: continue
            A = {x["id"]: x for x in R[(name, b)]["rows"]}; B = {x["id"]: x for x in R[(a.reference, b)]["rows"]}
            ids = sorted(A.keys() & B.keys()); rng = random.Random(1); boots = []
            for _ in range(1000):
                smp = [rng.choice(ids) for _ in ids]; boots.append(sum(A[i]["J"] for i in smp) / sum(B[i]["J"] for i in smp))
            boots.sort(); ratio = sum(A[i]["J"] for i in ids) / sum(B[i]["J"] for i in ids)
            same = sum(A[i]["m"] == B[i]["m"] for i in ids) / len(ids); tr = sum(A[i]["s"] for i in ids) / sum(B[i]["s"] for i in ids)
            cells.append(f"{b.split()[-1]}: {ratio:.3f} [{boots[25]:.3f}-{boots[974]:.3f}] {same:.0%} x{tr:.1f}")
        print(f"  {name:24s} " + " | ".join(cells[::2]))

# ---------------------------------------------------------------- earlier results
def cmd_import_legacy(a):
    """Bring in the first stopping study (regrets already priced, 2M-node truth)
    and the first matches. Legacy positions are never used for benchmarks."""
    have = {p["id"] for p in read("positions.jsonl")}
    for d in (json.loads(l) for l in open(a.study)):
        f4 = " ".join(d["fen"].split()[:4]); pid = hashlib.sha1(f4.encode()).hexdigest()[:12]
        if pid in have: continue
        have.add(pid); s = int(pid, 16) % 10
        append("positions.jsonl", {"id": pid, "fen": d["fen"], "fen4": f4, "ply": d["ply"], "legal": d["it"][-1]["legal"],
                                   "phase": phase_of(d["fen"], d["ply"]), "split": "train" if s < 6 else "val" if s < 8 else "test",
                                   "src": "legacy-study", "legacy": True})
        append("traces.jsonl", {"id": pid, "nodes": 600_000, "it": d["it"], "regret": d["regret"]})
    from arena import summary
    for f in a.matches:
        s = summary([json.loads(l) for l in open(f)])
        board_add({"stage": "legacy-match", "name": os.path.basename(f)[:-6], "games": s["games"], "elo": s["elo"], "elo95": s["elo95"],
                   "energy_ratio": s["energy_ratio"], "energy_ratio95": s["energy_ratio95"], "A": s["A"], "B": s["B"],
                   "conditions": {"ac": False, "battery": None, "low_power": True}})

# ---------------------------------------------------------------- leaderboard
def board_add(rec, quiet=False):
    rec.update(date=time.strftime("%Y-%m-%d %H:%M"), commit=git_rev()); append("leaderboard.jsonl", rec)
    if not quiet: cmd_board(None)

def cmd_board(_):
    L = read("leaderboard.jsonl"); lines = ["# APOLLO leaderboard", "",
        "Generated by `apollo-lab/lab.py board` from `data/leaderboard.jsonl`. Never edited by hand.", ""]
    s2 = [r for r in L if r["stage"] == "2-positions"]
    if s2:
        lines += ["## Stage 2: fixed positions (energy measured, regret from deep search)", "",
                  "Pareto = no other entry on the same positions has both lower energy and lower regret. With 150 positions, regret differences between configurations at one budget are mostly within noise; energy differences are not. `lab.py frontier` gives energy ratios paired by position.", "",
                  "| | config | budget | J/decision | regret x1000 (95%) | nJ/node | fast cores | power | date |", "|---|---|---|---|---|---|---|---|---|"]
        for r in sorted(s2, key=lambda r: r["J_per_decision"]):
            par = not any(o is not r and o["split"] == r["split"] and o["positions"] == r["positions"] and o["J_per_decision"] <= r["J_per_decision"]
                          and o["regret_x1000"] < r["regret_x1000"] for o in s2)
            c = r["conditions"]; pw = ("AC" if c["ac"] else f"battery {c['battery'] or ''}%") + (" LPM" if c["low_power"] else "")
            lines.append(f"| {'**P**' if par else ''} | {r['name']} | {r['budget']} | {r['J_per_decision']:.3f} | {r['regret_x1000']:.2f} {r['regret95']} | "
                         f"{r['nJ_per_node']} | {r['fast_core_share']:.0%} | {pw}{'' if r['quiet'] else ' NOISY'} | {r['date']} |")
    for stage, title in (("3-match", "Stage 3: matches"), ("legacy-match", "Earlier matches (2 games at a time, before the pipeline)")):
        m = [r for r in L if r["stage"] == stage]
        if m:
            lines += ["", f"## {title}", "", "| A vs B | games | Elo of A (95%) | energy A/B (95%) | A J/game | B J/game | power | date | note |", "|---|---|---|---|---|---|---|---|---|"]
            for r in sorted(m, key=lambda r: r["energy_ratio"]):
                c = r["conditions"]; pw = ("AC" if c.get("ac") else f"battery {c.get('battery') or ''}%") + (" LPM" if c.get("low_power") else "")
                lines.append(f"| {r['name']} | {r['games']} | {r['elo']} {r['elo95']} | {r['energy_ratio']} {r['energy_ratio95']} | "
                             f"{r['A']['J/game']} | {r['B']['J/game']} | {pw} | {r['date']} | {r.get('flag', '')} |")
    s1 = [r for r in L if r["stage"] == "1-offline"]
    if s1:
        lines += ["", "## Stage 1: stopping rules (offline; rules are compared with Stockfish's own rule at equal nodes)", "",
                  "| rule | status | split | positions | regret change x1000 (95%) | date |", "|---|---|---|---|---|---|"]
        for r in s1:
            lines.append(f"| {r['name']} | {r.get('status', 'passed')} | {r['split']} | {r['positions']} | "
                         f"{r['regret_change_x1000']} {r.get('ci95', '')} | {r['date']} |")
    out = os.path.join(ROOT, "LEADERBOARD.md") if DATA == os.path.join(HERE, "data") else os.path.join(DATA, "LEADERBOARD.md")
    open(out, "w").write("\n".join(lines) + "\n")

# ---------------------------------------------------------------- main
if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("positions"); p.add_argument("--games", nargs="+", required=True); p.add_argument("--count", type=int, default=3000); p.add_argument("--seed", type=int, default=1)
    p = sub.add_parser("trace"); p.add_argument("--split", default="all"); p.add_argument("--limit", type=int); p.add_argument("--workers", type=int, default=4)
    p = sub.add_parser("screen"); p.add_argument("--mind", type=int, default=MIN_STOP_DEPTH); p.add_argument("--top", type=int, default=10)
    p = sub.add_parser("bench"); p.add_argument("configs"); p.add_argument("--split", default="val"); p.add_argument("--limit", type=int, default=150)
    p.add_argument("--workers", type=int, default=4); p.add_argument("--max-load", type=float, default=120); p.add_argument("--allow-battery", action="store_true")
    p.add_argument("--cooldown", type=float, default=20); p.add_argument("--block-seconds", type=float, default=10)
    p.add_argument("--max-background", type=float, default=80, help="redo a block if other programs averaged more CPU than this (%% of one core)"); p.add_argument("--power-patience", type=float, default=7200)
    p = sub.add_parser("match"); p.add_argument("name"); p.add_argument("--a", required=True); p.add_argument("--b", required=True)
    p.add_argument("--pairs", type=int, default=100); p.add_argument("--seconds", type=float, default=3600); p.add_argument("--allow-battery", action="store_true")
    p.add_argument("--max-load", type=float, default=120)
    sub.add_parser("board")
    p = sub.add_parser("frontier"); p.add_argument("--reference", default="SF fast-default T1 H64"); p.add_argument("--set", default="val:150:p2")
    p = sub.add_parser("import_legacy"); p.add_argument("--study", required=True); p.add_argument("--matches", nargs="*", default=[])
    a = ap.parse_args(); globals()["cmd_" + a.cmd](a)

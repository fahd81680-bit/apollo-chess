"""Match runner that measures energy as well as results.  Standard library only.

Plays paired games (same opening, colours reversed), enforces the clock, and
records joules per engine from the macOS per-process energy counter.
The rules of chess are refereed by an unmodified Stockfish process.

  python3 arena.py --a A.json --b B.json --book openings.txt --pairs 100 --out out.jsonl
Player JSON: {"name": "...", "cmd": ["./engine"], "opts": {"Threads": 1}, "tc": [3000, 30]}
"""
import argparse, json, math, os, queue, random, re, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import energy

class Engine:
    def __init__(self, cmd, opts):
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.pid = self.p.pid
        self.tx("uci"); self.until("uciok")
        for k, v in opts.items(): self.tx(f"setoption name {k} value {v}")
        self.ready()
    def tx(self, s):
        self.p.stdin.write(s + "\n"); self.p.stdin.flush()
    def until(self, tok):
        out = []
        for l in self.p.stdout:
            out.append(l.rstrip("\n"))
            if l.startswith(tok): return out
        raise RuntimeError("engine died")
    def ready(self): self.tx("isready"); self.until("readyok")
    def quit(self):
        try: self.tx("quit"); self.p.wait(5)
        except Exception: self.p.kill()

class Referee:
    """Board state from unmodified Stockfish ('d' and 'go perft 1')."""
    def __init__(self, cmd): self.e = Engine([cmd], {"Hash": 1})
    def state(self, pos):
        self.e.tx(pos); self.e.tx("d")
        out = self.e.until("Checkers")
        fen = next(l for l in out if l.startswith("Fen:"))[5:].strip()
        check = bool(out[-1].split(":", 1)[1].strip())
        self.e.tx("go perft 1")
        n = int(self.e.until("Nodes searched")[-1].split(":")[1])
        return fen, check, n

def insufficient(board):
    s = "".join(c for c in board if c.isalpha()).lower().replace("k", "")
    return s in ("", "n", "b")

def parse_info(lines):
    cp = depth = nodes = None
    for l in reversed(lines):
        if l.startswith("info ") and " score " in l:
            m = re.search(r" score (cp|mate) (-?\d+)", l)
            v = int(m.group(2)); cp = v if m.group(1) == "cp" else (30000 - abs(v)) * (1 if v > 0 else -1)
            depth = int(re.search(r" depth (\d+)", l).group(1))
            m = re.search(r" nodes (\d+)", l); nodes = int(m.group(1)) if m else 0
            break
    return cp, depth, nodes or 0

def play(white, black, specs, opening, ref, adj_win, adj_draw):
    engs = {"w": white, "b": black}
    sp = {"w": specs[0], "b": specs[1]}
    clock = {c: float(sp[c]["tc"][0]) for c in "wb"}
    for e in engs.values(): e.tx("ucinewgame"); e.ready()
    e0 = {c: energy.read(engs[c].pid) for c in "wb"}
    used = {"w": 0.0, "b": 0.0}; nodes = {"w": 0, "b": 0}; nm = {"w": 0, "b": 0}
    peak = {"w": 0.0, "b": 0.0}; maxover = {"w": 0.0, "b": 0.0}
    moves, log, seen = [], [], {}
    result, why = None, None
    base = opening
    fen, chk, n = ref.state(base)
    seen[" ".join(fen.split()[:4])] = 1
    win_run = draw_run = 0
    while True:
        f = fen.split(); stm = f[1]
        if n == 0:
            result, why = ((0.0 if stm == "w" else 1.0), "mate") if chk else (0.5, "stalemate"); break
        if int(f[4]) >= 100: result, why = 0.5, "50-move"; break
        if seen[" ".join(f[:4])] >= 3: result, why = 0.5, "repetition"; break
        if insufficient(f[0]): result, why = 0.5, "material"; break
        e = engs[stm]; inc = sp[stm]["tc"][1]
        pos = base + (" moves " + " ".join(moves) if moves else "")
        ja = energy.read(e.pid)
        e.tx(pos)
        t = time.perf_counter()
        e.tx(f"go wtime {max(1,int(clock['w']))} btime {max(1,int(clock['b']))} winc {sp['w']['tc'][1]} binc {sp['b']['tc'][1]}")
        out = e.until("bestmove")
        ms = (time.perf_counter() - t) * 1000
        j = energy.read(e.pid)["joules"] - ja["joules"]
        if ms > 100: peak[stm] = max(peak[stm], j / ms * 1000)
        cp, depth, nd = parse_info(out)
        mv = out[-1].split()[1]
        used[stm] += ms; nodes[stm] += nd; nm[stm] += 1
        clock[stm] -= ms
        log.append([mv, cp, depth, round(ms), round(j, 3), nd])
        if clock[stm] < 0:
            result, why = (0.0 if stm == "w" else 1.0), "time"; break
        clock[stm] += inc
        moves.append(mv)
        fen2, chk, n = ref.state(base + " moves " + " ".join(moves))
        if fen2.split()[1] == stm:
            result, why = (0.0 if stm == "w" else 1.0), "illegal:" + mv; break
        fen = fen2
        k = " ".join(fen.split()[:4]); seen[k] = seen.get(k, 0) + 1
        if cp is not None:
            draw_run = draw_run + 1 if abs(cp) <= 8 and len(moves) >= 60 else 0
            s = (cp if stm == "w" else -cp)
            if abs(s) >= (adj_win or 10**9): win_run = win_run + 1 if win_run * s >= 0 and s > 0 else (win_run - 1 if win_run <= 0 and s < 0 else (1 if s > 0 else -1))
            else: win_run = 0
            if adj_draw and draw_run >= 10: result, why = 0.5, "adj-draw"; break
            if adj_win and abs(win_run) >= 8: result, why = (1.0 if win_run > 0 else 0.0), "adj-win"; break
        if len(moves) > 400: result, why = 0.5, "length"; break
    d = {c: energy.delta(e0[c], energy.read(engs[c].pid)) for c in "wb"}
    side = {c: {"J": d[c]["joules"], "cpu_s": d[c]["cpu_s"], "p_cpu_s": d[c]["p_cpu_s"], "think_s": used[c] / 1000,
                "nodes": nodes[c], "moves": nm[c], "peak_w": peak[c], "mem_mb": d[c]["peak_mb"]} for c in "wb"}
    return {"result": result, "why": why, "plies": len(moves), "w": side["w"], "b": side["b"], "log": log}

# ---------- statistics ----------
def elo(s): s = min(max(s, 1e-6), 1 - 1e-6); return -400 * math.log10(1 / s - 1)
def summary(recs, names=("A", "B")):
    pairs = {}
    for r in recs: pairs.setdefault(r["pair"], []).append(r)
    full = [p for p in pairs.values() if len(p) == 2]
    if not full: return {"pairs": 0}
    x = [sum(g["a_score"] for g in p) / 2 for p in full]; N = len(x)
    m = sum(x) / N; var = sum((v - m) ** 2 for v in x) / max(1, N - 1); se = math.sqrt(var / N)
    games = [g for p in full for g in p]
    wdl = [sum(g["a_score"] == v for g in games) for v in (1.0, .5, 0.0)]
    def tot(side, k): return sum(g[side][k] for g in games)
    jr = [(sum(g["A"]["J"] for g in p), sum(g["B"]["J"] for g in p)) for p in full]
    rng = random.Random(1); boots = []
    for _ in range(1000):
        s = [jr[rng.randrange(N)] for _ in range(N)]
        boots.append(sum(a for a, _ in s) / sum(b for _, b in s))
    boots.sort()
    why = {}
    for g in games:
        k = g["why"].split(":")[0]
        if k == "time": k = "time-loss-" + ("A" if g["a_score"] == 0 else "B")
        why[k] = why.get(k, 0) + 1
    out = {"pairs": N, "games": len(games), "WDL": wdl, "score": round(m, 4), "elo": round(elo(m), 1),
           "elo95": [round(elo(m - 1.96 * se), 1), round(elo(m + 1.96 * se), 1)],
           "energy_ratio": round(sum(a for a, _ in jr) / sum(b for _, b in jr), 3),
           "energy_ratio95": [round(boots[25], 3), round(boots[974], 3)], "ends": why}
    for s in "AB":
        out[s] = {"J/game": round(tot(s, "J") / len(games), 2), "J/move": round(tot(s, "J") / tot(s, "moves"), 3),
                  "W": round(tot(s, "J") / tot(s, "think_s"), 2), "peakW": round(max(g[s]["peak_w"] for g in games), 2),
                  "s/game": round(tot(s, "think_s") / len(games), 2), "Mn/game": round(tot(s, "nodes") / len(games) / 1e6, 2),
                  "Mnps": round(tot(s, "nodes") / tot(s, "think_s") / 1e6, 2), "fast%": round(100 * tot(s, "p_cpu_s") / tot(s, "cpu_s")),
                  "memMB": round(max(g[s]["mem_mb"] for g in games))}
    return out
def llr(recs, e0, e1):
    """SPRT log-likelihood ratio on game pairs (normal approximation)."""
    pairs = {}
    for r in recs: pairs.setdefault(r["pair"], []).append(r["a_score"])
    x = [sum(p) / 2 for p in pairs.values() if len(p) == 2]
    if len(x) < 10: return 0.0
    m = sum(x) / len(x); v = sum((a - m) ** 2 for a in x) / len(x) or 1e-9
    s0, s1 = (1 / (1 + 10 ** (-e / 400)) for e in (e0, e1))
    return len(x) * (s1 - s0) * (2 * m - s0 - s1) / (2 * v)

def battery():
    o = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)%", o); return int(m.group(1)) if m else 100, "AC Power" in o

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True); ap.add_argument("--b", required=True)
    ap.add_argument("--book", required=True); ap.add_argument("--ref", required=True)
    ap.add_argument("--pairs", type=int, default=50); ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--conc", type=int, default=2); ap.add_argument("--out", required=True)
    ap.add_argument("--adj-win", type=int, default=0); ap.add_argument("--no-adj-draw", action="store_true")
    ap.add_argument("--seconds", type=float, default=1e9, help="stop starting new pairs after this long")
    ap.add_argument("--min-battery", type=int, default=22)
    a = ap.parse_args()
    A, B = json.load(open(a.a)) if os.path.exists(a.a) else json.loads(a.a), json.load(open(a.b)) if os.path.exists(a.b) else json.loads(a.b)
    book = [l.strip() for l in open(a.book) if l.strip()]
    recs = [json.loads(l) for l in open(a.out)] if os.path.exists(a.out) else []
    done = {r["pair"] for r in recs}
    todo = queue.Queue()
    for i in range(a.start, a.start + a.pairs):
        if i not in done: todo.put(i)
    lock = threading.Lock(); t0 = time.time(); f = open(a.out, "a"); stop = threading.Event()
    print(f"A={A['name']}  B={B['name']}  battery={battery()}  resumed {len(done)} pairs", flush=True)
    def worker():
        ea, eb, ref = Engine(A["cmd"], A.get("opts", {})), Engine(B["cmd"], B.get("opts", {})), Referee(a.ref)
        try:
            while not stop.is_set() and time.time() - t0 < a.seconds:
                try: i = todo.get_nowait()
                except queue.Empty: break
                pct, ac = battery()
                if pct < a.min_battery and not ac:
                    print(f"battery {pct}% - stopping", flush=True); stop.set(); break
                op = book[i % len(book)]; two = []
                for a_white in (True, False):
                    w, b = (ea, eb) if a_white else (eb, ea)
                    r = play(w, b, (A, B) if a_white else (B, A), op, ref, a.adj_win, not a.no_adj_draw)
                    r.update(pair=i, a_white=a_white, a_score=r["result"] if a_white else 1 - r["result"])
                    W, K = r.pop("w"), r.pop("b"); r["A"], r["B"] = (W, K) if a_white else (K, W)
                    two.append(r)
                with lock:
                    for r in two: f.write(json.dumps(r) + "\n"); recs.append(r)
                    f.flush()
        finally:
            for e in (ea, eb, ref.e): e.quit()
    th = [threading.Thread(target=worker) for _ in range(a.conc)]
    [t.start() for t in th]; [t.join() for t in th]
    s = summary(recs); print(json.dumps(s)); print("SPRT[-5,0] llr=%.2f  battery=%s  wall=%.0fs" % (llr(recs, -5, 0), battery(), time.time() - t0))
if __name__ == "__main__": main()

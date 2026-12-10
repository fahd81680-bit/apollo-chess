"""Where is extra thinking wasted?  (offline optimal-stopping study)

collect: for sampled game positions, log what the engine believed after every
         depth, then price every move it ever preferred with a much deeper
         search.  'regret' = expected score lost by playing that move instead
         of the best one found (0 = nothing lost, 1 = a whole game point).
analyse: replay stopping rules on the logs and compare regret at EQUAL nodes.
"""
import sys, json, random, re, threading, queue, os, math
from arena import Engine
LOG_NODES, TRUTH_NODES = 600_000, 2_000_000

def collect(engine, games, n, out, workers, prefix):
    rng = random.Random(7); pool = []
    book = [l.strip() for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "openings.txt"))]
    for l in open(games):
        r = json.loads(l); mv = [x[0] for x in r["log"]]
        for ply in rng.sample(range(0, len(mv)), min(4, len(mv))):
            pool.append((book[r["pair"] % len(book)], mv[:ply], ply))
    rng.shuffle(pool); q = queue.Queue(); [q.put(p) for p in pool[:n]]
    lock = threading.Lock(); f = open(out, "a")
    def info(lines):
        it, last = [], None
        for l in lines:
            m = re.search(r"^info depth (\d+) .*score (cp|mate) (-?\d+)( \w+bound)? wdl (\d+) (\d+) (\d+) .*nodes (\d+).* pv (\S+)", l)
            if m and not m.group(4):
                last = {"d": int(m.group(1)), "cp": int(m.group(3)) if m.group(2) == "cp" else (20000 if int(m.group(3)) > 0 else -20000),
                        "mate": m.group(2) == "mate", "e": (int(m.group(5)) + int(m.group(6)) / 2) / 1000, "w": int(m.group(5)), "l": int(m.group(7)),
                        "n": int(m.group(8)), "m": m.group(9)}
            a = re.search(r"apollo depth (\d+) nodes (\d+) effort (\d+) entropy (\d+) stable (-?\d+) legal (\d+) changes (\d+)", l)
            if a and last and last["d"] == int(a.group(1)):
                it.append(dict(last, n=int(a.group(2)), eff=int(a.group(3)) / 1000, H=int(a.group(4)) / 1000, st=int(a.group(5)), legal=int(a.group(6)), ch=int(a.group(7))))
        return it, last
    def work():
        e = Engine(prefix + [engine], {"Hash": 64, "UCI_ShowWDL": "true", "Apollo Telemetry": "true"})
        while True:
            try: base, mv, ply = q.get_nowait()
            except queue.Empty: break
            e.tx("ucinewgame"); pos = base + (" moves " + " ".join(mv) if mv else ""); e.tx(pos); e.tx("d")
            fen = next(l for l in e.until("Checkers") if l.startswith("Fen:"))[5:].strip()
            e.tx(pos); e.tx(f"go nodes {LOG_NODES}"); it, _ = info(e.until("bestmove"))
            if not it: continue
            val = {}
            for m in {x["m"] for x in it}:
                e.tx("ucinewgame"); e.ready(); e.tx(pos); e.tx(f"go nodes {TRUTH_NODES} searchmoves {m}")
                _, last = info(e.until("bestmove"))
                if last: val[m] = last["e"]
            it = [x for x in it if x["m"] in val]
            if not it: continue
            best = max(val.values())
            with lock: f.write(json.dumps({"fen": fen, "ply": ply, "it": it, "regret": {m: best - v for m, v in val.items()}}) + "\n"); f.flush()
        e.quit()
    th = [threading.Thread(target=work) for _ in range(workers)]; [t.start() for t in th]; [t.join() for t in th]

if __name__ == "__main__" and sys.argv[1] == "collect":
    collect(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], int(sys.argv[6]), sys.argv[7:])

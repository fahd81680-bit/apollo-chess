"""Do searches on efficiency cores overrun their time on a quiet Mac?
Runs many very short searches and records how late each answer arrives."""
import sys, time, json, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arena import Engine
import lab
P = lab.positions("val", 300, seed=3)
for name, prefix, th in (("fast T1", [], 1), ("efficiency T3", ["taskpolicy", "-b"], 3)):
    e = Engine(prefix + [lab.STOCKFISH], {"Threads": th, "Hash": 16}); late = []
    for ms in (20, 100):
        for p in P[:150]:
            e.tx("position fen " + p["fen"]); t = time.perf_counter(); e.tx(f"go movetime {ms}"); e.until("bestmove")
            late.append((time.perf_counter() - t) * 1000 - ms)
    e.quit(); late.sort(); n = len(late)
    print(f"{name:14s} {n} searches: overshoot ms  median {late[n//2]:.1f}  p99 {late[int(n*.99)]:.1f}  max {late[-1]:.1f}  >50ms: {sum(x > 50 for x in late)}")
print("other CPU %:", round(lab.other_cpu()), lab.conditions())

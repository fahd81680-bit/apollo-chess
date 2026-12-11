"""Generate a reproducible, varied opening set by sampling good-but-not-identical
engine moves for 8 plies.  Slightly unbalanced starts (0.7-1.3 pawns) are kept
because they give fewer dull draws; every opening is played from both sides."""
import sys, random, re, math
from arena import Engine
eng, count, seed, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
rng = random.Random(seed); e = Engine([eng], {"Hash": 16, "MultiPV": 6}); seen, kept = set(), []
def multipv(moves, nodes):
    e.tx("position startpos" + (" moves " + " ".join(moves) if moves else "")); e.tx(f"go nodes {nodes}")
    best = {}
    for l in e.until("bestmove"):
        m = re.search(r"multipv (\d+) score (cp|mate) (-?\d+).* pv (\S+)", l)
        if m: best[int(m.group(1))] = (m.group(4), int(m.group(3)) if m.group(2) == "cp" else 9999)
    return [best[k] for k in sorted(best)]
while len(kept) < count:
    e.tx("ucinewgame"); mv = []
    for ply in range(8):
        c = multipv(mv, 3000); top = c[0][1]
        w = [math.exp((s - top) / 60) for _, s in c]
        mv.append(rng.choices([m for m, _ in c], w)[0])
    s = multipv(mv, 60000)[0][1]; k = " ".join(mv)
    if 70 <= abs(s) <= 130 and k not in seen:
        seen.add(k); e.tx("position startpos moves " + k); e.tx("d")
        fen = next(l for l in e.until("Checkers") if l.startswith("Fen:"))[5:]
        kept.append("position fen " + fen)
open(out, "w").write("\n".join(kept) + "\n"); e.quit(); print(len(kept), "openings")

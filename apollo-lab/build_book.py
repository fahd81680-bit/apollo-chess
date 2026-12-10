"""Build APOLLO's opening book as a sparse Markov chain.

state       = a chess position
transition  = a move, with probability p(move | position)
reach prob. = product of transition probabilities along the way there

We always expand the position most likely to be reached next, so effort goes to
positions that will actually occur.  Our own moves are chosen by a deep search
(strength), never by popularity; probabilities only decide which OPPONENT
replies are worth preparing for.

Probabilities here come from engine scores (softmax), not human games.
Output line:  <fen, first 4 fields>;<our move>;<centipawns>;<entropy of replies, bits>
"""
import sys, heapq, re, math
from arena import Engine
eng, n_nodes, per_colour, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
e = Engine([eng], {"Hash": 128, "MultiPV": 5}); cache = {}
TEMP, MINP = 18.0, 0.04
def analyse(moves):
    pos = "position startpos" + (" moves " + " ".join(moves) if moves else "")
    e.tx(pos); e.tx("d"); fen = " ".join(next(l for l in e.until("Checkers") if l.startswith("Fen:"))[5:].split()[:4])
    if fen in cache: return fen, cache[fen]
    e.tx(pos); e.tx(f"go nodes {n_nodes}"); best = {}
    for l in e.until("bestmove"):
        m = re.search(r"multipv (\d+) score cp (-?\d+) .* pv (\S+)", l)
        if m and "bound" not in l: best[int(m.group(1))] = (m.group(3), int(m.group(2)))
    c = [best[k] for k in sorted(best)]; top = c[0][1]
    w = [math.exp((s - top) / TEMP) for _, s in c]; t = sum(w)
    cache[fen] = [(m, s, x / t) for (m, s), x in zip(c, w)]
    return fen, cache[fen]
book = {}
for me in (0, 1):
    heap, seen, done, tie = [(-1.0, 0, [])], set(), 0, 0
    while heap and done < per_colour:
        negp, _, mv = heapq.heappop(heap); fen, c = analyse(mv)
        if fen in seen: continue
        seen.add(fen); mine = len(mv) % 2 == me
        if mine:
            done += 1
            h = -sum(p * math.log2(p) for _, _, p in c if p > 0)
            book[fen] = (c[0][0], c[0][1], h); nxt = [(c[0][0], 1.0)]
        else: nxt = [(m, p) for m, _, p in c if p >= MINP]
        for m, p in nxt:
            tie += 1; heapq.heappush(heap, (negp * p, tie, mv + [m]))
    print("colour", me, "entries", done, "least likely prepared position p=%.5f depth=%d plies" % (-negp, len(mv)), flush=True)
with open(out, "w") as f:
    for k in sorted(book): f.write(f"{k};{book[k][0]};{book[k][1]};{book[k][2]:.2f}\n")
e.quit(); print(len(book), "book positions;", len(cache), "analysed")

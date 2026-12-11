"""Replay stopping rules on the collected logs; compare regret at equal nodes."""
import sys, json, math, random
D = [json.loads(l) for l in open(sys.argv[1])]
def clamp(x, a, b): return max(a, min(b, x))
def lerp(x, x0, x1, y0, y1): return y0 + (x - x0) * (y1 - y0) / (x1 - x0)
def phase(d):
    b = d["fen"].split()[0].lower(); npm = sum({"n": 3, "b": 3, "r": 5, "q": 9}.get(c, 0) for c in b)
    return "end" if npm <= 26 else ("open" if d["ply"] < 20 else "mid")
def prep(d):
    """Stockfish's own demand-for-time at each iteration, plus candidate features."""
    tot = prev = 0; out = []
    for i, x in enumerate(d["it"]):
        tot = tot / 2 + max(0, x["ch"] - prev); prev = x["ch"]
        tr = clamp(lerp(x["st"], 4.96, 18.79, .639, 1.712), .629, 1.544)
        old = d["it"][max(0, i - 4)]
        fall = clamp((11.48 + 1.1 * 3 * (old["cp"] - x["cp"])) / 100 if abs(x["cp"]) < 3000 else .576, .576, 1.728)
        u = fall * (1.468 + 1.0) / (2.284 * tr) * (1.077 + 2.229 * tot) * clamp(lerp(x["eff"], .758, 1.0451, .969, .714), .693, .838)
        w, l = x["w"] / 1000, x["l"] / 1000
        out.append(dict(n=x["n"], r=d["regret"][x["m"]], u=u, stakes=w * (1 - w) + l * (1 - l), H=x["H"], eff=x["eff"], d=x["d"], cp=abs(x["cp"])))
    return out
for d in D: d["p"] = prep(d); d["ph"] = phase(d)
def stop(p, B, g, mind=8):
    for x in p:
        if x["d"] >= mind and x["n"] > B * x["u"] * g(x): return x["n"], x["r"]
    return p[-1]["n"], p[-1]["r"]
def evalp(data, B, g):
    s = [stop(d["p"], B, g if not callable(getattr(g, "perpos", None)) else g.perpos(d)) for d in data]
    return sum(a for a, _ in s) / len(s), sum(b for _, b in s) / len(s), s
def at_nodes(data, g, target):
    lo, hi = 100., 1e7
    for _ in range(40):
        m = math.sqrt(lo * hi)
        if evalp(data, m, g)[0] < target: lo = m
        else: hi = m
    return evalp(data, hi, g), hi
one = lambda x: 1.0
if __name__ == "__main__":
    print(len(D), "positions;  phases", {p: sum(d["ph"] == p for d in D) for p in ("open", "mid", "end")})
    print("\nregret (game points x1000) if the search stopped after N nodes:")
    for N in (5e3, 2e4, 5e4, 1e5, 2e5, 4e5):
        row = []
        for ph in ("open", "mid", "end", None):
            S = [next((x["r"] for x in reversed(d["p"]) if x["n"] <= N), d["p"][0]["r"]) for d in D if ph in (None, d["ph"])]
            row.append(f"{ph or 'all'} {1000 * sum(S) / max(1, len(S)):6.2f}")
        print(f"  {int(N):7d}", "  ".join(row))
    print("\nwhere does the regret live? (stopping at 50k nodes)")
    P = [next((x for x in reversed(d["p"]) if x["n"] <= 5e4), d["p"][0]) for d in D]
    for name in ("stakes", "H", "eff", "u", "cp"):
        o = sorted(P, key=lambda x: x[name]); k = len(o) // 4
        print(f"  {name:7s} quartiles low->high:", "  ".join(f"[{o[i*k][name]:.2f}+] {1000*sum(x['r'] for x in o[i*k:(i+1)*k])/k:5.2f}" for i in range(4)))
    cands = {"uniform": one}
    for a in (.15, .3, .5): cands[f"stakes^{a}"] = lambda x, a=a: (max(x["stakes"], .002) / .05) ** a
    for b in (-.3, -.15, .15, .3, .5): cands[f"entropy e^{b}H"] = lambda x, b=b: math.exp(b * x["H"])
    for b in (.15, .3): cands[f"stakes^.3 entropy {b}"] = lambda x, b=b: (max(x["stakes"], .002) / .05) ** .3 * math.exp(b * x["H"])
    rng = random.Random(3)
    for T in (3e4, 8e4, 1.6e5):
        print(f"\nrules at equal average nodes = {int(T)}   (regret x1000; negative difference = better than Stockfish's rule)")
        (_, r0, s0), _ = at_nodes(D, one, T)
        for name, g in cands.items():
            (n, r, s), B = at_nodes(D, g, T); df = [b[1] - a[1] for a, b in zip(s0, s)]; bs = sorted(sum(rng.choices(df, k=len(df))) / len(df) for _ in range(600))
            print(f"  {name:24s} nodes {n:8.0f} regret {1000*r:6.2f}  diff {1000*(r-r0):+6.2f}  [{1000*bs[15]:+.2f},{1000*bs[584]:+.2f}]")

def equal_quality_saving(data, g, T):
    """Nodes Stockfish's own rule needs to match rule g's regret at T nodes."""
    (n, r, _), _ = at_nodes(data, g, T)
    lo, hi = 100., 1e7
    for _ in range(40):
        m = math.sqrt(lo * hi)
        if evalp(data, m, one)[1] > r: lo = m
        else: hi = m
    return n, evalp(data, hi, one)[0]
if __name__ == "__main__":
    print("\ncomputation saved at equal move quality (stakes^0.3, capped at 1.0 like the engine):")
    capped = lambda x: min(1.0, max(.4, (max(x["stakes"], .002) / .05) ** .3))
    for T in (3e4, 8e4, 1.6e5):
        n, n0 = equal_quality_saving(D, capped, T)
        (_, r, _), _ = at_nodes(D, capped, T)
        print(f"  APOLLO rule {n:8.0f} nodes ~ Stockfish rule {n0:8.0f} nodes  -> {100*(1-n/n0):4.1f}% fewer")

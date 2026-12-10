"""Energy per node: fast cores vs efficiency cores, at several thread counts."""
import subprocess, sys, time, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import energy
FENS = ["r1bq1rk1/pp2bppp/2n1pn2/3p4/3P4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 9",
        "r2q1rk1/1b2bppp/p1n1pn2/1p6/3P4/1BN2N2/PP2QPPP/R1BR2K1 w - - 0 14",
        "8/5pk1/4p1p1/3pP2p/1r1P3P/5PP1/R4K2/8 w - - 0 40"]
def run(engine, prefix, threads, ms):
    p = subprocess.Popen(prefix + [engine], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    def tx(s): p.stdin.write(s + "\n"); p.stdin.flush()
    def until(t):
        last = ""
        for l in p.stdout:
            if l.startswith("info") and " nodes " in l: last = l
            if l.startswith(t): return last
    tx("uci"); until("uciok")
    tx(f"setoption name Threads value {threads}"); tx("setoption name Hash value 64")
    tx("isready"); until("readyok")
    nodes = 0; wall = 0; depths = []; a = energy.read(p.pid)
    for f in FENS:
        tx("ucinewgame"); tx("isready"); until("readyok")
        tx("position fen " + f); t = time.time(); tx(f"go movetime {ms}"); l = until("bestmove"); wall += time.time() - t
        nodes += int(re.search(r" nodes (\d+)", l).group(1)); depths.append(int(re.search(r" depth (\d+)", l).group(1)))
    d = energy.delta(a, energy.read(p.pid)); tx("quit"); p.wait()
    print(f"{'+'.join(prefix) or 'default':14s} T={threads:2d} {nodes/wall/1e6:6.2f} Mnps  {d['joules']:7.2f} J {d['joules']/wall:6.2f} W  "
          f"{d['joules']/nodes*1e9:8.0f} nJ/node  fast-core share {100*d['p_cpu_s']/max(d['cpu_s'],1e-9):3.0f}%  depths {depths}", flush=True)
if __name__ == "__main__":
    eng, ms = sys.argv[1], int(sys.argv[2])
    for prefix in ([], ["taskpolicy", "-c", "utility"], ["taskpolicy", "-b"]):
        for th in (1, 2, 4, 6):
            run(eng, prefix, th, ms)

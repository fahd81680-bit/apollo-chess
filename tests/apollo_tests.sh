#!/bin/bash
# APOLLO regression tests.  Usage: tests/apollo_tests.sh [path/to/apollo]
# Checks that APOLLO's changes have not broken chess, the protocol, or the
# promise that "Apollo Mode off" behaves exactly like Stockfish.
set -u
E="${1:-$(dirname "$0")/../src/apollo}"
BOOK="$(dirname "$0")/../apollo-lab/apollo_book.txt"
fail=0
ok()  { echo "  ok    $1"; }
bad() { echo "  FAIL  $1"; fail=1; }
uci() { printf "%b" "$1" | "$E" 2>&1; }
# Like uci, but waits for each "go" to finish before sending the next command.
play() {
    python3 -c '
import subprocess, sys
p = subprocess.Popen(sys.argv[1:2], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
for c in sys.argv[2].split("\\n"):
    if not c: continue
    p.stdin.write(c + "\n"); p.stdin.flush()
    if c.startswith("go"):
        for l in p.stdout:
            print(l, end="")
            if l.startswith("bestmove"): break
p.stdin.write("quit\n"); p.stdin.flush(); print(p.stdout.read(), end="")' "$E" "$1"
}

echo "1. Bench fingerprint equals upstream Stockfish feb944e2 (2429098)"
n=$("$E" bench 2>&1 | awk '/Nodes searched/ {print $4}')
[ "$n" = 2429098 ] && ok "bench $n" || bad "bench $n"

echo "2. Move generation (perft)"
while IFS='|' read -r fen d want; do
    got=$(uci "position fen $fen\ngo perft $d\nquit\n" | awk '/Nodes searched/ {print $3}')
    [ "$got" = "$want" ] && ok "perft $d = $want" || bad "perft $d: got $got want $want ($fen)"
done <<'P'
rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1|5|4865609
r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1|4|4085603
8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1|5|674624
r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1|4|422333
rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8|4|2103487
P

echo "3. UCI options and modes"
out=$(uci "uci\nsetoption name Apollo Mode value adaptive\nisready\nquit\n")
echo "$out" | grep -q "option name Apollo Mode type combo default off" && ok "Apollo Mode listed" || bad "Apollo Mode missing"
echo "$out" | grep -q "readyok" && ok "mode switch survives" || bad "mode switch crashed"
for m in off performance balanced economy adaptive; do
    o=$(play "setoption name Apollo Mode value $m\nposition startpos moves e2e4\ngo wtime 3000 btime 3000 winc 30 binc 30")
    echo "$o" | grep -q "^bestmove [a-h][1-8]" && ok "mode $m plays a move" || bad "mode $m gave no move"
done

echo "4. Draws, mate and stalemate"
o=$(play "setoption name Apollo Mode value adaptive\nposition fen 7k/5Q2/6K1/8/8/8/8/8 b - - 0 1\ngo wtime 3000 btime 3000")
echo "$o" | grep -q "bestmove (none)" && ok "stalemate: no move" || bad "stalemate"
o=$(play "setoption name Apollo Mode value adaptive\nposition fen 6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1\ngo wtime 60000 btime 60000")
echo "$o" | grep -q "bestmove a1a8" && ok "finds mate in 1" || bad "mate in 1"
o=$(play "setoption name Apollo Mode value adaptive\nposition fen 6k1/8/8/8/8/8/8/R5K1 w - - 0 1\ngo wtime 60000 btime 60000")
echo "$o" | grep -q "score mate" && ok "solved-position stop still returns a mate score" || bad "KRK not solved"

echo "5. Opening book"
o=$(play "setoption name Apollo Book value $BOOK\nsetoption name Apollo Mode value adaptive\nposition startpos\ngo wtime 60000 btime 60000")
echo "$o" | grep -q "Apollo book: [1-9]" && ok "book loads" || bad "book did not load"
echo "$o" | grep -q "Apollo book move" && ok "book move from start position" || bad "no book move"
o=$(play "setoption name Apollo Book value $BOOK\nposition startpos\ngo wtime 60000 btime 60000")
echo "$o" | grep -q "Apollo book move" && bad "book used while mode is off" || ok "mode off ignores book"
o=$(play "setoption name Apollo Book value $BOOK\nsetoption name Apollo Mode value adaptive\nposition startpos\ngo depth 5")
echo "$o" | grep -q "Apollo book move" && bad "book used for analysis" || ok "analysis (go depth) ignores book"

echo "6. Thermal pressure is noticed (simulated)"
o=$(printf "setoption name Apollo Mode value performance\nsetoption name Apollo Telemetry value true\nposition startpos\ngo wtime 20000 btime 20000\nisready\nquit\n" | APOLLO_FAKE_THERMAL=2 "$E" 2>&1)
echo "$o" | grep -q "^bestmove" && ok "plays under heavy thermal pressure" || bad "thermal"

echo "7. Clock safety: 200 ms left"
o=$(play "setoption name Apollo Mode value economy\nposition startpos moves e2e4 e7e5\ngo wtime 200 btime 200")
t=$(echo "$o" | awk '/^info depth/ {for(i=1;i<NF;i++) if($i=="time") t=$(i+1)} END{print t+0}')
[ "$t" -lt 150 ] && ok "used $t ms of 200" || bad "used $t ms of 200"

[ $fail = 0 ] && echo "ALL PASSED" || echo "SOME TESTS FAILED"
exit $fail

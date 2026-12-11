#!/bin/zsh
# Reproduces the matches in docs/BENCHMARKS.md.
# Usage: benchmarks/run_all.sh /path/to/unmodified/stockfish [pairs]
# Plug in or note your power state: results differ between battery and mains power.
set -e
here=${0:A:h}/..; SF=${1:?path to unmodified Stockfish}; P=${2:-150}
E=$here/src/apollo; out=$here/benchmarks/results; mkdir -p $out
m() { python3 $here/apollo-lab/arena.py --ref $SF --book $here/apollo-lab/openings.txt \
      --pairs $P --conc 2 --adj-win 900 --out $out/$1.jsonl --a "$2" --b "$3"; }
sf() { echo "{\"name\":\"$1\",\"cmd\":[\"$SF\"],\"opts\":{\"Threads\":1,\"Hash\":64},\"tc\":[$2,$3]}"; }
ap() { echo "{\"name\":\"APOLLO-$1\",\"cmd\":[\"$E\"],\"opts\":{\"Apollo Mode\":\"$1\",\"Hash\":64},\"tc\":[4000,40]}"; }
m economy_vs_sf        "$(ap economy)"  "$(sf SF-1fast 4000 40)"
m economy_vs_sf_energy "$(ap economy)"  "$(sf SF-1fast-40pct 1600 16)"
m adaptive_vs_sf       "$(ap adaptive)" "$(sf SF-1fast 4000 40)"
m sf_on_efficiency     "{\"name\":\"SF-3eff\",\"cmd\":[\"taskpolicy\",\"-b\",\"$SF\"],\"opts\":{\"Threads\":3,\"Hash\":64},\"tc\":[4000,40]}" "$(sf SF-1fast 4000 40)"
python3 $here/apollo-lab/report.py $out/*.jsonl

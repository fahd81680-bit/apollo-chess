# Audit of the first APOLLO experiments (11 Dec 2026)

Machine: M5 MacBook Air (4 fast + 6 efficiency cores), battery power, Low
Power Mode on. Time control 4 s + 0.04 s per game. Matches ran two games at
once (a flaw, fixed in the pipeline: stage 3 now plays one game at a time).

## What the data says

| Finding | Evidence |
|---|---|
| Efficiency cores use 57% less energy per position | 560 vs 1,316 nJ/node, Stockfish 1 thread, `cores.py` |
| At **equal energy**, efficiency cores beat a shorter clock on fast cores | APOLLO economy vs Stockfish-1-fast at 62% time: **+34 Elo [+16, +53]**, energy ratio 0.97 [0.91, 1.03], 264 games |
| Stockfish on 3 efficiency cores, equal clock | −43 Elo [−68, −19] for 0.40× energy, 210 games |
| APOLLO economy, equal clock, is *worse on energy* than plain Stockfish on efficiency cores | 0.61× vs 0.40× energy. Elo −50 [−70, −30] vs −43 (difference within noise) |
| Why: the 1 s clock guard | 11% of APOLLO's thinking time ran on fast cores at 3.7 W against 0.44 W, and took **43% of its energy**. Without it the ratio would be ≈0.38 |
| The guard prevented time losses | 4 → 0 forfeits. The 4 forfeits happened while a competing job (book building) ran |
| Stopping rules: earlier "stakes" gain does not replicate | Best of 83 rules on 300 training positions, none better than Stockfish's rule on 111 validation positions |
| Stopping ceiling is huge, prediction is the bottleneck | Final move already held after 5.5k nodes on average (of 484k); oracle ≤ 88× |
| Entropy adds nothing over Stockfish's effort signal | Stage 1 screen and the first study |
| Where Stockfish's energy goes (adjudicated games) | Contested 58%, first 8 moves after the opening book (ply < 16) 22%, decided 8%, level endgames 5% |

## The three highest-impact opportunities

1. **Hardware placement (validated, largest).** Efficiency cores are 2.35×
   cheaper per node and win at equal energy. Not yet known: the best thread
   count, hash size and budget for *unmodified* Stockfish. Stage 2 grid:
   `apollo-lab/configs/sf_grid.json` (10 configurations × 5 budgets).
2. **Remove APOLLO's clock-guard leak (cheap, about 1.6× energy).** First test
   whether efficiency-core stalls exist on a quiet Mac: measure the overshoot
   of very short `go movetime` searches. If there are none, replace the guard
   with a little extra Move Overhead, which costs no energy.
3. **Predict when the current move is final (largest ceiling, unproven).**
   Hand-made rules fail. Next is a calibrated predictor trained on thousands
   of traces (`lab.py trace` on the 3,005-position set), judged on held-out
   positions only.

## Realistic targets (Amdahl's law)

Full-game gain = 1 / Σ(share of energy / speed-up on that share).
Efficiency cores give about 2.35× on everything. A perfect opening book removes
at most the opening share. Decided positions are 8–13%. So, at equal strength,
**full games: about 2–3× is plausible, 5× would need the stopping predictor to
work, and 10×–50× is only possible on specialised workloads** (book positions,
tablebase endgames, forced moves), which we will report separately.

## Mains-power campaign (11 Dec, plugged in)

| Finding | Evidence |
|---|---|
| On mains power the fast cores cost 2.6x more per node; efficiency cores are **7.2x** cheaper per node | 3,395 vs 472 nJ/node (1 thread). Battery + Low Power Mode: 1,316 vs 560 |
| Efficiency cores do not stall on a quiet Mac, so the 1 s clock guard is unnecessary | 300 short searches: worst overshoot 11.5 ms (fast cores 0.4 ms). The earlier forfeits coincided with my own competing job |
| Stopping rules: none of 88 beats Stockfish's own rule on held-out data | 2,136 train / 758 val positions. Best: learned predictor x Stockfish, -0.70 [-1.86, +0.03] milli-points (about 4%, not established). Predictor AUC 0.84 |
| Ceiling for stopping alone is 31x (oracle), but no available signal gets near it | Final move already held after 25k of 778k nodes (depth 8 or more) |
| Methodology traps found and fixed | macOS ran Photos/AI analysis when plugged in (up to 250% CPU); background-launched jobs were silently demoted to efficiency cores (now checked on every result); a stuck system query (now timed out); a power cut mid-run (now pauses and resumes) |

Decision: deprioritise stopping rules. The next gains come from hardware
placement and configuration, which stage 2 is measuring.

## Stage 2: unmodified Stockfish configurations (150 validation positions, mains power)

Energy per decision relative to Stockfish's default (1 thread, fast core) at the
same node budget, paired by position, 95% bootstrap intervals:

| Configuration | Energy | Same move as default | Time |
|---|---|---|---|
| 1 thread, efficiency core | **0.134-0.137** | 100% (identical search) | 8.5x slower |
| 3 threads, efficiency cores | 0.110-0.126 | 73-87% | 2.6x slower |
| 6 threads, efficiency cores | **0.098-0.122** | 70-85% | 1.2-1.4x slower |
| 2 threads, fast cores | 0.88-0.95 | 70-83% | 2x faster |
| 4 threads, fast cores | 0.65-0.71 | 69-84% | 3.3x faster |
| Hash 16 / 64 / 256 MB (3 efficiency threads) | no measurable difference | | |

- **Exact equal-quality result:** one efficiency-core thread plays the same move as
  one fast-core thread in 100% of positions, for **7.3-7.5x less energy**. It is a
  pure hardware result; the cost is time.
- More threads cost slightly *less* energy per node on efficiency cores (430 vs
  525-655 nJ), but searches with several threads are not the same search: whether
  they are as good per node needs games (stage 3), because 150 positions cannot
  separate the configurations' quality (overlapping regret intervals).
- Measurement protocol: other programs' CPU is measured in every 10 s block, and
  a block is redone above 80% of one core. Without this, efficiency-core energy per
  node varied 630-1,130 nJ with background activity; fast-core points repeated to 1%.
- The equal-quality interpolation (`frontier`, first table) is unreliable on this
  sample (it rates the reference 1-4x against itself) and is not reported.

## Stage 3: equal-clock match on mains power

Unmodified Stockfish, 6 threads on efficiency cores vs 1 thread on a fast core
(Stockfish's default placement), 4 s + 0.04 s, 200 games from paired openings,
one game at a time, no time losses:

| | Result (95%) |
|---|---|
| Strength of the efficiency setup | **-86.9 Elo [-108.8, -65.6]** (W17 D117 L66) |
| Energy ratio | **0.140 [0.137, 0.142]**, 4.2 J vs 29.8 J per game |
| Average power while thinking | 0.71 W vs 5.63 W |

Placing the whole search on efficiency cores saves 86% of the energy at the same
clock but costs ~87 Elo, outside the 50 Elo target. (On battery with Low Power
Mode the same idea cost 43 Elo for 60% savings: the fast core is much faster on
mains.) Equal strength therefore needs either more time for the efficiency
setup, or fast cores for the hardest moves only; APOLLO's earlier prototype was
+34 [16, 53] Elo against Stockfish at equal energy, on battery. Neither has been
re-measured on mains power yet.

### Test 1: the same efficiency setup with twice the clock (8 s + 0.08 s vs 4 s + 0.04 s)

| | Result (95%) |
|---|---|
| Strength of the efficiency setup | **+56.1 Elo [+33.6, +79.0]** (W53 D126 L21; one loss on time) |
| Energy ratio | **0.336 [0.324, 0.352]**, 8.9 J vs 26.4 J per game |
| Thinking time per game | 11.9 s vs 5.4 s |

Twice the time on efficiency cores is clearly stronger than Stockfish's default
and still uses two-thirds less energy. Between 1x (-87 Elo) and 2x (+56 Elo) the
equal-strength point is near 1.5x the clock, which would put energy near 0.2-0.25
(an interpolation, not a measurement). This applies where time is free (analysis,
correspondence play), not to games at a fixed clock. Caveat: the default engine
ran 90% on fast cores in this match (96% in the previous one), which flatters
the efficiency side slightly on strength and penalises it slightly on energy.

### Test 2: efficiency cores, fast cores only for overtime (pilots)

New options in the lean Stockfish (off by default, bench unchanged at 2429098):
`Efficiency Cores` puts the search on the efficiency cores; `Overtime Fast
Threads = N` moves threads 0..N-1 to the fast cores once a move has used its
normal (optimum) time and the search goes on, i.e. on the moves Stockfish
itself judges hard. Verified: 0% fast-core time without overtime, 16% / 61% when
forced with N = 1 / 4.

| Pilot, 6 threads, same 4 s + 0.04 s clock as default Stockfish | Games | Elo (95%) | Energy ratio (95%) |
|---|---|---|---|
| N = 1 fast thread in overtime | 20 | -52 [-107, 0] | **0.342 [0.298, 0.386]** |
| N = 4 fast threads in overtime | 12 | (invalid: Mac slept mid-match) | ~1.05: no saving |

N = 4 costs as much energy as default Stockfish and is dropped. N = 1 spends 5%
of its CPU time on a fast core and saves about two-thirds of the energy; its
strength is not yet known (20 games). It needs the 200-game match before any
conclusion. For comparison, test 1 spent the same energy (0.336) on extra time
instead and was +56 Elo, so where time is free, time beats fast cores.

## Next runs (need mains power and a quiet Mac)

```bash
python3 apollo-lab/lab.py trace --split all --workers 4      # ~2 h: traces + truth
python3 apollo-lab/lab.py screen                            # seconds
python3 apollo-lab/lab.py bench apollo-lab/configs/sf_grid.json --split val --limit 150   # ~1 h
python3 apollo-lab/lab.py frontier                          # paired energy ratios at equal search size
```

## Commit IDs in the records

To publish the project, its history was rebuilt on a single import of Stockfish (13 Dec 2026). Results recorded before then name the code by its earlier commit ID. `feb944e2` is the official Stockfish commit everything builds on.

| ID in the records | Same commit here |
|---|---|
| 32fdfc3f | 58d09a3c Efficiency pipeline |
| cf68d147 | 56c644d4 Bench: per-block background check |
| d4128692 | 9e77f43d Stage 2 results |
| 0d1e6519 | 4487ce13 Stage 3: equal-clock match |
| 39046927 | 2898766f Core placement options (hybrid engine) |

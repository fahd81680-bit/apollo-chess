# APOLLO: chess decisions per joule on Apple Silicon

APOLLO asks a narrow question: **how much energy does a strong chess engine
really need to make a good move, and where does it go?** It is built on
[Stockfish](https://github.com/official-stockfish/Stockfish) (GPLv3) and measured
on a fanless MacBook Air (Apple M5: 4 fast cores, 6 efficiency cores).

Every number below was measured on that machine, on mains power, with the energy
counter macOS keeps for each process. Nothing is simulated.

## Results

| Experiment | Strength vs default Stockfish | Energy vs default Stockfish |
|---|---|---|
| 1 thread on an efficiency core, same search size | identical moves (100% of 150 positions) | **7.3-7.5x less** (8.5x slower) |
| 6 threads on efficiency cores, same clock (200 games) | -87 Elo [-109, -66] | **0.140** [0.137, 0.142] |
| 6 threads on efficiency cores, twice the clock (200 games) | **+56 Elo** [+34, +79] | **0.336** [0.324, 0.352] |
| Efficiency cores + 1 fast thread for hard moves (pilot, 20 games) | -52 Elo [-107, 0] | 0.342 [0.298, 0.386] |
| 88 smarter "when to stop thinking" rules (3,493 positions) | none beat Stockfish's own rule on held-out data | - |

Brackets are 95% confidence intervals. Default Stockfish means one thread on a
fast core, which is where macOS puts it.

What it means:

- **Most of the energy is a hardware choice.** The same search on an efficiency
  core costs about 7x less energy. The price is time.
- **Where time is free (analysis), APOLLO wins outright:** twice the clock on
  efficiency cores is stronger than Stockfish and still uses two-thirds less energy.
- **At a fixed game clock, the gap is not closed yet.** Efficiency cores alone
  lose ~87 Elo. Sending only the hard moves to a fast core is the open experiment.
- **Smarter stopping did not survive validation.** Stockfish's time management is
  already very good; a perfect oracle could save 31x, but no measurable signal
  gets near it.

## How it works

A staged pipeline, cheapest test first, so that weak ideas die early:

1. **Offline replay**: 3,493 positions from real games, each search traced and its
   moves priced by a 2-million-node search. Stopping rules are replayed exactly,
   trained on one split, validated on another, tested on a third.
2. **Fixed positions**: energy and decision quality for engine configurations,
   one search at a time, on a quiet Mac. Each 10-second block is redone if other
   programs were busy, because they change the efficiency cores' clock speed.
3. **Matches**: paired openings, one game at a time, Elo and energy ratio with
   confidence intervals and SPRT.

Results go to [`LEADERBOARD.md`](LEADERBOARD.md); the reasoning and every dead end
to [`AUDIT.md`](AUDIT.md).

## What is in this repository

| Path | What |
|---|---|
| `src/` | Stockfish (dev `feb944e2`, 8 Dec 2026) with three small options, all off by default (bench signature unchanged at 2429098): `Trace` (read-only search summary), `Efficiency Cores`, `Overtime Fast Threads` / `Overtime Start` |
| `apollo-lab/lab.py` | The pipeline: `positions`, `trace`, `screen`, `bench`, `match`, `frontier`, `board` |
| `apollo-lab/arena.py`, `energy.py` | Match runner with energy accounting; per-process energy reader |
| `apollo-lab/data/` | All raw data: positions, traces, deep-search prices, benchmark rows, games |
| `AUDIT.md`, `LEADERBOARD.md` | Findings and ranked results |
| branch `archive/features-v0.1` | The first prototype (phase-aware time, Markov book, entropy, thermal modes), kept for reference |

## Run it

```bash
cd src && make -j profile-build ARCH=apple-silicon COMP=clang && cd ..
python3 apollo-lab/lab.py bench apollo-lab/configs/sf_grid.json --split val --limit 150
python3 apollo-lab/lab.py frontier
```

Energy runs refuse to start on battery, wait for a cool and quiet Mac, and check
which cores each engine really ran on.

## Limits

- Energy is CPU energy as macOS reports it per process; it excludes the display,
  memory and the rest of the machine.
- One machine, one network, very fast time controls (4 s + 0.04 s per game).
- Decision quality on fixed positions is judged by a deeper Stockfish search, not
  by perfect play.

## Credits and licence

Built on Stockfish by the Stockfish developers (see [`AUTHORS`](AUTHORS) and
[`README-Stockfish.md`](README-Stockfish.md)). Like Stockfish, APOLLO is free
software under the GNU General Public License v3 ([`Copying.txt`](Copying.txt)).

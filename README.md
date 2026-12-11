# APOLLO — Maximum intelligence. Minimum computation.

APOLLO is a chess engine for Apple Silicon Macs. It's built on
[Stockfish](https://github.com/official-stockfish/Stockfish), the strongest
open-source engine, and asks one question:

> Can better decisions about *when* and *where* to compute give nearly the
> same chess strength for much less energy?

It plays through the standard UCI protocol, so it works with any chess GUI
(Cute Chess, Arena, Banksia, En Croissant, ...). It runs entirely offline.

## What APOLLO does differently

1. **Uses the right cores.** Apple Silicon has fast cores and efficiency
   cores. We measured that the efficiency cores do the same chess calculation
   for about **57% less energy**. APOLLO searches on them by default.
2. **Stops thinking when thinking can't help.** Once a game is decided, or a
   forced mate is proven, extra calculation can't change the result. APOLLO
   thinks less in those positions.
3. **Doesn't recalculate the known.** A small opening book, built as a Markov
   chain and checked by deep search, answers familiar openings instantly.
4. **Respects heat.** If macOS reports thermal pressure, APOLLO lightens its own
   load before the system has to throttle it.
5. **Keeps the clock safe.** When time is short, it always uses the fast cores.

With `Apollo Mode = off`, APOLLO plays *exactly* like the Stockfish it's based
on. That's verified automatically.

## Results so far

See [docs/BENCHMARKS.md](docs/BENCHMARKS.md) for every measurement, with its
limitations. All numbers come from real games on an M5 MacBook Air, measured
with macOS's per-process energy counter. Nothing is estimated or invented.

## Install and build (macOS, Apple Silicon)

You need Apple's command-line developer tools (`xcode-select --install`).

```bash
git clone <this repository> apollo
cd apollo/src
make -j profile-build ARCH=apple-silicon COMP=clang
```

The first build downloads Stockfish's neural network (about 140 MB). The
program `src/apollo` is the engine.

## Use it in a chess GUI

Add `src/apollo` as a UCI engine, then set **Apollo Mode**:

| Mode | When to use it |
|---|---|
| `economy` | Everyday play and analysis on battery. Lowest energy. |
| `adaptive` | Like economy, but switches to the fast cores in a crisis. |
| `balanced` | Currently the same as adaptive (kept for later tuning). |
| `performance` | Plugged in, maximum strength. Stockfish behaviour plus solved-position stops. |
| `off` | Plain Stockfish, for comparison. |

Optional: set **Apollo Book** to the full path of `apollo-lab/apollo_book.txt`.
The book is used in timed games, never during analysis.

## Run the tests

```bash
tests/apollo_tests.sh
```

This checks Stockfish's benchmark fingerprint, move generation, all modes,
mate, stalemate, the book, simulated heat and a nearly empty clock.

## Repeat the experiments

```bash
python3 apollo-lab/cores.py src/apollo 3000      # energy per position, by core type
benchmarks/run_all.sh                            # the matches in docs/BENCHMARKS.md
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how it fits together
- [docs/RESEARCH.md](docs/RESEARCH.md): the historical ideas, and which earned a place
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): measurements and limitations
- [docs/BASELINE.md](docs/BASELINE.md): the exact Stockfish version used
- [CHANGELOG.md](CHANGELOG.md)
- [README-Stockfish.md](README-Stockfish.md): the original Stockfish readme

## License and credits

APOLLO is a modified version of Stockfish and, like Stockfish, is licensed
under the **GNU General Public License v3** (see `Copying.txt`). Stockfish is
the work of the Stockfish developers (see `AUTHORS`). Almost all of the chess
knowledge in this program is theirs.

# How APOLLO is built

APOLLO is Stockfish plus one small module. That's deliberate: Stockfish's
search, evaluation, move generation, hashing and tablebase code are already
excellent, and we found no profiling evidence that justified rewriting any of
it.

```
             UCI (any chess GUI)
                    |
            Stockfish engine  ----------------------------+
   (search, NNUE evaluation, move generation, TT, Syzygy) |
                    |  a few marked calls "Apollo::..."   |
                    v                                     |
            src/apollo.cpp  (about 300 lines)             |
     +-------------+-------------+---------------+        |
     | core choice | stopping    | opening book  |        |
     | (efficiency | (stakes,    | (Markov chain,|        |
     |  / fast /   |  solved     |  verified)    |        |
     |  sprint)    |  positions) |               |        |
     +------+------+------+------+-------+-------+        |
            |  thermal pressure (macOS), clock guard      |
            +---------------------------------------------+
```

## Where APOLLO touches Stockfish

| File | Change |
|---|---|
| `src/apollo.h`, `src/apollo.cpp` | New: all of APOLLO's logic |
| `src/search.cpp` | Calls at search start (core choice, book, reserve), at each iteration (stopping, telemetry, core changes) and at search end |
| `src/engine.cpp` | Registers options; resets per-game state on `ucinewgame` |
| `src/uci.cpp/.h` | Exposes Stockfish's existing win-rate model to APOLLO |
| `src/ucioption.cpp` | Bug fix: drop-down (combo) options used to exit the program |
| `src/misc.cpp` | Engine name and credits |
| `src/Makefile` | Builds `apollo.cpp`; the program is called `apollo` |

Every call is a no-op with `Apollo Mode = off`. The test suite checks that the
built-in benchmark fingerprint still equals upstream Stockfish's (2429098).

## Decision flow for one move

1. **Start of search** (`begin_search`). Read the mode. Pick efficiency cores
   (economy/adaptive/balanced) or leave scheduling to macOS (performance). If
   the clock is nearly gone (under 1 s, counting 10 increments), use the fast
   cores whatever the mode. If the Mac is hot, use efficiency cores.
2. **Book** (`book_move`). In real games only (not analysis), if the position
   is in the prepared book, play the verified move immediately. The time it
   would have used is *reserved* so that later moves don't simply spend it.
   Otherwise the energy would not be saved.
3. **Each finished iteration** (`time_scale`, `solved`):
   - Stockfish computes its usual time target (best-move stability, falling
     score, effort share).
   - APOLLO multiplies it by the *stakes* factor (0.4–1.0, from depth 10 on),
     by the energy setting, and by 0.6 under heavy thermal pressure.
   - Stop at once in a solved position: tablebase root, or a proven mate
     shorter than the last one.
   - Adaptive/balanced: sprint to the fast cores if the score is collapsing
     and the best move just changed.
4. **Every search thread** checks for a requested core change at each new
   depth and each root move (`apply_core_request`). That costs one relaxed
   atomic read.

## How "choose a core" works on macOS

macOS does not let programs pin threads to cores. It does let each thread
declare a Quality-of-Service class. On Apple Silicon, `QOS_CLASS_BACKGROUND`
threads run on the efficiency cores. APOLLO calls
`pthread_set_qos_class_self_np` on its own search threads. It never needs admin
rights and never changes any system setting.

## Modes

| Mode | Cores | Threads | Stopping | Sprint |
|---|---|---|---|---|
| off | macOS decides | yours | Stockfish's | – |
| performance | macOS decides | 1 (change freely) | Stockfish's + solved positions | – |
| balanced | efficiency | 3 | stakes + solved | yes |
| economy | efficiency | 3 | stakes + solved | – |
| adaptive | efficiency | 3 | stakes + solved | yes |

Choosing a mode sets Threads to the value shown; you can change it afterwards.
Individual switches for experiments: `Apollo Cores`, `Apollo Sprint`,
`Apollo Stopping`, `Apollo Solved`, `Apollo Thermal`, `Apollo Reserve`,
`Apollo Energy` (a percentage time budget), `Apollo Book`, `Apollo Telemetry`.

## The lab (`apollo-lab/`, Python standard library only)

| Script | Purpose |
|---|---|
| `energy.py` | Reads macOS's per-process energy counter (no admin rights) |
| `cores.py` | Energy per position on fast vs efficiency cores |
| `arena.py` | Paired-opening matches with clock, energy per move, Elo and SPRT |
| `make_openings.py` | Reproducible opening set |
| `stopping_study.py`, `stopping_analyse.py` | Offline optimal-stopping study |
| `build_book.py` | Builds the Markov-chain opening book |
| `report.py` | Summarises match logs |

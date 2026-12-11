# Changelog

## 0.1 (December 2026)

- Baseline: Stockfish `feb944e2`, verified (bench 2429098, perft).
- Energy lab: per-process energy meter, match runner with energy per move,
  opening generator, offline stopping study.
- Efficiency-core search through macOS Quality of Service; fast-core clock guard.
- Stakes-based stopping (fitted on 488 positions); solved-position stop with a
  mate-progress guarantee.
- Markov-chain opening book (800 positions) with time reserve.
- Thermal-pressure controller with hysteresis.
- Modes: off / performance / balanced / economy / adaptive.
- Fix: Stockfish combo options exited the program when set.
- Tried and changed: sprinting to fast cores on Stockfish's "urgency" signal
  fired in about 70% of moves and doubled energy use. It's now limited to
  collapsing-score emergencies.
- Measured and rejected as a decision signal: root-effort entropy (no gain
  over Stockfish's existing effort measure).

# Baseline

- Upstream: https://github.com/official-stockfish/Stockfish
- Commit: `feb944e2d7a5549e46a7fa741422e2729b4be706` ("Revert #7379", 8 Dec 2026)
- Network: `nn-6abd563d6cfa.nnue` (embedded)
- Build: `make -j profile-build ARCH=apple-silicon COMP=clang` (Apple clang 21)
- Bench fingerprint: 2429098, which matches upstream
- Perft: 5 standard positions verified

Test machine: MacBook Air, Apple M5 (4 "Super" fast cores and 6 efficiency
cores), 16 GB, macOS 27.0, fanless. All measurements so far were taken on
battery power with Low Power Mode **on**.

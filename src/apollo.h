/*
  APOLLO, an energy-efficient chess engine derived from Stockfish
  Copyright (C) 2026 The APOLLO developers
  Stockfish copyright (C) 2004-2026 The Stockfish developers (see AUTHORS file)

  APOLLO is free software: you can redistribute it and/or modify it under the
  terms of the GNU General Public License as published by the Free Software
  Foundation, either version 3 of the License, or (at your option) any later
  version. See Copying.txt.
*/

// All of APOLLO's decision-making lives in apollo.h / apollo.cpp. Stockfish's own
// files only contain short calls into this module (search for "Apollo::"). With
// "Apollo Mode" set to Off, those calls change nothing and the engine plays
// exactly like the Stockfish version it was built from.

#ifndef APOLLO_H_INCLUDED
#define APOLLO_H_INCLUDED

#include <atomic>
#include <functional>
#include <string>

#include "misc.h"
#include "types.h"

namespace Stockfish {

class OptionsMap;
class Position;

namespace Apollo {

// Which kind of CPU core the search should ask macOS for.
enum CoreClass : int {
    CORE_UNMANAGED,  // leave the decision to macOS, as Stockfish does
    CORE_FAST,
    CORE_EFFICIENT
};

// Register the UCI options. onThreads(n) is called when a mode recommends a thread count.
void add_options(OptionsMap&, std::function<void(int)> onThreads);

void new_game();

// ---- Called on the main search thread ----

// Start of a search. Reads the options, decides the starting core type.
void begin_search(const OptionsMap&, TimePoint ourTime, TimePoint ourIncrement);

// Clock time saved by book moves, which should not be spent on later moves.
TimePoint reserved_time(TimePoint ourTime);

// The prepared opening move for this position, or Move::none().
Move book_move(const Position&, TimePoint optimumTime);

// What the main thread knows after finishing one iteration.
struct Iteration {
    int    depth;        // depth just completed
    int    stable;       // iterations since the best move last changed
    double effort;       // share of all nodes spent on the best move (0..1)
    double entropy;      // Shannon entropy of the root effort distribution, bits
    double urgency;      // Stockfish's own demand for time; 1 = normal
    double fallingEval;  // Stockfish's measure of a dropping score; 1 = steady
    Value  score;        // score of the best move
    bool   exact;        // score is not just a bound
    bool   rootInTB;     // position is solved by endgame tablebases
};

// Multiplier for the time Stockfish intends to spend on this move.
double time_scale(const Iteration&, const Position& root);

// True if thinking further cannot change the result (solved position).
bool solved(const Iteration&);

// Remember the final score, for the next move of the game.
void end_search(Value score);

// ---- Called by every search thread at cheap, regular points ----

// Move the calling thread to the requested kind of core, if the request changed.
extern std::atomic<int> requestedCore;
void                    apply_core_request();

bool telemetry();

// ---- Exposed for tests ----

// Turns raw thermal readings into a steady level: rises at once, falls only
// after the reading has stayed lower for CoolDownMs.
struct ThermalFilter {
    static constexpr TimePoint CoolDownMs = 20000;

    int       level     = 0;
    TimePoint lowerFrom = 0;

    int update(int reading, TimePoint now);
};

}
}

#endif

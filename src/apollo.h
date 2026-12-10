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
// files only contain short, clearly marked calls into this module. With
// "Apollo Mode" set to Off, every one of those calls does nothing and the
// engine behaves exactly like the Stockfish version it was built from.

#ifndef APOLLO_H_INCLUDED
#define APOLLO_H_INCLUDED

#include <atomic>

#include "types.h"

namespace Stockfish {

class OptionsMap;

namespace Apollo {

// Which kind of CPU core the search should ask macOS for.
enum CoreClass : int {
    CORE_UNMANAGED,  // leave the decision to macOS, as Stockfish does
    CORE_FAST,
    CORE_EFFICIENT
};

// Register the UCI options.
void add_options(OptionsMap&);

// Called once per search, on the main search thread, before searching starts.
void begin_search(const OptionsMap&);

// Called by every search thread at cheap, regular points. Moves the calling
// thread to the requested kind of core if the request has changed.
extern std::atomic<int> requestedCore;
void                    apply_core_request();

bool telemetry();

}
}

#endif

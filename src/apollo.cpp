/*
  APOLLO, an energy-efficient chess engine derived from Stockfish
  Copyright (C) 2026 The APOLLO developers
  Stockfish copyright (C) 2004-2026 The Stockfish developers (see AUTHORS file)

  APOLLO is free software: you can redistribute it and/or modify it under the
  terms of the GNU General Public License as published by the Free Software
  Foundation, either version 3 of the License, or (at your option) any later
  version. See Copying.txt.
*/

#include "apollo.h"

#include "ucioption.h"

#ifdef __APPLE__
    #include <pthread.h>
    #include <pthread/qos.h>
#endif

namespace Stockfish::Apollo {

std::atomic<int> requestedCore{CORE_UNMANAGED};

namespace {
bool telemetryOn = false;
}

void add_options(OptionsMap& options) {
    options.add("Apollo Cores", Option("auto var auto var fast var efficient", "auto"));
    options.add("Apollo Telemetry", Option(false));
}

void begin_search(const OptionsMap& options) {
    telemetryOn   = bool(options["Apollo Telemetry"]);
    requestedCore = options["Apollo Cores"] == "fast"      ? CORE_FAST
                  : options["Apollo Cores"] == "efficient" ? CORE_EFFICIENT
                                                           : CORE_UNMANAGED;
}

bool telemetry() { return telemetryOn; }

void apply_core_request() {
#ifdef __APPLE__
    // macOS does not let a program pick a core. It does let a thread declare how
    // urgent its work is (Quality of Service), and on Apple Silicon BACKGROUND
    // work is kept on the efficiency cores.
    thread_local int current = CORE_UNMANAGED;
    const int        wanted  = requestedCore.load(std::memory_order_relaxed);
    if (wanted == current)
        return;
    current = wanted;
    pthread_set_qos_class_self_np(wanted == CORE_EFFICIENT ? QOS_CLASS_BACKGROUND
                                  : wanted == CORE_FAST    ? QOS_CLASS_USER_INITIATED
                                                           : QOS_CLASS_DEFAULT,
                                  0);
#endif
}

}

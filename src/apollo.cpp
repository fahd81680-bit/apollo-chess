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

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <unordered_map>

#include "position.h"
#include "uci.h"
#include "ucioption.h"

#ifdef __APPLE__
    #include <libkern/OSThermalNotification.h>
    #include <notify.h>
    #include <pthread.h>
    #include <pthread/qos.h>
#endif

namespace Stockfish::Apollo {

std::atomic<int> requestedCore{CORE_UNMANAGED};

namespace {

// Snapshot of the options, taken at the start of each search.
struct Settings {
    bool   on = false, telemetry = false;
    bool   stopping = false, solved = false, sprint = false, thermal = false, reserve = false;
    int    cores  = CORE_UNMANAGED;
    double energy = 1.0;
} cfg;

// State that carries over from move to move within a game.
struct GameState {
    TimePoint reserved     = 0;
    int       matePlies    = VALUE_MATE;  // length of the last forced mate we found
    TimePoint lastThermal  = 0;
} game;

ThermalFilter thermal;
bool          clockIsLow = false;

// Below this much time per move there is nothing worth saving, and efficiency
// cores could be slow to react. Use the fast cores and keep the clock safe.
// (In our first match, 4 of 210 games were lost on time on efficiency cores at
// 0.4-0.7 s left, when other programs briefly crowded those cores.)
constexpr TimePoint LowClockMs = 1000;

// Sprint to the fast cores only in an emergency: the score is falling sharply
// (Stockfish's fallingEval near its ceiling of 1.73) and the best move has just
// changed. Stockfish's overall urgency alone is no good: in our stopping study
// it exceeded 1.5 in 71% of moves.
constexpr double SprintFallingEval = 1.5;

// Optimal stopping (see stakes_scale); fitted in apollo-lab/stopping_analyse.py
constexpr double StakesReference  = 0.05;
constexpr double StakesExponent   = 0.3;
constexpr int    MinStoppingDepth = 10;

struct BookEntry {
    std::string move;
    int         cp;
};
std::unordered_map<Key, BookEntry> book;

std::string load_book(const std::string& path) {
    book.clear();
    if (path.empty())
        return "Apollo book closed";

    std::ifstream file(path);
    std::string   line;
    while (std::getline(file, line))
    {
        std::stringstream ss(line);
        std::string       fen, move, cp;
        if (std::getline(ss, fen, ';') && std::getline(ss, move, ';') && std::getline(ss, cp, ';'))
        {
            Position pos;
            if (!pos.set(fen + " 0 1", false).has_value()
                && UCIEngine::to_move(pos, move) != Move::none())
                book[pos.key()] = {move, std::atoi(cp.c_str())};
        }
    }
    return "Apollo book: " + std::to_string(book.size()) + " positions";
}

// macOS thermal pressure: 0 nominal, 1 moderate, 2 heavy, 3+ critical.
int read_thermal_pressure() {
    // For tests: pretend to be hot without heating up a real Mac.
    static const char* fake = std::getenv("APOLLO_FAKE_THERMAL");
    if (fake)
        return std::atoi(fake);
#ifdef __APPLE__
    static const int token = [] {
        int t;
        return notify_register_check(kOSThermalNotificationPressureLevelName, &t)
                == NOTIFY_STATUS_OK
               ? t
               : -1;
    }();
    u64 state = 0;
    if (token >= 0 && notify_get_state(token, &state) == NOTIFY_STATUS_OK)
        return int(state);
#endif
    return 0;
}

void poll_thermal() {
    const TimePoint t = now();
    if (cfg.thermal && t - game.lastThermal >= 2000)
    {
        game.lastThermal = t;
        thermal.update(read_thermal_pressure(), t);
    }
}

int thermal_level() { return cfg.thermal ? thermal.level : 0; }

void request_core(int core) {
    // Safety first (clock), then heat, then preference.
    if (cfg.cores != CORE_UNMANAGED && clockIsLow)
        core = CORE_FAST;
    else if (thermal_level() >= 1)
        core = CORE_EFFICIENT;
    requestedCore.store(core, std::memory_order_relaxed);
}

}  // namespace

int ThermalFilter::update(int reading, TimePoint t) {
    if (reading >= level)
        level = reading, lowerFrom = 0;
    else if (!lowerFrom)
        lowerFrom = t;
    else if (t - lowerFrom >= CoolDownMs)
        level--, lowerFrom = t;  // step down one level at a time
    return level;
}

void add_options(OptionsMap& options, std::function<void(int)> onThreads) {

    // Simple choice for people...
    options.add("Apollo Mode",
                Option("off var off var performance var balanced var economy var adaptive", "off",
                       [onThreads](const Option& o) {
                           // Three efficiency cores do the work of about one fast core
                           onThreads(o == "economy" || o == "adaptive" || o == "balanced" ? 3 : 1);
                           return std::nullopt;
                       }));

    // ...and individual switches for experiments. They act only if a mode is on.
    options.add("Apollo Cores",
                Option("auto var auto var system var fast var efficient", "auto"));
    options.add("Apollo Sprint", Option(true));
    options.add("Apollo Stopping", Option(true));
    options.add("Apollo Solved", Option(true));
    options.add("Apollo Thermal", Option(true));
    options.add("Apollo Reserve", Option(true));
    options.add("Apollo Energy", Option(100, 10, 100));
    options.add("Apollo Book", Option("", [](const Option& o) { return load_book(o); }));
    options.add("Apollo Telemetry", Option(false));
}

void new_game() { game = GameState(); }

void begin_search(const OptionsMap& options, TimePoint ourTime, TimePoint ourIncrement) {
    const Option& mode  = options["Apollo Mode"];
    const Option& cores = options["Apollo Cores"];

    cfg           = Settings();
    cfg.on        = mode != "off";
    cfg.telemetry = bool(options["Apollo Telemetry"]);

    if (cfg.on)
    {
        cfg.stopping = bool(options["Apollo Stopping"]) && mode != "performance";
        cfg.solved   = bool(options["Apollo Solved"]);
        cfg.thermal  = bool(options["Apollo Thermal"]);
        cfg.reserve  = bool(options["Apollo Reserve"]);
        cfg.sprint   = bool(options["Apollo Sprint"]) && (mode == "adaptive" || mode == "balanced");
        cfg.energy   = int(options["Apollo Energy"]) / 100.0;
        cfg.cores    = cores == "system"      ? CORE_UNMANAGED
                     : cores == "fast"        ? CORE_FAST
                     : cores == "efficient"   ? CORE_EFFICIENT
                     : mode == "performance"  ? CORE_UNMANAGED
                                              : CORE_EFFICIENT;
    }

    clockIsLow = ourTime > 0 && ourTime + 10 * ourIncrement < LowClockMs;
    poll_thermal();
    request_core(cfg.cores);
}

TimePoint reserved_time(TimePoint ourTime) {
    return cfg.reserve ? std::min(game.reserved, ourTime / 2) : 0;
}

Move book_move(const Position& pos, TimePoint optimumTime) {
    if (!cfg.on || book.empty())
        return Move::none();

    const auto it = book.find(pos.key());
    if (it == book.end() || pos.rule50_count() > 12)
        return Move::none();

    // to_move() also verifies legality, so a hash collision cannot hurt us
    const Move m = UCIEngine::to_move(pos, it->second.move);
    if (m != Move::none())
        game.reserved += optimumTime;
    return m;
}

// How much the expected game result still depends on this decision. With W and
// L the win and loss probabilities, W(1-W) + L(1-L) is near zero when the game
// is already decided (won, lost or dead drawn) and largest when it hangs in the
// balance. Our stopping study found that wrong moves made after short searches
// cost 20x more in the top quarter of positions by this measure than in the
// bottom quarter, so in low-stakes positions we accept a shorter search.
static double stakes_scale(Value v, const Position& pos) {
    const double w = UCIEngine::win_rate(v, pos) / 1000.0, l = UCIEngine::win_rate(-v, pos) / 1000.0;
    const double stakes = w * (1 - w) + l * (1 - l);
    return std::clamp(std::pow(std::max(stakes, 0.002) / StakesReference, StakesExponent), 0.4, 1.0);
}

double time_scale(const Iteration& it, const Position& pos) {
    if (!cfg.on)
        return 1.0;

    poll_thermal();
    request_core(cfg.sprint && it.fallingEval >= SprintFallingEval && it.stable == 0 ? CORE_FAST
                                                                                   : requestedCore.load());

    double scale = cfg.energy;

    // Never cut short on the evidence of a shallow search alone
    if (cfg.stopping && it.depth >= MinStoppingDepth && it.exact && !is_decisive(it.score))
        scale *= stakes_scale(it.score, pos);

    if (thermal_level() >= 2)
        scale *= 0.6;  // too hot: lighten the load before macOS throttles us

    return scale;
}

bool solved(const Iteration& it) {
    if (!cfg.solved)
        return false;

    // The tablebases have already ranked every move perfectly
    if (it.rootInTB)
        return it.depth >= 8;

    // A proven forced mate. Stop as soon as it is shorter than the one found on
    // the previous move, which guarantees that we make progress.
    return it.exact && is_mate(it.score) && VALUE_MATE - it.score < game.matePlies;
}

void end_search(Value score) { game.matePlies = is_mate(score) ? VALUE_MATE - score : VALUE_MATE; }

bool telemetry() { return cfg.telemetry; }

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

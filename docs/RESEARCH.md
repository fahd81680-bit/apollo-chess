# Research notes: old ideas, measured

APOLLO's rule: a historical technique earns a place in the engine only if it
pays for itself in measurements. For each one below we give: how it worked,
why it was cheap, whether chess engines already use it, what it could do for
APOLLO, and how we measured it.

References are listed at the end. Where we have not been able to measure
something yet, we say so.

---

## 1. Apollo Guidance Computer: priority scheduling and shedding load

**How it worked.** The AGC (about 2 K words of erasable memory, about 85,000
instructions per second) ran a small *Executive* that gave every job a
priority, plus a *Waitlist* for short timed tasks. During the Apollo 11 landing,
a radar switch setting flooded the computer with unneeded work. The famous
1201/1202 alarms meant the Executive had run out of job slots. It restarted,
kept the jobs that mattered for landing, and dropped the rest. The landing went
on.

**Why it was efficient.** Nothing was sized for the worst case. The machine
promised to finish the *important* work in time and treated everything else as
optional.

**In chess engines today?** Partly. Stockfish's time manager already adapts
thinking time to how unsettled the search is. Nobody schedules by *energy*.

**For APOLLO.** The efficiency cores are the default "job slot". A critical
position is promoted to the fast cores (*sprint*). When the clock is short, the
clock outranks energy and the search moves to the fast cores. When the Mac is
hot, heat outranks preference and the search is held on efficiency cores (see
`request_core()` in `src/apollo.cpp`).

**Measured by.** Elo and joules per game against Stockfish, and time-forfeit
counts (see BENCHMARKS.md).

## 2. Fixed-point arithmetic

**How it worked.** The AGC had no floating-point hardware. Numbers were
15-bit fixed-point fractions with scale factors the programmers tracked by
hand, using double precision only where needed.

**Why it was efficient.** Integer hardware is small, fast and low-power.

**In chess engines today?** Yes, and thoroughly. Stockfish's NNUE network runs
on 8- and 16-bit integers with NEON dot-product instructions on Apple Silicon.
Search scores are integers.

**For APOLLO.** Nothing to add. The few floating-point operations APOLLO adds
run once per search *iteration* (a few dozen times per move), not per position,
so they cost nothing measurable.

## 3. Shannon's chess paper (1950)

**How it worked.** Shannon set out minimax search with an evaluation function.
He separated "Type A" (search everything to a fixed depth) from "Type B" (search
only plausible moves, and further in unsettled positions). He also argued that
the machine should stop analysing a line once it becomes quiet.

**In chess engines today?** Entirely. Alpha-beta, quiescence search,
reductions and extensions are Type B in modern form.

**For APOLLO.** We apply Shannon's "only think where it matters" one level up,
to the whole *move decision* rather than to individual lines.

## 4. Shannon entropy

**How it worked.** H = -Σ p log2 p measures uncertainty in bits.

**For APOLLO.** We measure the entropy of how the search spreads its effort
over the root moves. It costs one pass over about 30 numbers per iteration.

**Measured result (stopping study, 488 positions).** As a single signal, entropy
predicts where shallow searches go wrong very well. The quarter of positions
with the lowest entropy had about 1/24 of the regret of the highest quarter.
*But* Stockfish already uses a nearly identical signal: the share of nodes
spent on the best move. Adding entropy on top of Stockfish's rule gave no
improvement we could detect. Entropy is therefore reported in telemetry but
**does not drive decisions**. Measured, not assumed.

## 5. Markov chains

**How it worked.** States plus transition probabilities. Shannon himself used
Markov models of English text.

**For APOLLO.** The opening book (`apollo-lab/build_book.py`) is a sparse Markov
chain. Positions are states. Opponent replies get probabilities, and we always
prepare the position most likely to be reached next. Only 800 positions are
stored (about 80 KB of text), not a giant matrix. Our *own* move in each
position is chosen by a deep search, never by popularity, as the brief
required. Hash collisions cannot cause an illegal move: every book move is
re-checked for legality before it is played.

**Limitation.** The probabilities come from engine evaluations, not from human
games, because we have not downloaded a game database.

**Not done: Markov move ordering inside the search.** Book positions run out by
about move 8. Beyond that, a transition table has nothing to say that
Stockfish's history tables don't already know better.

## 6. Bellman's dynamic programming and precomputed tables

**How it worked.** Solve sub-problems once, store the answers, and look them up.

**In chess engines today?** Yes. Endgame tablebases (Thompson's retrograde
analysis, today Syzygy) are dynamic programming over all positions with few
pieces. Transposition tables reuse sub-results within a search.

**For APOLLO.** The "solved position" stop: once the root is in a tablebase,
or a forced mate has been proven that is shorter than the last one, more
search cannot improve the move. APOLLO stops. Stockfish keeps searching until
its normal time is up. The mate rule includes a progress guarantee: each
stop needs a strictly *shorter* mate than the previous move, so the engine
cannot wander in circles. Syzygy files are not installed on this Mac yet (a
download of about 1 GB for 5 pieces), so the tablebase part is coded and
switchable but not yet measured.

## 7. Optimal stopping, value of information, bounded rationality

**How it worked.** Wald's sequential analysis (1940s): keep sampling until the
evidence is strong enough, then stop. Simon's bounded rationality (1955):
real decision-makers "satisfice" and stop when good enough. Russell and Wefald
(1991): compute only while the expected improvement in the decision is worth
the cost of computing.

**In chess engines today?** Wald's SPRT is how Stockfish decides whether a
patch is accepted. Stockfish's time manager is a hand-tuned stopping rule
based on best-move stability.

**For APOLLO.** We extend, not replace, Stockfish's rule. The added question
is: *how much can this decision still change the game result?* With win
probability W and loss probability L from Stockfish's own model,
W(1-W) + L(1-L) is near zero when the game is already decided or dead drawn,
and largest when it hangs in the balance. Thinking time is scaled by
(stakes / 0.05)^0.3, kept between 0.4 and 1.0, and only after depth 10, so a
shallow search never decides on its own.

**Measured result.** Mistakes made after short searches cost about 20 times
more in the top quarter of positions by stakes than in the bottom quarter. At
equal computation, the stakes rule lowered the average cost of mistakes by
about 7–17%, and the 95% interval only just excludes zero. That is a small
gain. Its real job is to stop spending energy on games that are already
decided.

## 8. Feedback control with hysteresis

**How it worked.** A thermostat switches on below one temperature and off
above another, so it doesn't chatter.

**For APOLLO.** The thermal controller reads macOS's thermal-pressure level
(a public API that needs no admin rights). It reacts to rising heat at once,
and relaxes only after 20 seconds of cooler readings, one level at a time
(`ThermalFilter`). Moderate pressure holds the search on efficiency cores.
Heavy pressure also trims thinking time by 40%.

**Limitation.** In our tests the Mac never reached even moderate pressure, so
this has been tested by simulation only (`APOLLO_FAKE_THERMAL`).

## 9. Successive approximation

Iterative deepening (search depth 1, then 2, then 3…) is successive
approximation, introduced to chess by Slate and Atkin's Chess 4.x (1970s). It
is what makes any stopping rule possible: at every moment there is a usable
answer. Stockfish already does it. APOLLO's decisions are all made at
iteration boundaries.

## What actually gave the big win: the hardware's own efficiency

None of the above is the biggest lever. Apple Silicon's efficiency cores do the
same chess calculation for **about 57% less energy per position** than the fast
cores (560 vs 1,316 nanojoules on this M5, measured). This is the Apollo lesson
in its purest form: use the most efficient resource for routine work, and keep
the powerful one for emergencies.

## References

- C. E. Shannon, "Programming a Computer for Playing Chess", *Philosophical Magazine* 41 (314), 1950.
- C. E. Shannon, "A Mathematical Theory of Communication", *Bell System Technical Journal* 27, 1948.
- E. C. Hall, *Journey to the Moon: The History of the Apollo Guidance Computer*, AIAA, 1996.
- F. O'Brien, *The Apollo Guidance Computer: Architecture and Operation*, Springer-Praxis, 2010.
- D. Eyles, "Tales from the Lunar Module Guidance Computer", AAS Guidance and Control Conference, 2004.
- R. Bellman, *Dynamic Programming*, Princeton University Press, 1957.
- H. A. Simon, "A Behavioral Model of Rational Choice", *Quarterly Journal of Economics* 69 (1), 1955.
- A. Wald, *Sequential Analysis*, Wiley, 1947.
- Y. S. Chow, H. Robbins, D. Siegmund, *Great Expectations: The Theory of Optimal Stopping*, Houghton Mifflin, 1971.
- S. Russell, E. Wefald, *Do the Right Thing: Studies in Limited Rationality*, MIT Press, 1991.
- D. E. Knuth, R. W. Moore, "An Analysis of Alpha-Beta Pruning", *Artificial Intelligence* 6, 1975.
- A. L. Zobrist, "A New Hashing Method with Application for Game Playing", Univ. of Wisconsin TR 88, 1970.
- D. J. Slate, L. R. Atkin, "CHESS 4.5 – The Northwestern University Chess Program", in *Chess Skill in Man and Machine*, Springer, 1977.
- K. Thompson, "Retrograde Analysis of Certain Endgames", *ICCA Journal* 9 (3), 1986.
- Y. Nasu, "Efficiently Updatable Neural-Network-based Evaluation Functions for Computer Shogi", 2018.
- Apple, *Energy Efficiency Guide for Mac Apps*: Prioritize Work with Quality of Service Classes.

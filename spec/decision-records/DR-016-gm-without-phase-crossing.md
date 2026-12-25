# DR-016: a loop gain with no −180° crossing stays invalid for GM ≥ 10 dB

- **Status**: proposed
- **Date**: 2026-12-23
- **Author**: builder, issue #1015
- **Ratifies against / input to**: issue #1015 and the `Stability` row of
  `spec/target-spec.md` (this record does not ratify itself — see Status notes)
- **Supersedes**: N/A (no prior record governs an absent crossing; the rule so
  far is the paired screen's own row reader, `margins()` in
  `sim/bin/rcz-shelf-691.py`)

## Context

The ratified Stability row requires PM ≥ 45° and GM ≥ 10 dB worst corner
(DR-006). The paired stability screen for #691 (`sim/bin/rcz-shelf-691.py`)
grades each grid point from klt's `gain_margin_db` against `GM_MIN`. It refuses
to advance while any row is invalid: `advance()` requires an empty invalidity
reason on every baseline row and every shelf row, and a shelf row must also pass
both limits.

PR #1014 (merged 2026-12-21, `662fa67c`) committed the #1011 diagnostic record,
`sim/loop-gain/diagnostics/20261221-172245-edbfee8-gm-no-crossing/`. On the
baseline at tt / 27 °C / 3.30 V, 4.7 µF and 500 mΩ, at 10 µA, 30 µA, 100 µA,
300 µA and 1 mA, klt reports `gain_margin_db is unavailable
(no_downward_phase_crossing)` on the production sweep to 1e9 Hz and on a sweep
extended to 1e12 Hz, and the committed complex response has status
`absent_in_range` on both. No gain margin exists to read on those five legs.
Each is an invalid row, so the screen's typical stage cannot advance for any
design, the baseline included.

Facts the decision rests on, all from that record:

- **The crossing is absent on both sweeps.** Two batch jobs measured each leg,
  production and extended, and their samples on the shared grid are identical.
  Eighteen fleet jobs in all; none ran locally.
- **Absence is not a wide margin.** The smallest |1 + T| is 0.301–0.869 on the
  five legs, against 0.294–0.831 on the 10 mΩ controls, which differ in ESR
  alone and have 42–69 dB of gain margin.
- **Phase margin exists on every leg and is below 45° on four**: 17.92°,
  17.47°, 22.76°, 33.87° and 53.63°.
- **klt's gain margin is reproducible on the controls.** Read from the
  committed complex response with klt's own definition it equals klt's to four
  decimals on every control, and within 0.19 dB read at the negative real axis.
- **Gain above 10 MHz is not interpreted.** It is a property of the linearised
  model, as the #360 record found, so the extended sweep's status is evidence
  that no crossing hides just past 1e9 Hz and nothing more.
- **The 2026-12-21 screen had already shown the same five baseline legs.**
  `sim/loop-gain/diagnostics/20261221-150121-05f0458-rcz-shelf/` carries eight
  invalid rows, five of them baseline at these legs, and a REVISE disposition
  for #691.

## Decision

A loop gain with no −180° crossing in the simulated range stays an **invalid**
result for the Stability row's GM ≥ 10 dB clause. No gain margin is read for it
and none is inferred: it is never reported as a number or as infinite, and it is
never a pass. The rule that grades the row does not change.

What changes is what the paired screen says about it. When invalid baseline rows
keep a stage from advancing, the report names each one, by condition and reason,
as blocking, in `tables.md` and in `verdict.json` under
`blocking_baseline_rows`. It does so whichever failure leads `next_action`.

This record is **`proposed`, not ratified**. `keep-invalid` was chosen on #1015
by auto-selection under `--yolo` (confidence 74%) in the attended
`/fleet:decide` round `20261223-r49` (`r49-s11`). That is not an operator
ruling. An operator ruling on #1015 is what ratifies it.

As this record directs, the Stability row in `spec/target-spec.md`,
`PM_MIN`/`GM_MIN` in `sim/bin/_fleet_campaign.py` and the `advance()` gate are
unchanged.

## Alternatives considered

- **Grade by PM alone where the production and extended sweeps both return
  `absent_in_range`** (`pm-only`). Its case: a loop that never reaches −180°
  with |T| ≥ 1 has no gain margin to lose, which a Bode reading would call an
  infinite one, so the GM clause is met rather than unmeasurable. The absence is
  proven on two sweeps, and PM alone still fails four of the five legs, so it is
  not a looser pass in practice. Not chosen: it replaces the ratified row's GM
  clause with a new qualification rule on the strength of an auto-selected
  option rather than an operator ruling; an infinity is not a number and this
  repository records numbers; and "no crossing" does not by itself separate a
  robust loop from a marginal one, since these legs come as close to −1 as the
  controls that have 42–69 dB of gain margin. The proof of absence past 1e9 Hz
  also rests on a frequency range the record does not interpret.
- **PM plus a companion robustness bound** (`companion-bound`). Its case: it
  keeps a bound on the loop's distance from −1 where GM cannot. Not chosen: the
  #1011 record measured three candidate quantities, a |T| bound inside a sector
  about the negative real axis, the smallest |1 + T|, and a phase-blind |T|
  bound above crossover, and supplies no qualified threshold for any of them.
  The smallest |1 + T| does not separate the five legs from their controls, and
  the phase-blind bound reads the same on all 17 responses. A bound needs a
  justified limit before it can grade a row.
- **Request klt's all-crossings metric `gain_margin_min_db` with a limit**
  (`klt-all-crossings`). Its case: it uses the tool's explicit no-crossing
  status instead of this repository's reading of a missing value. Not chosen:
  it was not run in #1011, and the klt contract passes a band with no crossing
  as `value: null, status: pass`, a pass without a number, against the standing
  convention that a missing gain margin is never a number and never a pass. It
  would need a decision record of equal authority anyway.

Each stays open to an operator on #1015 and in #691's own ruling. An operator
adopting one supersedes this record with a new one rather than editing it.

## Consequences

- The qualification rule is untouched, and the affected grid points stay
  visible. Every paired-screen record minted from now on names the baseline
  rows that block its stage instead of only asking for invalid measurements to
  be resolved.
- **Cost: while the baseline has such rows, no candidate on this grid can
  advance.** The five 4.7 µF / 500 mΩ light-load legs keep the typical stage
  closed for every design, so the PVT, Iq and load-transient stages are not
  reached. No change to the candidate network opens them, because the blocking
  rows are the baseline's own measurements. Only a change to the screen's grid
  (`grid()`) or to the qualification rule can open them, and this record makes
  neither.
- The 2026-12-21 screen's eight invalid rows and its REVISE disposition for
  #691 stand. No committed record under `sim/` is rewritten; the new section
  appears only in records minted after this one.
- Handed onward, not settled here: **#691 still needs its own ruling.** This
  record decides how an absent crossing is graded. It does not decide whether
  the #691 grid should carry a point the baseline cannot be graded at.

## Status notes

Stays `proposed` until an operator ratifies `keep-invalid` on #1015; look for
that ruling on the issue. The choice recorded here was auto-selected under
`--yolo` (confidence 74%), round `20261223-r49`, `r49-s11`, and carries no
operator authority. An operator choosing another option supersedes this record
with a new one. That ratification is separate from #691's own ruling.

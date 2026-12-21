# Gain margin at 4.7 µF / 500 mΩ where the loop phase has no −180° crossing (issue #1011)

**All five baseline legs are unresolved against GM ≥ 10 dB.** The batch fleet measured the baseline at tt / 27 °C / 3.30 V, 4.7 µF and 500 mΩ, at 10, 30, 100 and 300 µA and 1 mA. On each leg the loop gain never crosses the negative real axis, on the production sweep to 1e9 Hz and on a sweep extended to 1e12 Hz, so no gain margin exists to grade. The loop-gain bench can show that the crossing is absent and how close each loop comes to −1. It cannot produce a gain margin for these legs under the existing rule. How the ratified row is evidenced here is a qualification decision, named below and tracked in #1015. This record applies no rule. [Tables](tables.md) · [Machine results](results.json)

## Result

| 500 mΩ load | PM | klt GM | Response status, to 1e9 Hz and to 1e12 Hz | Outcome under the existing rule |
|---|---:|---|---|---|
| 10 µA | 17.92° | unavailable | `absent_in_range`, `absent_in_range` | unresolved |
| 30 µA | 17.47° | unavailable | `absent_in_range`, `absent_in_range` | unresolved |
| 100 µA | 22.76° | unavailable | `absent_in_range`, `absent_in_range` | unresolved |
| 300 µA | 33.87° | unavailable | `absent_in_range`, `absent_in_range` | unresolved |
| 1 mA | 53.63° | unavailable | `absent_in_range`, `absent_in_range` | unresolved |

klt reports `[transfer_metric_unavailable] measurement 'gm': gain_margin_db is unavailable (no_downward_phase_crossing)` on all ten jobs for these legs and marks each corner `error`. The existing rule grades klt's `gain_margin_db` against GM ≥ 10 dB, so there is nothing to grade. A missing gain margin is not reported here as infinite or as a pass.

The seven controls all have one crossing and a finite gain margin:

- **Same loads at 10 mΩ**: 68.71, 62.84, 55.46, 48.70 and 42.31 dB. These differ from the five legs in ESR alone.
- **Same ESR either side of the band**: 73.71 dB at 0 mA and 56.79 dB at 50 mA.

All seven klt values equal the 2026-12-21 table. Read from the committed complex response with klt's own definition, the gain margin equals klt's to four decimals on every control. Read at the negative real axis it is within 0.19 dB. The 50 mA control's crossing is notch-like (an 80° phase step between adjacent samples); the two readings there are 56.79 and 56.90 dB.

## What the bench can provide for these legs

- **Phase margin and unity crossing.** klt returns both on every leg. Four of the five are below 45° on phase margin alone; 1 mA is above it. This record does not regrade them: the rows stay invalid as recorded.
- **Proof that the crossing is absent, not hidden.** The response status is `absent_in_range` on both sweeps. Two separate batch jobs measured each leg, and their samples on the shared grid are identical. At 1e12 Hz the loop gain is −28.71 dB at −62.1° and the phase is still falling at 33° per decade, which would reach the axis 3.6 decades further on. Gain above 10 MHz is a property of the linearised model, as the #360 record found, and is not interpreted.
- **How close the loop comes to −1.** The closest approach to the negative real axis and the smallest |1 + T| exist whether or not a crossing does.

| 500 mΩ load | Closest approach to the negative real axis | Smallest \|1 + T\| | Same at 10 mΩ, where klt GM exists |
|---|---|---:|---|
| 10 µA | 16.15° at 501 Hz, where \|T\| = −8.26 dB | 0.304 | 0.300 (GM 68.71 dB) |
| 30 µA | 17.45° at 541 Hz, −0.64 dB | 0.301 | 0.294 (GM 62.84 dB) |
| 100 µA | 21.53° at 681 Hz, +5.33 dB | 0.396 | 0.384 (GM 55.46 dB) |
| 300 µA | 29.87° at 926 Hz, +9.05 dB | 0.575 | 0.553 (GM 48.70 dB) |
| 1 mA | 46.18° at 1.47 kHz, +10.61 dB | 0.869 | 0.831 (GM 42.31 dB) |

A missing crossing is not a wide margin here. At 10 µA the loop sits within 20° of the negative real axis from 251 Hz to 1 kHz while |T| falls from +3.4 to −20.0 dB, and at 30 µA from 316 to 926 Hz while it falls from +8.4 to −9.7 dB. The 10 mΩ controls have 42–69 dB of gain margin and are slightly closer to −1 than the legs that have none.

The two families end the production sweep at the same point: −15.70 dB at about −6°, with the controls' unwrapped phase one full turn further at about −366°. At the frequency where each control crosses the axis (23–134 kHz), the matching 500 mΩ leg is at −36 to −78 dB and 91° to 122° from the axis. On this reading, the difference between a 42–69 dB gain margin and no gain margin is which side of the origin the response passes while |T| is below −36 dB. The reading is consistent with the tables; it was not tested separately.

**What the bench cannot provide** is a gain-margin number for these legs. Under the existing rule the five legs cannot be graded against GM ≥ 10 dB by any sweep range or extraction tried here or in #360.

## Decision needed

How is the ratified Stability row's GM ≥ 10 dB evidenced at a condition where the simulated loop gain has no −180° crossing? Today such a row is invalid, and `advance()` in `sim/bin/rcz-shelf-691.py` requires every baseline row to be valid, so the paired screen's typical stage cannot pass on its current grid for any candidate.

The options are listed for a reviewer. None is adopted or applied here.

1. **Keep a missing crossing invalid.** The reviewer then decides what the paired screen does with a grid point the baseline cannot be graded at. That is a gate decision in `advance()` or `grid()`, not a spec rule.
   - *Needs*: the five rows above. The same five were GM-unavailable in the 2026-12-21 screen, whose decks are byte-identical to this run's. The #704 comparison also reported five baseline 4.7 µF / 500 mΩ light-load legs as GM-unavailable.
2. **A decision record makes the GM clause not applicable where the crossing is absent, and PM alone grades the row.**
   - *Needs*: the response status on the production and extended sweeps, and the PM column. PM is below 45° on four of the five legs and above it at 1 mA.
3. **As option 2, with a companion bound in place of the scalar.** Three candidates were measured:
   - **Sector bound**: |T| below a set level wherever T is within a set angle of the negative real axis. This is the form the #360 record gave as an example. Inside 45° of the axis |T| reaches +21.2, +27.6, +29.7 and +25.7 dB at 10, 30, 100 and 300 µA. No sample at 1 mA lies within 45°. At 45° and 0 dB the two tests agree for the five subject legs, but they are different tests: the bound tests gain throughout a sector, PM ≥ 45° tests phase at crossover. The 500 mΩ, 300 µA leg has samples within 30° of the axis that are all above unity, yet its single unity crossing lies 33.87° from the axis.
   - **Smallest |1 + T|**: the table above. For scale, a loop exactly at GM = 10 dB has |1 + T| = 0.684 at that crossing and one exactly at PM = 45° has 0.765 at crossover. That is arithmetic, not a threshold proposed here.
   - **Phase-blind gain bound above crossover**: the largest |T| above 1 MHz is −9.68 to −9.74 dB at 27.1 MHz on all 17 responses, controls included, 173.2° from the negative real axis. It does not separate the legs, and it lies in the region #360 declined to interpret.
4. **Request klt's all-crossings metric (`gain_margin_min_db`) with a limit.** The klt contract (client 0.10.10.dev246) says a clean band with no crossing is then reported `value: null`, `status: "pass"`. That passes a row without a number, against this repository's standing convention, so it needs the same decision record. It was not run here.

A rule that accepts an absent crossing goes through a decision record under `spec/decision-records/`.

## Unchanged by this record

The Stability row in `spec/target-spec.md`, `PM_MIN`/`GM_MIN` in `sim/bin/_fleet_campaign.py`, the `advance()` gate and every existing record are untouched. The eight invalid rows of the [2026-12-21 screen](../20261221-150121-05f0458-rcz-shelf/README.md) and its REVISE disposition for #691 stand. `sim/tests/test_missing_crossing_1011.py` checks that the gate's own row reader still refuses each of the five legs.

## What was run

Eighteen `klt sim --backend batch` requests, one batch job each. No leg ran locally and no submission was refused.

- **Five subject legs**, each on the production sweep and on the extended sweep (10 jobs).
- **Seven controls** on the production sweep: 10 mΩ at the five loads, and 500 mΩ at 0 mA and 50 mA.
- **One companion operating point**: VOUT is 1.8023 V at 0 mA falling to 1.7988 V at 50 mA, inside the 1.62–1.98 V linearization window at all seven loads.

Each AC request is the paired screen's baseline deck with `options.complex_vectors` added. The fleet returns the complex `v(xldo.fb)` and `v(xldo.lg_den)` of the sweep as `complex_vectors.json`, which is committed for every leg. The 17 AC decks are byte-identical to the 2026-12-21 record's decks for the same legs (`campaign.json`, `decks`).

## Sweep limits, phase convention and crossing selection

- **Loop gain**: T = v(xldo.fb) / v(xldo.lg_den). The bench's probe makes v(lg_den) = v(vref) − v(fb) with a 1 V AC injection on VREF, so T = v(fb) / (1 − v(fb)).
- **Sweeps**: production `ac dec 30 1e-2 1e9` (331 points), the paired screen's own. Extended `ac dec 30 1e-2 1e12` (421 points), so a crossing past 1e9 Hz cannot hide.
- **Phase convention**: arg(T) in degrees, unwrapped to be continuous in frequency, first sample in (−180°, 180°]. PM is 180° plus the phase at the first falling 0 dB crossing.
- **Crossing selection**: the first crossing. klt's `gain_margin_db` is minus the dB magnitude at the first downward −180° crossing of the unwrapped phase. The response-level value is read where T crosses the negative real axis (Im T changes sign with Re T < 0), which covers every odd multiple of 180° and does not depend on the unwrap branch. Every control has exactly one crossing.
- **Status vocabulary**: the #360 extractor's (`finite`, `multiple_crossings`, `truncated_range`, `absent_in_range`, `starts_past_180`, `no_unity_crossing`), from [`crossing_extract.py`](../20261011-170000-3a48429-missing-crossing/crossing_extract.py), reused unedited. A gain-margin number appears only for `finite` and `multiple_crossings`.

## Provenance

- **DUT**: `edbfee8934b43b552706519f33630cc9885b84ce`. `git diff` against `05f0458`, the 2026-12-21 screen's DUT, is empty for `design/`, `sim/loop-gain/testbench`, `sim/loop-gain/experiment.json`, `sim/pdk.json` and `sim/xschemrc`. The driver and report were untracked files at submission; `campaign.json` records the driver's sha256 per invocation and the tree hash of each DUT path.
- **Toolchain**: client `klt 0.10.10.dev246+gee6e74a21e78`, runner `klt 0.10.0`, compatibility `match`, required request features `transfer` and `complex_vectors` both supported. ngspice 47 on the fleet. Worker PDK stamp `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`, the `sim/pdk.json` pin.
- **Campaign**: `batch-runner-submit` profile to aws-batch-fleet us-east-1 Spot (`m6i`/`m7i`/`c6i`/`c7i.4xlarge`, `c7i.8xlarge`, image profile `sim`). The campaign started at 2026-12-21T17:23:40Z and finished at 17:39:09Z. Capacity wait requested 1800 s in each request, waited 0 s on every job. Runner exit 0 on 8 jobs and 4 (corner error: the GM-unavailable legs) on 10.
- **Order**: one control leg went first as a canary (`klt-sim-4944f9908940`), then the other 17 requests. No separate smoke preflight was run.
- **Job IDs**: every leg's job is in `tables.md`, and in `batch-receipt.json`, `klt.stderr` and `environment.remote.job_id` under its `responses/` directory. The operating point is `klt-sim-ec17fce00dab`.
- **Local computation**: one `klt netlist` of the testbench, and the report. No local ngspice.

No klt gap was found: `options.complex_vectors` returned the complex response as data through the batch backend. The `.raw` files that came back beside the sidecars are git-ignored and not part of this record.

## Files, reproduction and tests

- `crossing_campaign.py`: the driver. It refuses a capacity wait below 600 s, never resubmits a leg that has a response directory, and refuses to run once the record is committed.
- `crossing_report.py`: recomputes `results.json` and `tables.md` from `campaign.json` and `responses/`. Pure Python.
- `requests/`, `responses/`: every submitted request and deck, and every returned report, receipt, corner deck, engine log and complex response.

To recompute the tables, replay on a scratch copy from the repository root. The report refuses to write into the committed record.

```sh
record=sim/loop-gain/diagnostics/20261221-172245-edbfee8-gm-no-crossing
tmp="$(mktemp -d)"
cp -r "$record/." "$tmp/"
python3 -I "$record/crossing_report.py" "$tmp"
diff "$tmp/tables.md" "$record/tables.md" && diff "$tmp/results.json" "$record/results.json"
```

`sim/tests/test_missing_crossing_1011.py` needs no simulator. It covers the sidecar parser, the classification and the outcome rule on synthetic loop gains, replays this record and requires byte-identical output.

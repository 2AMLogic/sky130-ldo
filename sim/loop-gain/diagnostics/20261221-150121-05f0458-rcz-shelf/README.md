# Frequency-dependent R_CZ screen for issue #691

**REVISE the candidate.** The batch fleet measured both designs at tt / 27 °C and 3.30 V. The shelf meets PM ≥ 45° and GM ≥ 10 dB at 15 of its 39 valid points and fails 24 on phase margin; the baseline passes 18 of its 37 valid points. Eight rows at 4.7 µF / 500 mΩ (5 baseline, 3 shelf) are invalid because the loop phase never crosses −180° and no gain margin exists to read. The candidate does not close the 10–300 µA band or hold 45° at either capacitor, so the ss/ff stage, Iq and the load steps were not run. [Point-by-point tables](tables.md) · [Machine verdict](verdict.json) · [Earlier refused attempt](../20261120-223530-542c11e-rcz-shelf/README.md)

## Candidate and rationale

The shelf candidate replaces the production 52 µm R_CZ with two series 0.42 µm wide xhigh_po sections: 26 µm, then 806 µm shunted by 18 pF. At low frequency the sections sum to the 832 µm length that repaired zero and light load in the [#370 screen](../20261105-125812-89a1200-adaptive-rcz/README.md); above the nominal 1.9 kHz bypass pole the impedance falls toward a 26 µm residual. The hypothesis was that the 4.7 µF loop, crossing unity at a lower frequency, would keep more of that resistance in the 10–300 µA band while the faster 0.33 µF loop would see less, including at 50 mA. Both decks were rebuilt from the same pinned schematic in this run; no earlier measurement is compared against a different DUT.

## Measured at tt / 27 °C / 3.30 V

All 84 AC requests and both operating-point requests returned from the fleet.

- **Companion operating point**: both designs regulate at every one of the 7 loads, VOUT 1.8023 V at 0 mA falling to 1.7988 V at 50 mA, inside the 1.62–1.98 V linearization window.
- **Baseline**: 37 of 42 points valid, 19 of them failing. Worst PM 17.03° at 4.7 µF / 0 Ω / 30 µA; worst GM 17.25 dB at 0.33 µF / 0 Ω / 50 mA.
- **Shelf**: 39 of 42 points valid, 24 of them failing. Worst PM 21.29° at 4.7 µF / 0 Ω / 1 mA; worst GM 20.42 dB at 0.33 µF / 0 Ω / 50 mA.

Phase margins below are at 0 Ω ESR; the 10 mΩ column agrees within 0.5° in PM and 1.1 dB in GM at every load.

| Change | Conditions (C_OUT / load) | Baseline PM | Shelf PM |
|---|---|---|---:|
| Repaired | 0.33 µF / 0 mA | 18.96° | 59.98° |
| Pass preserved | 4.7 µF / 0 mA | 51.38° | 58.68° |
| Repaired | 4.7 µF / 10 µA and 30 µA | 17.66°, 17.03° | 60.47°, 56.21° |
| Repaired | 0.33 µF / 50 mA (the shortfall this screen also targeted) | 41.31° | 68.39° |
| Still failing | 0.33 µF / 10 µA and 30 µA | 26.07°, 39.48° | 34.10°, 24.67° |
| Still failing | 4.7 µF / 100 µA and 300 µA | 21.98°, 32.54° | 39.51°, 27.35° |
| Broken | 0.33 µF / 100 µA, 300 µA and 1 mA | 61.87°, 81.11°, 83.81° | 21.31°, 24.23°, 33.75° |
| Broken | 4.7 µF / 1 mA and 50 mA | 51.17°, 84.09° | 21.29°, 31.10° |

Zero load is repaired at 0.33 µF, where the baseline fails at all three ESR values and the shelf passes, and the 0.33 µF / 50 mA shortfall is closed, which is the direction the hypothesis predicted. Zero load at 4.7 µF is not a repair: the baseline already passes there at all three ESR values (51.38° / 72.41 dB at 0 Ω) and the shelf keeps the pass (58.68° / 60.43 dB). The cost is the whole 100 µA–1 mA band at 0.33 µF and 1 mA upward at 4.7 µF, where the baseline was comfortable. The unity crossing moved up by 1.3–2.5× across 10–300 µA at both capacitors (4.35 → 9.66 kHz at 0.33 µF / 100 µA; 3.11 → 7.39 kHz at 4.7 µF / 1 mA). It did not move at 0.33 µF / 1 mA (29.3 → 29.2 kHz) and barely moved at 4.7 µF / 50 mA (23.2 → 25.0 kHz), yet PM fell there from 84° to 34° and from 84° to 31°. Those two pairs show the change is not only a smaller effective resistance: the bypass network's own pole-zero pair reshapes the phase wherever the loop crosses inside its transition. This reading of the mechanism is consistent with the tables but was not measured separately.

Gain margin is not limiting: every valid shelf point has GM ≥ 20.4 dB.

## Invalid points

Eight rows at 4.7 µF / 500 mΩ are invalid: baseline at 10, 30, 100, 300 µA and 1 mA, shelf at 300 µA, 1 mA and 50 mA. At each, klt reports `[transfer_metric_unavailable] measurement 'gm': gain_margin_db is unavailable (no_downward_phase_crossing)` as an error diagnostic and marks the corner error. PM is readable at all eight (baseline 17.47°–53.63°, shelf 27.50°–50.45°). In the kept `transfer_0.raw` sweeps (not committed; the repo ignores `*.raw`) the loop phase bottoms out between −163.9° and −132.4° at these points without reaching −180°, so there is no crossing to read a gain margin from. Under this screen's rule a missing GM is invalid evidence, not a pass, so these rows stop the typical stage whatever the shelf does elsewhere. That is the standing convention for this loop: DR-013 and the [#704 comparison](../issue-704/README.md) report the same `no_downward_phase_crossing` outcome on the 4.7 µF / 500 mΩ light-load legs as unavailable, never as a pass. Two of the shelf's three (300 µA and 1 mA) also fail PM; its 50 mA point would pass on PM alone.

## NOT run

- The 56 ss/ff points per design (−40 / 125 °C at 10 mΩ) require 42 passing shelf tt points with valid matched baseline data. The shelf failed 24 valid points, 3 of its points were invalid and 5 baseline points were invalid.
- Paired Iq at 0 and 50 mA over tt/ss/ff × −40/27/125 °C, and the rising and falling 1 ↔ 50 mA load steps for both capacitors, require both AC stages to clear.
- Current-limit interaction and switch-state measurements do not apply: the passive network has no control state and adds no load to `CL_SNS`.

## Provenance

- **DUT**: `05f045819c7834650d89ff04c2995509a04b009e`, which is `f1bcb7dc` plus this screen's grading fix under `sim/bin/` and `sim/tests/`. The driver verified no diff under `design/`, `sim/loop-gain/testbench`, `sim/pdk.json` and `sim/xschemrc`, so the schematic is the one at `f1bcb7dc`: R_CZ at W = 0.42 µm, L = 52 µm, with the #467 bias revision and the regenerative comparator. All 43 baseline decks carry that exact line and all 43 shelf decks carry the 26 µm / 806 µm / 18 pF network; every deck contains `XM_RCC1` and `XM_RCC2`.
- **Toolchain**: client `klt 0.10.10.dev224+g6ef075de1b30`, runner `klt 0.10.0`, compatibility `match`; ngspice 47 on the fleet; open_pdks `f6eeac7d`, the `sim/pdk.json` pin.
- **Preflight**: ACCEPTED, job `klt-sim-b55b293a69c0`, state `done`. [Probe output](preflight/probe.txt) · [Smoke request](preflight/batch-preflight-pn7eezx4/klt-requests/q1-tt_27c_1.80v.json) · [Batch output](preflight/batch-preflight-pn7eezx4/klt-out/q1-tt_27c_1.80v/klt.stderr)
- **Campaign**: 86 requests (84 AC, 2 operating point), one batch job each, through the `batch-runner-submit` profile to aws-batch-fleet us-east-1 Spot (`c6i`/`c7i`/`m6i`/`m7i.4xlarge`, image profile `sim`). First submitted 2026-12-21T15:02:17Z, last collected 15:49:37Z. Capacity wait requested 10800 s, waited 0 s on every job. Runner exit 0 on 78 jobs and 4 (corner error: the eight GM-unavailable points) on 8. Each directory under `responses/` names its job in `batch-receipt.json`, in `klt.stderr` and in `environment.remote.job_id` of `klt.stdout`; the first and last are `klt-sim-b097db12b8e1` and `klt-sim-80499619cb27`.

## Grading in this run

Before the campaign, the companion operating-point check was brought onto the same corner-validity test as the AC rows (`corner_reason` in `sim/bin/rcz-shelf-691.py`): an errored operating-point corner or an error-severity diagnostic now blocks advancement even when VOUT is in window, and `test_bias_window_gates_every_ac_row_before_advance` covers both cases. Every operating-point corner in this record passed, so the change altered no row here. The report's next action now leads with the shelf's valid failures and names the invalid companions second. It claims a zero-load repair only at points where the baseline measurably fails and the shelf measurably passes, and names those points.

## Next action

Move the bypass transition or change the residual resistance to address the limiting conditions above, retaining the zero-load repair measured at 0.33 µF (0 Ω, 10 mΩ and 500 mΩ). The 4.7 µF zero-load points pass on both designs; that is a pass to keep, not a repair. Before the next screen, resolve the missing or invalid paired measurements: the 4.7 µF / 500 mΩ points have no gain margin to read because the loop phase never reaches −180°, and how such a loop establishes the ratified GM ≥ 10 dB row is a loop-gain bench question (#554), not a network change.

## Reproduction

From the repository root, set `record` to this directory and regenerate its tables with `python3 -I sim/bin/rcz-shelf-691-report.py "$record"`. To collect a fresh screen on an enrolled batch worker, set `record` to a new diagnostics directory and run the following commands. The driver runs the smoke preflight and writes the fresh baseline before the candidate at each AC stage. The report reads only that directory's responses.

```sh
python3 sim/bin/rcz-shelf-691.py --outdir "$record"
python3 -I sim/bin/rcz-shelf-691-report.py "$record"
```

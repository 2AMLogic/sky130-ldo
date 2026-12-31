# Issue #1069: Startup / soft-start refresh on the schematic of record

Follows [the Stability and Load transient refresh](issue-1069-loop-gain-load-transient-refresh.md).

Record `20261231-033720-abf339a4` supersedes `20261117-221657-efb6bd6b`. It runs
all 540 cold enables (45 corners x 12 legs) on `design/ldo_3v3in_1v8out.sch`
with open_pdks `f6eeac7d`, ngspice 47 and xschem 3.4.7, through the committed
`corner-run.py --backend batch --batch-concurrency 8 --batch-launch-attaches 2`
(36 requests, all delivered). Bounds and grading rules are unchanged. All 36
December requests carry an executed-worker PDK stamp of `f6eeac7d`.

**The November worker's PDK revision is unknown.** The prior record names
open_pdks `c6d73a35`, but that is the repository pin and the submitter's PDK
(`provenance.pdk.version`), not a stamp from the worker that ran ngspice. The
record has no executed-worker stamp, and `klt sim --job-status` no longer finds
the two November jobs tried (`klt-sim-9d8e6e02bf48`, `klt-sim-ebcb4c7376b2`).
The changes below therefore include the schematic change, and whether any of
them also includes a PDK change is not established by the records.

The [PR #1091 review](https://github.com/2AMLogic/sky130-ldo/pull/1091#issuecomment-8247380655)
reports replaying six matching conditions from each campaign on one PDK
(`f6eeac7d`) and reproducing all 12 published trace hashes, including the
drawdown at `ss_-40c_2.97v` / `c330n_0ma_esr500m`. The differences at those
conditions therefore do not need a PDK difference to explain them. The other
conditions were not replayed.

## Verdict: FAIL, 0/45 corners PASS

- All 540 legs have a value for every metric. No trace is missing or unusable.
- **Ramp drawdown fails on all 540 legs** (tolerance 0 V): 0.016 to 75.2 uV over
  the sampled trace. The prior record also failed on all 540.
- Peak is inside 1.836 V and the settled floor inside 1.764 V on every leg
  (peak 1.79834 to 1.82484 V, lowest floor 1.79834 V).
- **Solver diagnostics** make 78 legs at 10 corners non-passing for every metric
  (peak, floor, drawdown and ramp times). The prior record had 72 such legs at
  10 corners; 30 legs carry one in both records. They are listed below.

## Metrics

"Worst valid" excludes legs with a solver diagnostic. "Old, same" is the prior
value at the new worst corner and leg; 420 of the 540 legs are free of
diagnostics in both records. Where several legs tie, the first is named.

| Metric | Bound | Worst valid | Corner / leg | Legs tied | Old, same | Change |
| --- | --- | --- | --- | --- | --- | --- |
| Peak `vpk_v` (V) | <= 1.836 | 1.82484 | `ss_125c_2.97v` / `c4u7_0ma_esr0` | 3 | 1.82460 | +0.00024 |
| Settled floor `vfloor_v` (V) | >= 1.764 | 1.79834 | `ss_125c_2.97v` / `c330n_50ma_esr0` | 6 | 1.79836 | -0.00002 |
| Ramp drawdown (uV) | 0 (strict) | 75.2 | `ss_-40c_2.97v` / `c330n_0ma_esr500m` | 1 | 46.6 | 28.6 |
| Largest sample gap in ramp window (us) | reported | 10.00 | `tt_-40c_2.97v` / `c330n_0ma_esr0` | 462 | 10.00 | 0.00 |
| Time to 1.764 V `tramp_ms`, slowest (ms) | reported | 0.6161 | `fs_125c_2.97v` / `c330n_50ma_esr0` | 2 | 0.6047 | 0.0114 |
| Time to 1.764 V, fastest (ms) | reported | 0.2197 | `sf_-40c_3.63v` / `c4u7_0ma_esr0` | 1 | 0.2051 | 0.0146 |
| 10-90 % ramp time, slowest (ms) | reported | 0.4252 | `fs_125c_2.97v` / `c330n_50ma_esr0` | 1 | 0.4170 | 0.0082 |
| 10-90 % ramp time, fastest (ms) | reported | 0.1424 | `sf_-40c_3.63v` / `c4u7_0ma_esr0` | 1 | 0.1338 | 0.0086 |
| VOUT at enable, disabled (V) | none | 0.3585 | `fs_125c_3.63v` / `c330n_0ma_esr10m` | 1 | 0.3585 | -0.0000 |

- The sample gap is the largest interval between samples in the graded ramp
  window. It is also the largest over the whole run (10.00 us). Dips shorter than
  this are not resolved.
- `10-90 %` is not a harness measurement. It is computed from the retained traces
  as the time between the first rising crossings of 10 % and 90 % of the swing
  from VOUT at enable (100 us) to VOUT at 4 ms, linearly interpolated. A fixed
  0.18 V / 1.62 V definition is undefined on some legs: at 125 degC the disabled,
  unloaded output already sits above 0.18 V (30 legs, same count in the prior
  record). "VOUT at enable" records that level; the row sets no bound on it.

## Non-converged legs

Each leg listed is non-passing for peak, floor, drawdown and ramp time. Every
other corner has no solver diagnostic.


| Corner | Legs | Solver diagnostic |
| --- | --- | --- |
| `tt_27c_2.97v` | all 12 | `Warning: Dynamic gmin stepping failed` |
| `ss_27c_3.30v` | all 6 50ma legs | `Error: -6.59592e+158, 2 out of range for ^` |
| `ff_-40c_2.97v` | all 12 | `Warning: singular matrix: check node m.xldo.xm_rcn1.msky130_fd_pr__nfet_g5v0d10v5#drain`; `Warning: singular matrix: check node xldo.n_fbb` |
| `ff_-40c_3.30v` | all 6 50ma legs | `Warning: singular matrix: check node m.xldo.xm_rcn1.msky130_fd_pr__nfet_g5v0d10v5#drain` |
| `ff_-40c_3.63v` | all 12 | `Error: 1.41007e+158, 2 out of range for ^`; `Warning: singular matrix: check node m.xldo.xm_rcn1.msky130_fd_pr__nfet_g5v0d10v5#drain` |
| `ff_27c_3.63v` | all 6 50ma legs | `Warning: singular matrix: check node xldo.ea_cz` |
| `sf_-40c_3.30v` | all 6 0ma legs | `Error: 6.30861e+210, 2 out of range for ^` |
| `sf_27c_2.97v` | all 6 0ma legs | `Warning: Dynamic gmin stepping failed` |
| `fs_-40c_2.97v` | all 6 0ma legs | `Warning: singular matrix: check node xldo.n_fbb` |
| `fs_-40c_3.30v` | all 6 0ma legs | `Warning: singular matrix: check node m.xldo.xm_rcn1.msky130_fd_pr__nfet_g5v0d10v5#drain` |

# Issue #1069: PSRR and current-limit refresh on the schematic of record

Partial refresh: two of the five benches. Both new records run the full
45-corner matrix on `design/ldo_3v3in_1v8out.sch` at `eb246de5`.

Comparison limit: both prior records used open_pdks `c6d73a35`; the new ones
use the `sim/pdk.json` pin `f6eeac7d`. Every delta below mixes the schematic
change (DR-013 bias adoption) with the PDK change. The corner grid and bounds
are the same.

"Worst valid" excludes corners with a solver diagnostic. "Old, same corner" is
the prior record at the new worst corner.

## PSRR: `20261125-113226-f6089144` -> `20261229-164230-eb246de5`

0/45 PASS before and after. Non-passing on solver diagnostics
(`Dynamic gmin stepping failed`), besides their bound failures:
`sf_-40c_3.30v`, `fs_-40c_3.30v`, `fs_125c_3.63v`. No missing values.

| Metric (min bound) | Worst valid (dB) | Corner | Old, same corner | Change | Old worst, corner |
| --- | --- | --- | --- | --- | --- |
| 1 kHz, 1 mA (> 50) | 20.15 | `fs_125c_2.97v` | 20.30 | -0.14 | 20.30, same |
| 100 kHz, 1 mA (> 20) | 31.84 | `fs_-40c_3.63v` | 31.91 | -0.07 | 31.89, `ss_-40c_3.63v` |
| 1 kHz, 50 mA (> 50) | 20.32 | `fs_125c_2.97v` | 20.46 | -0.14 | 20.46, same |
| 100 kHz, 50 mA (> 20) | 10.23 | `fs_-40c_2.97v` | 10.49 (diagnostic) | -0.26 (diagnostic) | 10.52, `ff_-40c_2.97v` |

"(diagnostic)": the November reading at `fs_-40c_2.97v` carries a failed gmin
stepping diagnostic, so it and the delta from it are not valid comparisons.
Worst valid to worst valid is 10.52 -> 10.23 dB (-0.29 dB), at different corners.

## Current limit: `20261122-220637-f1d875fa` -> `20261229-164230-eb246de5`

45/45 -> 39/45 PASS, so the electrical clamp and the row now FAIL. No bounded
value is outside its limit; all six failures are solver diagnostics:

- `Dynamic gmin stepping failed`: `ff_-40c_3.30v`, `ff_-40c_3.63v`,
  `fs_-40c_2.97v`, `fs_-40c_3.30v`, `fs_-40c_3.63v`
- `5.20163e+208, 2 out of range for ^`: `sf_-40c_3.63v`

No missing values. Continuous-short survival stays unqualified: the bench holds
a 2 ms short at imposed temperature.

| Metric (bound) | Worst valid | Corner | Old, same corner | Old worst, corner |
| --- | --- | --- | --- | --- |
| Vout at 50 mA, low (>= 1.764 V) | 1.79767 V | `fs_125c_2.97v` | 1.79780 V | 1.79780 V, same |
| Vout at 50 mA, high (<= 1.836 V) | 1.79904 V | `tt_-40c_3.63v` | 1.79906 V | 1.79913 V, `ff_-40c_3.63v` |
| `ilim_short_ma` (> 50) | 94.37 mA | `ff_-40c_2.97v` | 105.32 mA | 97.71 mA, `ff_125c_2.97v` |
| `ilim_knee_ma` (> 50) | 69.97 mA | `ff_-40c_2.97v` | 79.00 mA | 74.66 mA, `ff_125c_2.97v` |
| `ishort_ripple_pct` (< 100) | 0.1233 % | `ff_125c_2.97v` | 0.1234 % | 0.1234 %, same |

## Not refreshed

No record exists yet for Stability (`loop-gain`), Startup or Load transient.
Their batch launches hit klt's 900 s launch timeout under fleet vCPU
congestion. The report still cites their November records, marked `STALE`.

## How the two records were produced

- The five campaigns were launched with a scratch driver that was never
  committed. The only account of it is PR #1079's description: it "submits a
  bench's requests concurrently, resubmits failed launches, then hands the
  responses to the unchanged `corner-run.py`".
- `corner-run.py` at `eb246de5` has no input for a previously obtained
  response; it builds and runs `klt sim` itself. **How the driver interposed
  is not recorded**, and it was not available when this note was written.
- So the records' "Execution backend" lines do not show who issued the
  `klt sim` commands, or how many launches of each request were made. The
  pairing audit below does not depend on either.

## Request-to-response pairing audit (2026-12-29)

`issue-1069-pairing-audit.py` checks the six responses behind the two records
against what the fleet itself holds for each job
(`s3://<batch job bucket>/jobs/<job_id>/`) and against the stored evidence
(`klt artifact get` of the two manifests).

| Bench | `vsup` 2.97 V | 3.30 V | 3.63 V |
| --- | --- | --- | --- |
| `psrr-dc` | `klt-sim-4ac47ca7ec87` | `klt-sim-6f25f9b22b70` | `klt-sim-13cd997b6159` |
| `current-limit` | `klt-sim-3a5f9b36e381` | `klt-sim-c8309d6b196d` | `klt-sim-45f1ff875d69` |

For each job: the netlist the fleet received is byte-identical (sha256) to the
committed manifest's netlist for that supply; the request's analyses,
measurements and corners match the stored request; and each of the 15 corner
decks includes that netlist at the stated process and temperature. For all 90
corners: response values equal the worker's `report.json`; the stored log holds
the worker's `ngspice.log`; each bounded value and verdict in the signoff
envelope is that worker's reading; and every non-passing corner has an
out-of-limit value or a solver diagnostic in the worker log.

Result: **6 jobs, 0 failures**. As a negative control, exchanging the 2.97 V
and 3.63 V PSRR responses in a copy made the audit fail.

The fleet bucket expires job objects (30 days at the time of writing), so the
netlist and deck checks can be repeated only until then.

No campaign has been run through the committed launch path. A `--no-write`
re-run at `7575d589` got no response before it was stopped.

## Launch options added for later campaigns

Both are off by default, were written after these records, are **not** the code
that produced them, and have not been run against the fleet.

- `--batch-concurrency N` (N >= 1): at most N requests in flight. The first
  failure stops further launches. Above 1, capacity waiting is done by the
  runner rather than inside `klt` (`capacity_wait_s` 0 in the request, same
  3 h budget) so that a failure can end it.
- `--batch-launch-attaches N`: when klt reports `batch_launch_unknown`, try up
  to N `klt sim --attach <original job id>` calls. Nothing is ever relaunched.
  A poll-timeout response does not count as collected.

The `IC_SEED` `.nodeset` narrative carried in the current-limit record
(issue #647, "solve with zero diagnostics") was measured before the DR-013 bias
adoption and the PDK move. It does not hold at the -40 degC failures above;
re-measuring the seed on the current schematic is open follow-up work.

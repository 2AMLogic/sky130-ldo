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
| 100 kHz, 50 mA (> 20) | 10.23 | `fs_-40c_2.97v` | 10.49 | -0.26 | 10.49, same |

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

## How the two records were produced, and what the repo cannot show

The records' "Execution backend" lines must be read with this caveat.

- The five campaigns were launched with a scratch driver that was never
  committed. The only account of it is PR #1079's description: it "submits a
  bench's requests concurrently, resubmits failed launches, then hands the
  responses to the unchanged `corner-run.py`".
- `corner-run.py` at `eb246de5` has no input for a previously obtained
  response; it builds and runs `klt sim` itself
  (`sim/bin/_klt_sim.py`). So the driver must have interposed somewhere on
  that path. **How it did so is not recorded, and the driver was not available
  when this note was written.**
- The "Execution backend" line is `corner-run.py`'s standard rendering of the
  response metadata (job ids, backend, PDK stamps). Nothing in the repo shows
  that `corner-run.py` itself issued those `klt sim` commands, or how many
  launches of each request were made.
- The records' "clean working tree" line means the driver was not inside the
  tree as a tracked or untracked file.

A `--no-write` re-run of both benches with the unmodified harness (`7575d589`,
2026-12-29, about 19:28 to 19:47 UTC) was attempted as an independent check of
the values. Neither got a response to its first request before it was stopped,
so **the recorded values have not been reproduced through the committed
launch path**.

For later campaigns the two things the driver did are options of the committed
harness, both off by default: `--batch-concurrency N` and
`--batch-launch-retries N`. They were written after these records and are
**not** the code that produced them. A record names each request that was
resubmitted.

The `IC_SEED` `.nodeset` narrative carried in the current-limit record
(issue #647, "solve with zero diagnostics") was measured before the DR-013 bias
adoption and the PDK move. It does not hold at the -40 degC failures above;
re-measuring the seed on the current schematic is open follow-up work.

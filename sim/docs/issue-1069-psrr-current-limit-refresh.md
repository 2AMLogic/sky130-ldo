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

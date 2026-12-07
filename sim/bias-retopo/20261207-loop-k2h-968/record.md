# Loop-gain stability PVT grid, `sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch`: 20261207-loop-k2h-968

Executed through `klt sim --backend batch` (no local fallback); translation per the `sim/bin/bias-retopo-pvt.py` docstring. Bounds are the unchanged ratified spec rows. Graded locally from raw responses.
Design: `sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch` (candidate patch applied to the schematic for netlisting only, then reverted).
Points requested: 45; rows returned: 810; failed submits: 0.

## Worst case per leg (min over the PVT points returned)

| C_out | ESR | load | worst PM (deg) | at | PM<45 pts | worst GM (dB) | at | GM<10 pts | pts |
|---|---|---|---|---|---|---|---|---|---|
| c033 | esr0 | 0ma | 14.79 | ss/-40C/2.97V | 34 | 66.90 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr0 | 1ma | 75.80 | sf/-40C/3.63V | 0 | 26.20 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr0 | 50ma | 32.35 | ff/-40C/3.63V | 30 | 15.14 | ff/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr10m | 0ma | 14.79 | ss/-40C/2.97V | 34 | 66.91 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr10m | 1ma | 75.86 | sf/-40C/3.63V | 0 | 26.30 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr10m | 50ma | 32.66 | ff/-40C/3.63V | 30 | 15.39 | ff/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr500m | 0ma | 14.80 | ss/-40C/2.97V | 34 | 67.47 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr500m | 1ma | 78.61 | sf/-40C/3.63V | 0 | 31.09 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c033 | esr500m | 50ma | 46.83 | sf/-40C/3.63V | 0 | 26.68 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr0 | 0ma | 36.00 | ss/-40C/2.97V | 15 | 71.62 | sf/125C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr0 | 1ma | 44.76 | fs/125C/2.97V | 3 | 39.57 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr0 | 50ma | 75.23 | ff/-40C/3.63V | 0 | 27.15 | ff/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr10m | 0ma | 36.00 | ss/-40C/2.97V | 15 | 71.64 | sf/125C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr10m | 1ma | 44.79 | fs/125C/2.97V | 3 | 40.04 | sf/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr10m | 50ma | 75.89 | ff/-40C/3.63V | 0 | 28.40 | ff/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr500m | 0ma | 36.06 | ss/-40C/2.97V | 15 | 72.63 | sf/125C/3.63V | 0 | 45 PM / 45 GM of 45 |
| c47 | esr500m | 1ma | 46.56 | fs/125C/2.97V | 0 | n/a |  | 0 | 45 PM / 0 GM of 45 |
| c47 | esr500m | 50ma | 101.21 | sf/125C/3.63V | 0 | 48.00 | ff/-40C/3.63V | 0 | 45 PM / 45 GM of 45 |

Total PM<45 deg points: 213; GM<10 dB points: 0. Unavailable (reported, not inferred, never counted as pass): PM at 0 points, GM at 45 points (klt `transfer_metric_unavailable`, typically `no_downward_phase_crossing`: the loop phase never reaches -180 deg in the band).
Every per-point value is in `summary.json`.

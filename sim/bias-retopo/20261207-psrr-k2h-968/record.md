# PSRR PVT grid, `sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch`: 20261207-psrr-k2h-968

Executed through `klt sim --backend batch` (no local fallback); translation per the `sim/bin/bias-retopo-pvt.py` docstring. Bounds are the unchanged ratified spec rows. Graded locally from raw responses.
Design: `sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch` (candidate patch applied to the schematic for netlisting only, then reverted).
Points requested: 45; rows returned: 90; failed submits: 0.

## Worst case per metric

| load | freq | worst PSRR (dB) | at |
|---|---|---|---|
| 1ma | 100k | 31.84 | fs/-40C/3.63V |
| 1ma | 1k | 20.15 | fs/125C/2.97V |
| 50ma | 100k | 10.20 | fs/-40C/2.97V |
| 50ma | 1k | 20.32 | fs/125C/2.97V |

## All points

| load | VIN | process | T(C) | PSRR 1k (dB) | >50 | PSRR 100k (dB) | >20 |
|---|---|---|---|---|---|---|---|
| 1ma | 2.97 | tt | -40 | 22.51 | FAIL | 32.07 | PASS |
| 1ma | 2.97 | tt | 27 | 21.69 | FAIL | 33.57 | PASS |
| 1ma | 2.97 | tt | 125 | 20.56 | FAIL | 35.54 | PASS |
| 1ma | 2.97 | ss | -40 | 22.58 | FAIL | 32.03 | PASS |
| 1ma | 2.97 | ss | 27 | 21.72 | FAIL | 33.57 | PASS |
| 1ma | 2.97 | ss | 125 | 20.57 | FAIL | 35.57 | PASS |
| 1ma | 2.97 | ff | -40 | 22.65 | FAIL | 32.09 | PASS |
| 1ma | 2.97 | ff | 27 | 21.83 | FAIL | 33.52 | PASS |
| 1ma | 2.97 | ff | 125 | 20.70 | FAIL | 35.52 | PASS |
| 1ma | 2.97 | sf | -40 | 23.00 | FAIL | 32.09 | PASS |
| 1ma | 2.97 | sf | 27 | 22.12 | FAIL | 33.57 | PASS |
| 1ma | 2.97 | sf | 125 | 20.95 | FAIL | 35.56 | PASS |
| 1ma | 2.97 | fs | -40 | 21.99 | FAIL | 32.01 | PASS |
| 1ma | 2.97 | fs | 27 | 21.23 | FAIL | 33.55 | PASS |
| 1ma | 2.97 | fs | 125 | 20.15 | FAIL | 35.49 | PASS |
| 1ma | 3.30 | tt | -40 | 23.67 | FAIL | 32.01 | PASS |
| 1ma | 3.30 | tt | 27 | 22.74 | FAIL | 33.54 | PASS |
| 1ma | 3.30 | tt | 125 | 21.57 | FAIL | 35.53 | PASS |
| 1ma | 3.30 | ss | -40 | 23.74 | FAIL | 31.98 | PASS |
| 1ma | 3.30 | ss | 27 | 22.78 | FAIL | 33.54 | PASS |
| 1ma | 3.30 | ss | 125 | 21.57 | FAIL | 35.57 | PASS |
| 1ma | 3.30 | ff | -40 | 23.84 | FAIL | 32.03 | PASS |
| 1ma | 3.30 | ff | 27 | 22.92 | FAIL | 33.52 | PASS |
| 1ma | 3.30 | ff | 125 | 21.74 | FAIL | 35.50 | PASS |
| 1ma | 3.30 | sf | -40 | 24.11 | FAIL | 32.03 | PASS |
| 1ma | 3.30 | sf | 27 | 23.13 | FAIL | 33.56 | PASS |
| 1ma | 3.30 | sf | 125 | 21.92 | FAIL | 35.55 | PASS |
| 1ma | 3.30 | fs | -40 | 23.21 | FAIL | 31.99 | PASS |
| 1ma | 3.30 | fs | 27 | 22.34 | FAIL | 33.52 | PASS |
| 1ma | 3.30 | fs | 125 | 21.21 | FAIL | 35.52 | PASS |
| 1ma | 3.63 | tt | -40 | 24.64 | FAIL | 31.96 | PASS |
| 1ma | 3.63 | tt | 27 | 23.63 | FAIL | 33.51 | PASS |
| 1ma | 3.63 | tt | 125 | 22.41 | FAIL | 35.53 | PASS |
| 1ma | 3.63 | ss | -40 | 24.70 | FAIL | 31.94 | PASS |
| 1ma | 3.63 | ss | 27 | 23.66 | FAIL | 33.52 | PASS |
| 1ma | 3.63 | ss | 125 | 22.42 | FAIL | 35.57 | PASS |
| 1ma | 3.63 | ff | -40 | 24.87 | FAIL | 31.97 | PASS |
| 1ma | 3.63 | ff | 27 | 23.86 | FAIL | 33.49 | PASS |
| 1ma | 3.63 | ff | 125 | 22.65 | FAIL | 35.49 | PASS |
| 1ma | 3.63 | sf | -40 | 25.03 | FAIL | 31.98 | PASS |
| 1ma | 3.63 | sf | 27 | 23.97 | FAIL | 33.53 | PASS |
| 1ma | 3.63 | sf | 125 | 22.73 | FAIL | 35.54 | PASS |
| 1ma | 3.63 | fs | -40 | 24.23 | FAIL | 31.84 | PASS |
| 1ma | 3.63 | fs | 27 | 23.27 | FAIL | 33.49 | PASS |
| 1ma | 3.63 | fs | 125 | 22.09 | FAIL | 35.52 | PASS |
| 50ma | 2.97 | tt | -40 | 22.56 | FAIL | 10.43 | FAIL |
| 50ma | 2.97 | tt | 27 | 21.76 | FAIL | 11.06 | FAIL |
| 50ma | 2.97 | tt | 125 | 20.70 | FAIL | 12.26 | FAIL |
| 50ma | 2.97 | ss | -40 | 22.62 | FAIL | 10.62 | FAIL |
| 50ma | 2.97 | ss | 27 | 21.79 | FAIL | 11.31 | FAIL |
| 50ma | 2.97 | ss | 125 | 20.70 | FAIL | 12.58 | FAIL |
| 50ma | 2.97 | ff | -40 | 22.70 | FAIL | 10.33 | FAIL |
| 50ma | 2.97 | ff | 27 | 21.90 | FAIL | 10.83 | FAIL |
| 50ma | 2.97 | ff | 125 | 20.84 | FAIL | 11.93 | FAIL |
| 50ma | 2.97 | sf | -40 | 23.03 | FAIL | 10.67 | FAIL |
| 50ma | 2.97 | sf | 27 | 22.17 | FAIL | 11.20 | FAIL |
| 50ma | 2.97 | sf | 125 | 21.07 | FAIL | 12.36 | FAIL |
| 50ma | 2.97 | fs | -40 | 22.06 | FAIL | 10.20 | FAIL |
| 50ma | 2.97 | fs | 27 | 21.32 | FAIL | 10.92 | FAIL |
| 50ma | 2.97 | fs | 125 | 20.32 | FAIL | 12.16 | FAIL |
| 50ma | 3.30 | tt | -40 | 23.75 | FAIL | 10.96 | FAIL |
| 50ma | 3.30 | tt | 27 | 22.85 | FAIL | 11.14 | FAIL |
| 50ma | 3.30 | tt | 125 | 21.75 | FAIL | 12.04 | FAIL |
| 50ma | 3.30 | ss | -40 | 23.81 | FAIL | 11.11 | FAIL |
| 50ma | 3.30 | ss | 27 | 22.88 | FAIL | 11.36 | FAIL |
| 50ma | 3.30 | ss | 125 | 21.76 | FAIL | 12.34 | FAIL |
| 50ma | 3.30 | ff | -40 | 23.92 | FAIL | 10.97 | FAIL |
| 50ma | 3.30 | ff | 27 | 23.02 | FAIL | 11.00 | FAIL |
| 50ma | 3.30 | ff | 125 | 21.93 | FAIL | 11.74 | FAIL |
| 50ma | 3.30 | sf | -40 | 24.17 | FAIL | 11.24 | FAIL |
| 50ma | 3.30 | sf | 27 | 23.22 | FAIL | 11.31 | FAIL |
| 50ma | 3.30 | sf | 125 | 22.08 | FAIL | 12.15 | FAIL |
| 50ma | 3.30 | fs | -40 | 23.30 | FAIL | 10.68 | FAIL |
| 50ma | 3.30 | fs | 27 | 22.46 | FAIL | 10.97 | FAIL |
| 50ma | 3.30 | fs | 125 | 21.42 | FAIL | 11.92 | FAIL |
| 50ma | 3.63 | tt | -40 | 24.73 | FAIL | 11.61 | FAIL |
| 50ma | 3.63 | tt | 27 | 23.76 | FAIL | 11.39 | FAIL |
| 50ma | 3.63 | tt | 125 | 22.62 | FAIL | 11.96 | FAIL |
| 50ma | 3.63 | ss | -40 | 24.79 | FAIL | 11.72 | FAIL |
| 50ma | 3.63 | ss | 27 | 23.78 | FAIL | 11.57 | FAIL |
| 50ma | 3.63 | ss | 125 | 22.63 | FAIL | 12.23 | FAIL |
| 50ma | 3.63 | ff | -40 | 24.96 | FAIL | 11.73 | FAIL |
| 50ma | 3.63 | ff | 27 | 23.99 | FAIL | 11.34 | FAIL |
| 50ma | 3.63 | ff | 125 | 22.85 | FAIL | 11.72 | FAIL |
| 50ma | 3.63 | sf | -40 | 25.12 | FAIL | 11.90 | FAIL |
| 50ma | 3.63 | sf | 27 | 24.09 | FAIL | 11.58 | FAIL |
| 50ma | 3.63 | sf | 125 | 22.92 | FAIL | 12.08 | FAIL |
| 50ma | 3.63 | fs | -40 | 24.33 | FAIL | 11.32 | FAIL |
| 50ma | 3.63 | fs | 27 | 23.41 | FAIL | 11.20 | FAIL |
| 50ma | 3.63 | fs | 125 | 22.32 | FAIL | 11.83 | FAIL |

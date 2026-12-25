# Per-net result (issue #1033)

Generated from each completed leg's `pex.json`
(`extraction.resistance_graph.nets[]`). "graph" means `network.written` is
`reduced` or `scalar`; otherwise the entry is `network.fallback_reason`.
The `raised-caps` leg (all four caps) wrote no report, so it has no column:
every net's result under it is unknown.

| net | terminals (sizes probe) | default-caps | terminals-only-caps | cells-default-caps |
|---|---|---|---|---|
| `\$27` | 2 | graph (scalar) | graph (scalar) | graph (scalar) |
| `\$28` | 2 | graph (scalar) | graph (scalar) | graph (scalar) |
| `\$29` | 2 | graph (scalar) | graph (scalar) | graph (scalar) |
| `0` | 6 | `terminal_mismatch` | `terminal_mismatch` | `terminal_mismatch` |
| `AMP_ENN` | 11 | graph (reduced, 55 R) | graph (reduced, 55 R) | graph (reduced, 55 R) |
| `BIASP` | 9 | graph (reduced, 36 R) | graph (reduced, 36 R) | graph (reduced, 36 R) |
| `BIAS_ENN` | 3 | graph (reduced, 3 R) | graph (reduced, 3 R) | graph (reduced, 3 R) |
| `CL_CMP` | 5 | `terminal_mismatch` | `terminal_mismatch` | `terminal_mismatch` |
| `CL_SNS` | 4 | graph (reduced, 6 R) | graph (reduced, 6 R) | graph (reduced, 6 R) |
| `EA_CZ` | 1 | `graph_status_skipped` | `graph_status_skipped` | `graph_status_skipped` |
| `EA_D1` | 4 | graph (reduced, 6 R) | graph (reduced, 6 R) | graph (reduced, 6 R) |
| `EA_D2` | 5 | graph (reduced, 10 R) | graph (reduced, 10 R) | graph (reduced, 10 R) |
| `EA_OUT` | 57 | `graph_too_large` | `graph_too_large` | graph (reduced, 1596 R) |
| `EA_TAIL` | 4 | graph (reduced, 6 R) | graph (reduced, 6 R) | graph (reduced, 6 R) |
| `EN` | 12 | graph (reduced, 66 R) | graph (reduced, 66 R) | graph (reduced, 66 R) |
| `ENB` | 5 | `pair_resistance_unavailable` | `pair_resistance_unavailable` | `pair_resistance_unavailable` |
| `FB` | 5 | `pair_resistance_unavailable` | `pair_resistance_unavailable` | `pair_resistance_unavailable` |
| `NB` | 6 | graph (reduced, 15 R) | graph (reduced, 15 R) | graph (reduced, 15 R) |
| `N_FBB` | 2 | graph (scalar) | graph (scalar) | graph (scalar) |
| `PB` | 5 | graph (reduced, 10 R) | graph (reduced, 10 R) | graph (reduced, 10 R) |
| `RC_A` | 7 | graph (reduced, 21 R) | graph (reduced, 21 R) | graph (reduced, 21 R) |
| `RC_B` | 6 | graph (reduced, 15 R) | graph (reduced, 15 R) | graph (reduced, 15 R) |
| `RC_TAIL` | 3 | graph (reduced, 3 R) | graph (reduced, 3 R) | graph (reduced, 3 R) |
| `SS` | 4 | `terminal_mismatch` | `terminal_mismatch` | `terminal_mismatch` |
| `TS_CMP` | 6 | `terminal_mismatch` | `terminal_mismatch` | `terminal_mismatch` |
| `TS_MID` | 5 | `pair_resistance_unavailable` | `pair_resistance_unavailable` | `pair_resistance_unavailable` |
| `TS_REF` | 4 | graph (reduced, 6 R) | graph (reduced, 6 R) | graph (reduced, 6 R) |
| `TS_SNS` | 4 | graph (reduced, 6 R) | graph (reduced, 6 R) | graph (reduced, 6 R) |
| `VIN` | 77 | `graph_too_large` | `graph_too_large` | `graph_too_large` |
| `VOUT` | 51 | `graph_too_large` | `graph_too_large` | `graph_too_large` |
| `VREF` | 3 | `pair_resistance_unavailable` | `pair_resistance_unavailable` | `pair_resistance_unavailable` |

## Counts

| result | default-caps | terminals-only-caps | cells-default-caps |
|---|---|---|---|
| graph: reduced | 15 | 15 | 16 |
| graph: scalar | 4 | 4 | 4 |
| legacy: graph_status_skipped | 1 | 1 | 1 |
| legacy: graph_too_large | 3 | 3 | 2 |
| legacy: pair_resistance_unavailable | 4 | 4 | 4 |
| legacy: terminal_mismatch | 4 | 4 | 4 |
| **graph-derived** | 19 | 19 | 20 |
| **total** | 31 | 31 | 31 |

# Comparator sizing record 20261227-203900-cfd6fae2-i907-sizing-compare (issue #907)

- **Record ID**: 20261227-203900-cfd6fae2-i907-sizing-compare
- **Supersedes**: `20261204-062747-760aeee8-i907-sizing-compare`
- **Experiment**: `thermal` — comparator sizing study against the DR-005 trip / reset / interval nominals: cross-coupled/diode load width ratio (`M_RCC1/2` against `M_RCD1/2`, production 17/10 = 1.7) and `M_TSPR` sense/reference centreing (production 7 µm), measured with the bench's own DR-005 staircase (`sim/thermal/run_sizing.py` driving `run_hysteresis.py` / `batch_thermal_staircase.py`, issues #511/#541) on the real LDO bench. Measurement only: states are recorded, no spec row, target or bound is applied or relaxed.
- **Row under test**: spec/target-spec.md Thermal row per DR-005 — 150 °C nominal trip / 135 °C nominal reset / 15 °C nominal interval, above the 125 °C rated-operation ceiling (untrimmed, PVT-loose by the DR's own wording). Every crossing above 125 °C runs the pinned BSIM models in extrapolation past DR-004's characterized axis.
- **Historical reference** (`20261105-202028-97cd9a9e-qual-15corner`, recomputed): tt/3.30 V trip/reset midpoints 172.3438 / 159.2188 °C; minimum lower-bound trip margin 36.875 °C above 125 °C at ss_3.63V; minimum lower-bound interval 12.1875 °C at fs_2.97V; test-plan checks all pass.

## Nominal screen at tt / 3.30 V

### Load width ratio (sense/reference bias fixed at production)

| variant | W_RCC1/2 (µm) | ratio | trip (°C) | reset (°C) | interval (°C) | Δtrip vs 150 | Δreset vs 135 | Δinterval vs 15 | record |
|---|---|---|---|---|---|---|---|---|---|---|---|
| prod | 17 | 1.70 | 172.3438 [172.1875, 172.5] | 159.2188 [159.0625, 159.375] | 13.125 (min 12.8125, max 13.4375) | +22.34 | +24.22 | -1.875 | `20261203-230358-f5ec9098-i907-prod` |
| r15 | 15 | 1.50 | 170.1562 [170, 170.3125] | 161.4062 [161.25, 161.5625] | 8.75 (min 8.4375, max 9.0625) | +20.16 | +26.41 | -6.25 | `20261203-230358-f5ec9098-i907-r15` |
| r185 | 18.5 | 1.85 | 173.9062 [173.75, 174.0625] | 157.6562 [157.5, 157.8125] | 16.25 (min 15.9375, max 16.5625) | +23.91 | +22.66 | +1.25 | `20261203-230358-f5ec9098-i907-r185` |
| r20 | 20 | 2.00 | 175.1562 [175, 175.3125] | 156.4062 [156.25, 156.5625] | 18.75 (min 18.4375, max 19.0625) | +25.16 | +21.41 | +3.75 | `20261203-230358-f5ec9098-i907-r20` |
| r235 | 23.5 | 2.35 | 177.9688 [177.8125, 178.125] | 153.5938 [153.4375, 153.75] | 24.375 (min 24.0625, max 24.6875) | +27.97 | +18.59 | +9.375 | `20261203-230358-f5ec9098-i907-r235` |

### Sense/reference centreing (ratio 1.85 = `r185` held fixed; `M_TSPR` widened)

| variant | W_TSPR (µm) | trip (°C) | reset (°C) | interval (°C) | Δtrip vs 150 | Δreset vs 135 | Δinterval vs 15 | record |
|---|---|---|---|---|---|---|---|---|---|---|
| r185 | 7 | 173.9062 [173.75, 174.0625] | 157.6562 [157.5, 157.8125] | 16.25 (min 15.9375, max 16.5625) | +23.91 | +22.66 | +1.25 | `20261203-230358-f5ec9098-i907-r185` |
| r185_tspr9 | 9 | 158.9062 [158.75, 159.0625] | 143.5938 [143.4375, 143.75] | 15.3125 (min 15, max 15.625) | +8.906 | +8.594 | +0.3125 | `20261203-230358-f5ec9098-i907-r185_tspr9` |
| r185_tspr11 | 11 | 146.0938 [145.9375, 146.25] | 131.7188 [131.5625, 131.875] | 14.375 (min 14.0625, max 14.6875) | -3.906 | -3.281 | -0.625 | `20261203-230358-f5ec9098-i907-r185_tspr11` |
| r185_tspr13 | 13 | 134.8438 [134.6875, 135] | unresolved: reset at or below 130 C (below the search floor) (hot: held already at the coldest grid point 130 C) | unresolved (one crossing unresolved) | -15.16 | — | — | `20261203-230358-f5ec9098-i907-r185_tspr13` |

A crossing is `midpoint [bracket lo, bracket hi]`; the interval's conservative bound is the lower trip edge minus the upper reset edge. Δ columns are midpoint errors against the DR-005 nominals.

#### What each knob moved (least-squares slopes over the resolved rows)

- **Load width ratio** (1.5 → 2.35, `r15` → `r235`, 5 resolved rows), per +1.0 of ratio: trip +9.12 °C, reset -9.12 °C, interval +18.24 °C, window centre +0.00 °C.
- **`M_TSPR` width at the held ratio** (7 → 11, `r185` → `r185_tspr11`, 3 resolved rows), per +1 µm: trip -6.95 °C, reset -6.48 °C, interval -0.47 °C, window centre -6.72 °C.
- Rows excluded from both slopes (a crossing unresolved): `r185_tspr13`.
- DR-005 nominal window centre (150 / 135 °C): 142.5 °C.

## 15-corner comparison: production control vs candidate

- **Control reproduces the graded record**: 15/15 corners bracket-for-bracket identical to `20261105-202028-97cd9a9e-qual-15corner` (all identical).
- **Control**: `20261203-230358-f5ec9098-i907-prod` (688 points, complete: True; both crossings resolved to tolerance at 15/15 corners); **Candidate**: `20261203-235753-c9942adf-i907-r185_tspr11` (555 points, complete: False, crossings rebuilt from recorded points (see incomplete attempts under Disclosed limits); both crossings resolved to tolerance at 10/15 corners), `M_RCC1/2` W = 18.5 µm (ratio 1.85), `M_TSPR` W = 11 µm.

| corner | control trip | control reset | control interval | cand trip | cand reset | cand interval | Δtrip | Δreset | Δinterval |
|---|---|---|---|---|---|---|---|---|---|
| tt_2.97V | 175.7812 [175.625, 175.9375] | 162.9688 [162.8125, 163.125] | 12.8125 (12.5–13.125) | 152.0312 [151.875, 152.1875] | 137.3438 [137.1875, 137.5] | 14.6875 (14.375–15) | -23.75 | -25.62 | +1.875 |
| ss_2.97V | 171.0938 [170.9375, 171.25] | 158.2812 [158.125, 158.4375] | 12.8125 (12.5–13.125) | 145.4688 [145.3125, 145.625] | 131.4062 [131.25, 131.5625] | 14.0625 (13.75–14.375) | -25.62 | -26.88 | +1.25 |
| ff_2.97V | 179.8438 [179.6875, 180] | 166.7188 [166.5625, 166.875] | 13.125 (12.8125–13.4375) | 157.3438 [157.1875, 157.5] | 142.3438 [142.1875, 142.5] | 15 (14.6875–15.3125) | -22.5 | -24.38 | +1.875 |
| sf_2.97V | 169.5312 [169.375, 169.6875] | 156.4062 [156.25, 156.5625] | 13.125 (12.8125–13.4375) | 145.1562 [145, 145.3125] | 130.7812 [130.625, 130.9375] | 14.375 (14.0625–14.6875) | -24.38 | -25.62 | +1.25 |
| fs_2.97V | 181.4062 [181.25, 181.5625] | 168.9062 [168.75, 169.0625] | 12.5 (12.1875–12.8125) | 158.5938 [158.4375, 158.75] | 143.9062 [143.75, 144.0625] | 14.6875 (14.375–15) | -22.81 | -25 | +2.188 |
| tt_3.30V | 172.3438 [172.1875, 172.5] | 159.2188 [159.0625, 159.375] | 13.125 (12.8125–13.4375) | 146.0938 [145.9375, 146.25] | 131.7188 [131.5625, 131.875] | 14.375 (14.0625–14.6875) | -26.25 | -27.5 | +1.25 |
| ss_3.30V | 166.7188 [166.5625, 166.875] | 153.9062 [153.75, 154.0625] | 12.8125 (12.5–13.125) | 138.9062 [138.75, 139.0625] | ≤ 130 (search floor) | ≥ 8.75 (from bounds) | -27.81 | — | — |
| ff_3.30V | 177.0312 [176.875, 177.1875] | 163.9062 [163.75, 164.0625] | 13.125 (12.8125–13.4375) | 152.3438 [152.1875, 152.5] | 137.3438 [137.1875, 137.5] | 15 (14.6875–15.3125) | -24.69 | -26.56 | +1.875 |
| sf_3.30V | 166.0938 [165.9375, 166.25] | 152.9688 [152.8125, 153.125] | 13.125 (12.8125–13.4375) | 139.5312 [139.375, 139.6875] | ≤ 130 (search floor) | ≥ 9.375 (from bounds) | -26.56 | — | — |
| fs_3.30V | 178.2812 [178.125, 178.4375] | 165.4688 [165.3125, 165.625] | 12.8125 (12.5–13.125) | 152.6562 [152.5, 152.8125] | 137.9688 [137.8125, 138.125] | 14.6875 (14.375–15) | -25.62 | -27.5 | +1.875 |
| tt_3.63V | 168.2812 [168.125, 168.4375] | 155.1562 [155, 155.3125] | 13.125 (12.8125–13.4375) | 139.8438 [139.6875, 140] | ≤ 130 (search floor) | ≥ 9.6875 (from bounds) | -28.44 | — | — |
| ss_3.63V | 162.0312 [161.875, 162.1875] | 149.2188 [149.0625, 149.375] | 12.8125 (12.5–13.125) | 132.0312 [131.875, 132.1875] | ≤ 130 (search floor) | ≥ 1.875 (from bounds) | -30 | — | — |
| ff_3.63V | 173.5938 [173.4375, 173.75] | 160.4688 [160.3125, 160.625] | 13.125 (12.8125–13.4375) | 146.7188 [146.5625, 146.875] | 132.0312 [131.875, 132.1875] | 14.6875 (14.375–15) | -26.88 | -28.44 | +1.562 |
| sf_3.63V | 162.3438 [162.1875, 162.5] | 148.9062 [148.75, 149.0625] | 13.4375 (13.125–13.75) | 133.5938 [133.4375, 133.75] | ≤ 130 (search floor) | ≥ 3.4375 (from bounds) | -28.75 | — | — |
| fs_3.63V | 174.2188 [174.0625, 174.375] | 161.4062 [161.25, 161.5625] | 12.8125 (12.5–13.125) | 146.0938 [145.9375, 146.25] | 132.0312 [131.875, 132.1875] | 14.0625 (13.75–14.375) | -28.12 | -29.38 | +1.25 |

Δinterval is on the conservative lower bound (lower trip bracket edge − upper reset bracket edge); Δtrip / Δreset are on the midpoints. One bisection step = 0.3125 °C.

### Extrema (conservative bracket edges)

**Production control** (`20261203-230358-f5ec9098-i907-prod`; 15/15 corners with both crossings resolved):

- Smallest trip margin above the 125 °C rated ceiling: **36.875 °C** at ss_3.63V (lower trip bracket edge) — the observed guard band.
- Highest trip across 15 bracketed corners is ≤ 181.5625 °C (upper edge at fs_2.97V).
- Reset range at corners with both crossings resolved: 148.75–169.0625 °C (lower edge at sf_3.63V, upper edge at fs_2.97V)
- Smallest cooling interval (conservative lower bound): **12.1875 °C** at fs_2.97V
- Nominal (tt/3.30 V) trip margin above 125 °C: 47.3438 °C (midpoint)
- Point records of the bracket edges behind these extrema (8 files under `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-prod/points/`): `fs_2.97V_cold_exc_181.25C.json`, `fs_2.97V_cold_exc_181.562C.json`, `fs_2.97V_hot_168.75C.json`, `fs_2.97V_hot_169.062C.json`, `sf_3.63V_hot_148.75C.json`, `sf_3.63V_hot_149.062C.json`, `ss_3.63V_cold_exc_161.875C.json`, `ss_3.63V_cold_exc_162.188C.json`

**Candidate** (`20261203-235753-c9942adf-i907-r185_tspr11`; 10/15 corners with both crossings resolved; unresolved: sf_3.30V, sf_3.63V, ss_3.30V, ss_3.63V, tt_3.63V):

- Smallest trip margin above 125 °C across 15/15 corners with bounds is ≥ **6.875 °C** (bound set at ss_3.63V).
- Highest trip across 15 bracketed corners is ≤ 158.75 °C (upper edge at fs_2.97V).
- Reset range at corners with both crossings resolved: 130.625–144.0625 °C (lower edge at sf_2.97V, upper edge at fs_2.97V)
- Smallest cooling interval across 15/15 corners with bounds is ≥ **1.875 °C** (bound set at ss_3.63V).
- Nominal (tt/3.30 V) trip margin above 125 °C: 21.0938 °C (midpoint)
- Point records of the bracket edges behind these extrema (9 files under `sim/thermal/hysteresis/20261203-235753-c9942adf-i907-r185_tspr11/points/`): `fs_2.97V_cold_exc_158.438C.json`, `fs_2.97V_cold_exc_158.75C.json`, `fs_2.97V_hot_143.75C.json`, `fs_2.97V_hot_144.062C.json`, `sf_2.97V_hot_130.625C.json`, `sf_2.97V_hot_130.938C.json`, `ss_3.63V_cold_exc_131.875C.json`, `ss_3.63V_cold_exc_132.188C.json`, `ss_3.63V_hot_130C.json`
- Corners without both crossings resolved: sf_3.30V, sf_3.63V, ss_3.30V, ss_3.63V, tt_3.63V; bounds under Disclosed limits.

  Partial bisection brackets use the available point records. At each floor-limited corner, the interval lower bound is the lower trip bracket edge minus the search floor. The actual minimum interval and the corner where it occurs can differ from the smallest lower bound.

### Reading for #805 / #301 (derived from the tables above; targets unchanged)

- **A load-width-ratio resize sets the interval and nothing else.** Across 5 ratios (1.50 → 2.35) at tt/3.30 V the interval moves +18.24 °C per unit of ratio while the window centre moves +0.00 °C per unit; trip rises +9.12 and reset falls -9.12 °C per unit about the production centre of 165.7812 °C.
- At the production sense/reference bias, the ratio for the 15 °C nominal interval at tt/3.30 V interpolates to **1.80** (`M_RCC1/2` W ≈ 18.0 µm).
- **The `M_TSPR` sense/reference bias moves the window.** Widening it from 7 to 11 µm at the held ratio shifts the centre -6.72 °C per µm (trip -6.95, reset -6.48) and costs -0.47 °C of interval per µm.
- **Closest measured point to the DR-005 nominals at tt/3.30 V: `r185_tspr11`** (ratio 1.85, `M_TSPR` 11 µm) — trip 146.0938 °C (-3.91 vs 150), reset 131.7188 °C (-3.28 vs 135), interval 14.375 °C (-0.62 vs 15); production — trip 172.3438 °C (+22.34), reset 159.2188 °C (+24.22), interval 13.125 °C (-1.88).
- The candidate uses a load ratio of 1.85 and an `M_TSPR` width of 11 µm. Both crossings resolved at 10 of 15 requested corners for the candidate and 15 for the control.
- Across the corners with bounds in each run, the candidate's minimum cooling interval is ≥ 1.875 °C (lower bound set at ss_3.63V, control ≥ 12.1875 °C at fs_2.97V). Its minimum trip margin above 125 °C is ≥ 6.875 °C (lower bound set at ss_3.63V, control ≥ 36.875 °C at ss_3.63V).
- At tt/3.30 V the trip error relative to 150 °C is -3.91 °C (control +22.34 °C).
- The nominal screen identifies the load ratio as the interval adjustment and the sense/reference bias as the placement adjustment. Issue #301 tracks the interpretation of the 25 °C guard band.
- **Absolute temperatures above 125 °C** are model extrapolation (Disclosed limits); mismatch margin is unmeasured (deterministic corners only).

### Pairing and provenance

- Base revision `f5ec90983e4f764169bc6ceb2ff38541a2d584d8` (same for both: False; bench digests identical: False); staircase testbench sha256 `138f832a42b41064…` (same: True); production schematic sha256 `1378c2d440e6ffc2…` (same: True).
- Control bisection tolerance 0.3125 °C (same for candidate: True); search ceiling: control ff: 185, candidate ff: 185 (same: True; the bench's default is ff: 180, issue #231).
- Submitter pin: sky130A @ open_pdks `f6eeac7dad08…` (same for both: True). Executed worker PDK — control: executed `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` on 688 points, stamp comparison {'match': 688}; candidate: executed `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` on 555 points, stamp comparison {'match': 555}.
- Submitter-side `ngspice -v` `ngspice-47 : Circuit level simulation program` (identical for both: True); local netlister `XSCHEM V3.4.7`; declared baseline {"ngspice": "47", "xschem": "3.4.7"}. The simulator that actually ran is the worker's, below.
- Solver report coverage (control), joined by job ID: 270/270 jobs and 688/688 recorded points.
- Executed fleet environment (control, from `worker-jobs.jsonl`, 270 runner-matched jobs covering 688 recorded points over 7 round(s)): worker simulator `ngspice-47 : Circuit level simulation program`; runner klt `0.9.0` / client klt `0.9.0` (compatibility match); engine build match, PDK stamp match (sources-sha256:4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67); image ami-09c14f55df4958cbd on c6i.8xlarge, c7i.4xlarge, c7i.8xlarge, m6i.4xlarge, m7i.4xlarge (spot, us-east-1); longest job 59 s.
- Solver report coverage (candidate), joined by job ID: 215/215 jobs and 555/555 recorded points.
- Executed fleet environment (candidate, from `worker-jobs.jsonl`, 215 runner-matched jobs covering 555 recorded points over 4 round(s)): worker simulator `ngspice-47 : Circuit level simulation program`; runner klt `0.10.0`; `0.9.0` / client klt `0.10.14.dev1239+ga53d10ccab03`; `0.9.0` (compatibility match); engine build match, mismatch, PDK stamp match (sources-sha256:4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67); image ami-09c14f55df4958cbd, unknown on c6i.4xlarge, c7i.4xlarge, c7i.8xlarge, m6i.4xlarge, m7i.4xlarge (spot, us-east-1); longest job 83 s.
- Executed environment agreement for jobs with solver reports: **different**. Across all recorded points: **different**.
- Geometry and netlist diffs: `netlist.diff` + `sizing.json` in each run directory (control True, candidate True); every point record under `<run>/points/`.

### Disclosed limits

- control `20261203-230358-f5ec9098-i907-prod`: dependent-round points not submitted because they lie above the process's search ceiling (issue #231 rule): ff_2.97V cold@188C, ff_2.97V en@188C.
- candidate `20261203-235753-c9942adf-i907-r185_tspr11`: 25 submission failure(s) (refusals.jsonl). backend 'batch' requires 2am's batch-fleet-provision.sh -- set request.batch.provision_script_path or the $KLT_BATCH_PROVISION_SCRIPT environment variable (see docs/cli/sim.md's 'Batch backend')
- candidate `20261203-235753-c9942adf-i907-r185_tspr11`: 25 submission failure(s) (refusals.jsonl). batch backend failed: aws s3 cp (netlist input) failed (exit 255): The config profile (batch-runner-submit) could not be found
- candidate `20261203-235753-c9942adf-i907-r185_tspr11`: latest incomplete snapshot `result-incomplete-202044.json`. The table retains crossing bounds supported by the recorded points.
- candidate `20261203-235753-c9942adf-i907-r185_tspr11` sf_3.30V: t_reset_falling_c unresolved — hot: held already at the coldest grid point 130 C (bracket start) ⇒ reset at or below 130 C (below the search floor).
- candidate `20261203-235753-c9942adf-i907-r185_tspr11` sf_3.63V: t_reset_falling_c unresolved — hot: held already at the coldest grid point 130 C (bracket start) ⇒ reset at or below 130 C (below the search floor).
- candidate `20261203-235753-c9942adf-i907-r185_tspr11` ss_3.30V: t_reset_falling_c unresolved — hot: held already at the coldest grid point 130 C (bracket start) ⇒ reset at or below 130 C (below the search floor).
- candidate `20261203-235753-c9942adf-i907-r185_tspr11` ss_3.63V: t_reset_falling_c unresolved — hot: held already at the coldest grid point 130 C (bracket start) ⇒ reset at or below 130 C (below the search floor).
- candidate `20261203-235753-c9942adf-i907-r185_tspr11` tt_3.63V: t_reset_falling_c unresolved — hot: held already at the coldest grid point 130 C (bracket start) ⇒ reset at or below 130 C (below the search floor).
- Model extrapolation: resolved crossing brackets above DR-004's 125 °C characterized ceiling rely on extrapolated models. A reset held at the 130 °C search floor has only an upper bound of 130 °C. Its position relative to 125 °C is unknown.
- Issue #919 resumed this run on 2026-12-27 from an enrolled batch submitter (resume-20261227-193039-020019.json; client klt 0.10.14.dev1239+ga53d10ccab03 against fleet runner klt 0.10.0, compatibility match on every job; one-unit preflight job klt-sim-ea46a1ecca93 under preflight-20261227/). Rounds 1 and 2 bisected the 15 trip and 10 in-range reset brackets from 1.25 °C to the 0.3125 °C tolerance (50 points); round 3 ran the 220 dependent cold / EN / amplitude points at the 10 corners with both crossings resolved, none missing. The 50 entries in refusals.jsonl are the two 2026-12-04 attempts that stopped before launch; this resume added none. The 285 original point files are byte-identical (555 points in total).
- complete is False by construction: the bench completeness predicate needs both crossings at all 15 corners, and the five floor-limited resets cannot resolve on the default grid. Every point the planner can request on that grid has been run; result-incomplete-202044.json is the final snapshot of this run, not an interrupted attempt.
- The fleet worker ngspice binary changed between the 285 points of 2026-12-03 (worker banner equal to the local Nov-13 build, engine_build_comparison match) and the 270 points of the 2026-12-27 resume (worker banner Creation Date Mon Dec 7 2026, sha256 b53a1e33…, mismatch against the unchanged local binary); the runner image also stopped reporting its AMI id under runner klt 0.10.0. That is why the executed-environment agreement reads different; the worker simulator version (ngspice-47, KLU), the PDK stamp and runner compatibility agree on every job. Every final bracket pairs a 2026-12-03 edge with a 2026-12-27 edge, so solver-repeat-20261227/ re-ran all 20 such 2026-12-03 edge and floor points on the worker of today: held identical at 20/20 and max absolute ts_cmp difference 0.0 V, i.e. the rebuild is numerically transparent for this deck at those points.
- Mismatch margin: unmeasured: deterministic process/supply corners only; no Monte Carlo draw was run through the staircase, so no paired rising/falling crossings per mismatch sample exist.

### Cross-links

- Fed to #805 (DR-008 restart-evidence reconciliation) and #301 (fresh ratification) for the #810 review.
- Raw evidence: `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-prod`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r15`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r185`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r185_tspr11`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r185_tspr13`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r185_tspr9`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r20`; `sim/thermal/hysteresis/20261203-230358-f5ec9098-i907-r235`.
- Historical graded record: `sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner/`.

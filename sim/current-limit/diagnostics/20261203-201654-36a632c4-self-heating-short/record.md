# Record 20261203-201654-36a632c4-self-heating-short — self-heating held short (issue #909)

- **Experiment**: coupled electro-thermal held-short campaign on the production DUT (`design/ldo_3v3in_1v8out.sch`) through the current-limit bench's fixture (`sim/current-limit/testbench/tb_current_limit.sch`): pass-current cycling through heating, interruption, cooling and reapplication with the short held, and VOUT recovery after the fault is removed. Evidence for #805 / PR #810 (the DR-008(B) sustained-short estimate). No spec row is graded or changed here; the released-output window is the ratified Output row.
- **Backend**: `batch` (`klt sim`); 495 point record(s) under `points/`
- **PDK**: sky130A @ open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (the sim/pdk.json pin; submitter-resolved install `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`); models `/home/ubuntu/.ciel/sky130A/libs.tech/combined/sky130.lib.spice`
- **Executed worker PDK**: 1 distinct stamp(s) across the point records (each point keeps its own `remote.worker_environment`)
- **Tools**: ngspice ngspice-47 / xschem XSCHEM V3.4.7 (declared baseline {'ngspice': '42', 'xschem': '3.4.4'}); DRIFTED (recorded, not gated)
- **Repo state**: `bdbe4c7d` on `feature/issue-909` (working tree dirty at run time)
- **Inputs (sha256)**: `sim/current-limit/testbench/tb_current_limit.sch` `8bbc6bcb3fff337a…`, `design/ldo_3v3in_1v8out.sch` `1378c2d440e6ffc2…`, `design/ldo_3v3in_1v8out.sym` `5e2db71d9ad60b7b…`, `sim/spiceinit` `3cf811e1ae5fc75d…`, `sim/bin/_self_heating_short.py` `10b737338b1be78b…`, `sim/current-limit/self_heating_short.py` `5db37c4c340a8463…`
- **Netlist body sha256**: `f881a0c5811f71b398596cd1541008839e086bb0771b25bbb20f9a9bbe54d757` (29 seed nodes)
- **Command**: `python3 sim/current-limit/self_heating_short.py --resume sim/current-limit/diagnostics/20261203-201654-36a632c4-self-heating-short --klt uvx --from klayout-tools==0.9.* klt`
- **Complete**: True

## Conditions stated before grading

| Quantity | Value | Source |
|---|---|---|
| Input | 3.63 V (Vin_max) | ratified Input row |
| Load after release | 36 Ω (~50 mA at 1.8 V) | ratified Load row ceiling; the bench's own load |
| VOUT window | 1.764–1.836 V throughout 0.5–1 ms after release (0.5 ms settling dwell first) | ratified Output row |
| Comparator trip | TS_CMP < VIN/2 (window average) | sim/thermal staircase predicate |
| Current interruption | settled pass current < 10% of the untripped clamp current at that temperature | stated |
| Current reapplication | settled pass current > 90% of it | stated |
| Ambient | 85 °C | ASSUMED: DR-008(B)'s illustrative value; no ambient is ratified |
| Thermal resistance | 90 °C/W (reference) / 200 °C/W (trip case) | ASSEMBLY: DR-008(B)'s illustrative value / a small-package value that meets DR-008(A) at 85 °C and exceeds (B) |
| Heat capacity | 0.4 mJ/K; τ = θ·C = 36 ms (reference) / 80 ms (trip) | ASSUMED: a 1 mm² × 250 µm silicon die (1.63 J/(cm³·K)) is 0.41 mJ/K; a 10× sensitivity is re-integrated |
| Sensor coupling | ONE temperature: the sensor tracks the pass device (isothermal die) | ASSUMED; see limits |
| Equilibrium identified | within 0.25 K of the heat-balance point P(T) = (T−Ta)/θ of the measured curve | stated |
| Temperature sampling | heating grid 2 °C steps to 179 °C, cooling grid 1 °C steps, both crossings bisected to 0.5 °C | stated |

## Method

ngspice has no time-varying temperature, so the coupling is a staircase of independent `tran … uic` segments at a fixed temperature. Each segment is seeded, through klt's `options.nodeset`, with the settled END state (29 node voltages) of the segment before it on the same comparator branch; under `uic` that card is the initial node state, which is what preserves the regenerative comparator's state as the die heats and cools (the contract's seed shape, #178/#189/#647). The thermal side is integrated in Python: C_th·dT/dt = P_pass(T) − (T−Ta)/θ with P_pass the pass voltage drop times the delivered current, measured over each segment's settled window and piecewise-linear between the sampled temperatures. The die temperature is held within a segment (zero-order hold); the electrical state settles inside each 300 µs segment, more than 100× faster than the shortest thermal time constant (36 ms). After release the trace carries the release segment's window dissipation from the release instant (the recovery transient's own current is not resolved) and the segment's measured VOUT instants. Every trace column shares the one time axis: EN (low at t = 0, the bench's 100 µs edge, then asserted throughout the fault and the release), pass and sensor temperature (one node), pass dissipation and current, the comparator output, VOUT and the fault state. Rows at the same timestamp show successive states in order, including clamp reapplication immediately before fault release.

Per corner: `start` (cold start at Ta, EN edge at 100 µs, VOUT at the 1.8 V forcing level, the short lands at 1.0 ms and is held), a heating grid under the held short seeded from that state, bisection of the rising trip, a cooling grid seeded from the tripped edge, bisection of the falling reset (the current reapplication), then `release` segments (forcing branch open at t = 0, EN high) at the temperatures the cases call for, plus a released-but-still-tripped cooling chain showing where the output comes back once the fault is gone.

## Results

### tt / 3.63 V

- Held-short clamp at 85 °C: I_pass = 173.1 mA, P_pass = 628.2 mW; at 125 °C: 167.0 mA (606.3 mW) — both inside DR-004's characterized axis
- **Fault-state trip** (rising, short held): **169.75 °C** (bracket [169.5, 170.0]); **reset** (falling, short held): **155.25 °C** (bracket [155.0, 155.5]); hysteresis 14.50 °C; clamp current at the last untripped sample 160.4 mA
- Light-load staircase (≈1 mA, imposed temperature; record 20261105-202028-97cd9a9e-qual-15corner) at this corner: trip bracket [168.125, 168.4375] °C, reset bracket [155.0, 155.3125] °C
- Tripped-state dissipation: 0.055–0.056 mW (current interrupted)
- Released while still tripped: VOUT recovers by 154.75 °C and is still off at 155.75 °C (fault removed, 1 °C steps down)

| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |
|---|---|---|---|---|---|---|---|
| ref85_90 | 90 | 0.4 mJ/K | powered equilibrium | 138.64 / — | — | 138.89 °C (eq) | **PASS** 1.7985–1.7986 V |
| trip85_200 | 200 | 0.4 mJ/K | trips, cycles | 169.75 / 155.25 | 0.0446 | 155.25 °C (reset) | **PASS** 1.7984–1.7985 V |
| trip85_200_c10 | 200 | 4 mJ/K | trips, cycles | 169.75 / 155.25 | 0.4464 | 155.25 °C (reset) | **PASS** 1.7984–1.7985 V |
| trip85_200_tripped | 200 | 0.4 mJ/K | trips, cycles | 169.75 / 155.25 | 0.0446 | 164.75 °C (tripped) | **FAIL** 0.0000–0.0000 V |

Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):

- `ref85_90`: short_applied @ 1.00 ms / 85.0 °C → released @ 185.05 ms / 138.6 °C
- `trip85_200`: short_applied @ 1.00 ms / 85.0 °C → trip @ 100.45 ms / 169.8 °C (cycle 0) → current_interrupted @ 100.45 ms (cycle 0) → reset @ 115.47 ms / 155.2 °C (cycle 0) → current_reapplied @ 115.47 ms (cycle 0) → trip @ 145.09 ms / 169.8 °C (cycle 1) → current_interrupted @ 145.09 ms (cycle 1) → reset @ 160.11 ms / 155.2 °C (cycle 1) → current_reapplied @ 160.11 ms (cycle 1) → released @ 160.11 ms / 155.2 °C
- `trip85_200_c10`: short_applied @ 1.00 ms / 85.0 °C → trip @ 995.53 ms / 169.8 °C (cycle 0) → current_interrupted @ 995.53 ms (cycle 0) → reset @ 1145.67 ms / 155.2 °C (cycle 0) → current_reapplied @ 1145.67 ms (cycle 0) → trip @ 1441.94 ms / 169.8 °C (cycle 1) → current_interrupted @ 1441.94 ms (cycle 1) → reset @ 1592.08 ms / 155.2 °C (cycle 1) → current_reapplied @ 1592.08 ms (cycle 1) → released @ 1592.08 ms / 155.2 °C
- `trip85_200_tripped`: short_applied @ 1.00 ms / 85.0 °C → trip @ 100.45 ms / 169.8 °C (cycle 0) → current_interrupted @ 100.45 ms (cycle 0) → reset @ 115.47 ms / 155.2 °C (cycle 0) → current_reapplied @ 115.47 ms (cycle 0) → trip @ 145.09 ms / 169.8 °C (cycle 1) → current_interrupted @ 145.09 ms (cycle 1) → released @ 149.96 ms / 164.8 °C

### ss / 3.63 V

- Held-short clamp at 85 °C: I_pass = 205.1 mA, P_pass = 744.5 mW; at 125 °C: 197.9 mA (718.4 mW) — both inside DR-004's characterized axis
- **Fault-state trip** (rising, short held): **163.75 °C** (bracket [163.5, 164.0]); **reset** (falling, short held): **149.25 °C** (bracket [149.0, 149.5]); hysteresis 14.50 °C; clamp current at the last untripped sample 191.1 mA
- Light-load staircase (≈1 mA, imposed temperature; record 20261105-202028-97cd9a9e-qual-15corner) at this corner: trip bracket [161.875, 162.1875] °C, reset bracket [149.0625, 149.375] °C
- Tripped-state dissipation: 0.057–0.057 mW (current interrupted)
- Released while still tripped: VOUT recovers by 148.75 °C and is still off at 149.75 °C (fault removed, 1 °C steps down)

| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |
|---|---|---|---|---|---|---|---|
| ref85_90 | 90 | 0.4 mJ/K | powered equilibrium | 148.05 / — | — | 148.30 °C (eq) | **PASS** 1.7984–1.7985 V |
| trip85_200 | 200 | 0.4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.0334 | 149.25 °C (reset) | **PASS** 1.7984–1.7985 V |
| trip85_200_c10 | 200 | 4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.3339 | 149.25 °C (reset) | **PASS** 1.7984–1.7985 V |
| trip85_200_tripped | 200 | 0.4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.0334 | 158.75 °C (tripped) | **FAIL** 0.0000–0.0000 V |

Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):

- `ref85_90`: short_applied @ 1.00 ms / 85.0 °C → released @ 188.68 ms / 148.0 °C
- `trip85_200`: short_applied @ 1.00 ms / 85.0 °C → trip @ 65.45 ms / 163.8 °C (cycle 0) → current_interrupted @ 65.45 ms (cycle 0) → reset @ 81.73 ms / 149.2 °C (cycle 0) → current_reapplied @ 81.73 ms (cycle 0) → trip @ 98.84 ms / 163.8 °C (cycle 1) → current_interrupted @ 98.84 ms (cycle 1) → reset @ 115.12 ms / 149.2 °C (cycle 1) → current_reapplied @ 115.12 ms (cycle 1) → released @ 115.12 ms / 149.2 °C
- `trip85_200_c10`: short_applied @ 1.00 ms / 85.0 °C → trip @ 645.52 ms / 163.8 °C (cycle 0) → current_interrupted @ 645.52 ms (cycle 0) → reset @ 808.35 ms / 149.2 °C (cycle 0) → current_reapplied @ 808.35 ms (cycle 0) → trip @ 979.41 ms / 163.8 °C (cycle 1) → current_interrupted @ 979.41 ms (cycle 1) → reset @ 1142.23 ms / 149.2 °C (cycle 1) → current_reapplied @ 1142.23 ms (cycle 1) → released @ 1142.23 ms / 149.2 °C
- `trip85_200_tripped`: short_applied @ 1.00 ms / 85.0 °C → trip @ 65.45 ms / 163.8 °C (cycle 0) → current_interrupted @ 65.45 ms (cycle 0) → reset @ 81.73 ms / 149.2 °C (cycle 0) → current_reapplied @ 81.73 ms (cycle 0) → trip @ 98.84 ms / 163.8 °C (cycle 1) → current_interrupted @ 98.84 ms (cycle 1) → released @ 104.09 ms / 158.8 °C

### ff / 3.63 V

- Held-short clamp at 85 °C: I_pass = 151.9 mA, P_pass = 551.5 mW; at 125 °C: 146.3 mA (530.9 mW) — both inside DR-004's characterized axis
- **Fault-state trip** (rising, short held): **174.75 °C** (bracket [174.5, 175.0]); **reset** (falling, short held): **160.25 °C** (bracket [160.0, 160.5]); hysteresis 14.50 °C; clamp current at the last untripped sample 139.3 mA
- Light-load staircase (≈1 mA, imposed temperature; record 20261105-202028-97cd9a9e-qual-15corner) at this corner: trip bracket [173.4375, 173.75] °C, reset bracket [160.3125, 160.625] °C
- Tripped-state dissipation: 0.056–0.059 mW (current interrupted)
- Released while still tripped: VOUT recovers by 159.75 °C and is still off at 160.75 °C (fault removed, 1 °C steps down)

| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |
|---|---|---|---|---|---|---|---|
| ref85_90 | 90 | 0.4 mJ/K | powered equilibrium | 132.19 / — | — | 132.44 °C (eq) | **PASS** 1.7986–1.7987 V |
| trip85_200 | 200 | 0.4 mJ/K | trips, cycles | 174.75 / 160.25 | 0.0779 | 160.25 °C (reset) | **PASS** 1.7983–1.7983 V |
| trip85_200_c10 | 200 | 4 mJ/K | trips, cycles | 174.75 / 160.25 | 0.7788 | 160.25 °C (reset) | **PASS** 1.7983–1.7983 V |
| trip85_200_tripped | 200 | 0.4 mJ/K | trips, cycles | 174.75 / 160.25 | 0.0779 | 169.75 °C (tripped) | **FAIL** 0.0000–0.0000 V |

Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):

- `ref85_90`: short_applied @ 1.00 ms / 85.0 °C → released @ 181.23 ms / 132.2 °C
- `trip85_200`: short_applied @ 1.00 ms / 85.0 °C → trip @ 166.04 ms / 174.8 °C (cycle 0) → current_interrupted @ 166.04 ms (cycle 0) → reset @ 180.14 ms / 160.2 °C (cycle 0) → current_reapplied @ 180.14 ms (cycle 0) → trip @ 243.93 ms / 174.8 °C (cycle 1) → current_interrupted @ 243.93 ms (cycle 1) → reset @ 258.03 ms / 160.2 °C (cycle 1) → current_reapplied @ 258.03 ms (cycle 1) → released @ 258.03 ms / 160.2 °C
- `trip85_200_c10`: short_applied @ 1.00 ms / 85.0 °C → trip @ 1651.44 ms / 174.8 °C (cycle 0) → current_interrupted @ 1651.44 ms (cycle 0) → reset @ 1792.43 ms / 160.2 °C (cycle 0) → current_reapplied @ 1792.43 ms (cycle 0) → trip @ 2430.28 ms / 174.8 °C (cycle 1) → current_interrupted @ 2430.28 ms (cycle 1) → reset @ 2571.27 ms / 160.2 °C (cycle 1) → current_reapplied @ 2571.27 ms (cycle 1) → released @ 2571.27 ms / 160.2 °C
- `trip85_200_tripped`: short_applied @ 1.00 ms / 85.0 °C → trip @ 166.04 ms / 174.8 °C (cycle 0) → current_interrupted @ 166.04 ms (cycle 0) → reset @ 180.14 ms / 160.2 °C (cycle 0) → current_reapplied @ 180.14 ms (cycle 0) → trip @ 243.93 ms / 174.8 °C (cycle 1) → current_interrupted @ 243.93 ms (cycle 1) → released @ 248.51 ms / 169.8 °C

### sf / 3.63 V

- Held-short clamp at 85 °C: I_pass = 168.3 mA, P_pass = 611.0 mW; at 125 °C: 163.5 mA (593.5 mW) — both inside DR-004's characterized axis
- **Fault-state trip** (rising, short held): **163.75 °C** (bracket [163.5, 164.0]); **reset** (falling, short held): **149.25 °C** (bracket [149.0, 149.5]); hysteresis 14.50 °C; clamp current at the last untripped sample 158.8 mA
- Light-load staircase (≈1 mA, imposed temperature; record 20261105-202028-97cd9a9e-qual-15corner) at this corner: trip bracket [162.1875, 162.5] °C, reset bracket [148.75, 149.0625] °C
- Tripped-state dissipation: 0.058–0.058 mW (current interrupted)
- Released while still tripped: VOUT recovers by 148.75 °C and is still off at 149.75 °C (fault removed, 1 °C steps down)

| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |
|---|---|---|---|---|---|---|---|
| ref85_90 | 90 | 0.4 mJ/K | powered equilibrium | 137.65 / — | — | 137.90 °C (eq) | **PASS** 1.7985–1.7986 V |
| trip85_200 | 200 | 0.4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.0427 | 149.25 °C (reset) | **PASS** 1.7985–1.7985 V |
| trip85_200_c10 | 200 | 4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.4270 | 149.25 °C (reset) | **PASS** 1.7985–1.7985 V |
| trip85_200_tripped | 200 | 0.4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.0427 | 158.75 °C (tripped) | **FAIL** 0.0000–0.0000 V |

Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):

- `ref85_90`: short_applied @ 1.00 ms / 85.0 °C → released @ 185.71 ms / 137.6 °C
- `trip85_200`: short_applied @ 1.00 ms / 85.0 °C → trip @ 89.82 ms / 163.8 °C (cycle 0) → current_interrupted @ 89.82 ms (cycle 0) → reset @ 106.10 ms / 149.2 °C (cycle 0) → current_reapplied @ 106.10 ms (cycle 0) → trip @ 132.52 ms / 163.8 °C (cycle 1) → current_interrupted @ 132.52 ms (cycle 1) → reset @ 148.80 ms / 149.2 °C (cycle 1) → current_reapplied @ 148.80 ms (cycle 1) → released @ 148.80 ms / 149.2 °C
- `trip85_200_c10`: short_applied @ 1.00 ms / 85.0 °C → trip @ 889.19 ms / 163.8 °C (cycle 0) → current_interrupted @ 889.19 ms (cycle 0) → reset @ 1052.01 ms / 149.2 °C (cycle 0) → current_reapplied @ 1052.01 ms (cycle 0) → trip @ 1316.19 ms / 163.8 °C (cycle 1) → current_interrupted @ 1316.19 ms (cycle 1) → reset @ 1479.01 ms / 149.2 °C (cycle 1) → current_reapplied @ 1479.01 ms (cycle 1) → released @ 1479.01 ms / 149.2 °C
- `trip85_200_tripped`: short_applied @ 1.00 ms / 85.0 °C → trip @ 89.82 ms / 163.8 °C (cycle 0) → current_interrupted @ 89.82 ms (cycle 0) → reset @ 106.10 ms / 149.2 °C (cycle 0) → current_reapplied @ 106.10 ms (cycle 0) → trip @ 132.52 ms / 163.8 °C (cycle 1) → current_interrupted @ 132.52 ms (cycle 1) → released @ 137.77 ms / 158.8 °C

### fs / 3.63 V

- Held-short clamp at 85 °C: I_pass = 177.8 mA, P_pass = 645.4 mW; at 125 °C: 170.4 mA (618.4 mW) — both inside DR-004's characterized axis
- **Fault-state trip** (rising, short held): **175.75 °C** (bracket [175.5, 176.0]); **reset** (falling, short held): **161.25 °C** (bracket [161.0, 161.5]); hysteresis 14.50 °C; clamp current at the last untripped sample 161.3 mA
- Light-load staircase (≈1 mA, imposed temperature; record 20261105-202028-97cd9a9e-qual-15corner) at this corner: trip bracket [174.0625, 174.375] °C, reset bracket [161.25, 161.5625] °C
- Tripped-state dissipation: 0.056–0.059 mW (current interrupted)
- Released while still tripped: VOUT recovers by 160.75 °C and is still off at 161.75 °C (fault removed, 1 °C steps down)

| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |
|---|---|---|---|---|---|---|---|
| ref85_90 | 90 | 0.4 mJ/K | powered equilibrium | 139.53 / — | — | 139.78 °C (eq) | **PASS** 1.7984–1.7985 V |
| trip85_200 | 200 | 0.4 mJ/K | trips, cycles | 175.75 / 161.25 | 0.0482 | 161.25 °C (reset) | **PASS** 1.7980–1.7981 V |
| trip85_200_c10 | 200 | 4 mJ/K | trips, cycles | 175.75 / 161.25 | 0.4818 | 161.25 °C (reset) | **PASS** 1.7980–1.7981 V |
| trip85_200_tripped | 200 | 0.4 mJ/K | trips, cycles | 175.75 / 161.25 | 0.0482 | 170.75 °C (tripped) | **FAIL** 0.0001–0.0001 V |

Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):

- `ref85_90`: short_applied @ 1.00 ms / 85.0 °C → released @ 183.85 ms / 139.5 °C
- `trip85_200`: short_applied @ 1.00 ms / 85.0 °C → trip @ 113.44 ms / 175.8 °C (cycle 0) → current_interrupted @ 113.44 ms (cycle 0) → reset @ 127.36 ms / 161.2 °C (cycle 0) → current_reapplied @ 127.36 ms (cycle 0) → trip @ 161.62 ms / 175.8 °C (cycle 1) → current_interrupted @ 161.62 ms (cycle 1) → reset @ 175.55 ms / 161.2 °C (cycle 1) → current_reapplied @ 175.55 ms (cycle 1) → released @ 175.55 ms / 161.2 °C
- `trip85_200_c10`: short_applied @ 1.00 ms / 85.0 °C → trip @ 1125.35 ms / 175.8 °C (cycle 0) → current_interrupted @ 1125.35 ms (cycle 0) → reset @ 1264.64 ms / 161.2 °C (cycle 0) → current_reapplied @ 1264.64 ms (cycle 0) → trip @ 1607.20 ms / 175.8 °C (cycle 1) → current_interrupted @ 1607.20 ms (cycle 1) → reset @ 1746.49 ms / 161.2 °C (cycle 1) → current_reapplied @ 1746.49 ms (cycle 1) → released @ 1746.49 ms / 161.2 °C
- `trip85_200_tripped`: short_applied @ 1.00 ms / 85.0 °C → trip @ 113.44 ms / 175.8 °C (cycle 0) → current_interrupted @ 113.44 ms (cycle 0) → reset @ 127.36 ms / 161.2 °C (cycle 0) → current_reapplied @ 127.36 ms (cycle 0) → trip @ 161.62 ms / 175.8 °C (cycle 1) → current_interrupted @ 161.62 ms (cycle 1) → released @ 166.15 ms / 170.8 °C

## Limits and what is still needed

- **Model extrapolation above 125 °C.** Every sampled temperature above DR-004's characterized 125 °C axis — most of each trajectory — runs the pinned BSIM models in extrapolation, the same caveat the thermal staircase records carry. The fault-state trip and reset temperatures and the clamp dissipation above 125 °C are not confirmed against silicon.
- **Heat capacity and sensor coupling are assumptions.** The time axis scales linearly with the assumed 0.4 mJ/K (the 10× case shows it); whether the die trips at all depends only on θ_JA, Ta and the measured P(T). The single-temperature model has the sensor track the pass device; a sensor that runs cooler than the pass device trips later, at a higher pass temperature, so each peak pass temperature here is a lower bound.
- **Pre-fault state.** The bench's forcing source holds VOUT at 1.8 V before the short, so the LDO enters the fault delivering only its own small share and the die is at the ambient when the short lands. A die pre-heated by the rated-load dissipation would start about 8 K warmer at 90 °C/W.
- **Zero-order hold.** The die temperature is constant within each segment; the electrical state is settled before it is read (span witnesses in every point record).
- **Measured high-temperature device and assembly data still needed** to bound the fault temperature and the restart margin: (1) the pass-device current–temperature characteristic under the clamp from 125 °C to the trip region on real silicon — the DR-008(B) extrapolation and this campaign both extend the BSIM models there; (2) the thermal-shutdown trip and reset temperatures under current limiting, with local comparator offset samples (paired trip/reset differences); (3) the assembly's transient thermal impedance (θ_JA(t), the die/package time constant) and the pass-to-sensor thermal coupling of the real die; (4) the output recovery time after a thermal trip at the rated load over temperature.
- **Links**: #805 and PR #810 (DR-008 sustained-short estimate: ≈148.24 °C predicted at 85 °C / 90 °C/W from the November ss/3.63 V short-current record), #908 (the imposed-temperature output-restart campaign), the light-load staircase record `sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner` quoted above, and the 2 ms imposed-temperature short `sim/current-limit/records/20261122-220637-f1d875fa`.

The traces were regenerated from the 495 recorded points with commit `589c98ada57c5acaefdeba7438ec342777142b69`.

- **Timestamp**: 2026-12-03T21:12:40+00:00
- Written by `sim/current-limit/self_heating_short.py`. Append-only: never edit this file — a correction is a new record directory (see sim/README.md).

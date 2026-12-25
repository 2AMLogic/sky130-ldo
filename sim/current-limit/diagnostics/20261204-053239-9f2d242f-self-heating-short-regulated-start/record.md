# Record 20261204-053239-9f2d242f-self-heating-short-regulated-start — self-heating held short (issue #909)

- **Experiment**: coupled electro-thermal held-short campaign on the production DUT (`design/ldo_3v3in_1v8out.sch`) through the current-limit bench's fixture (`sim/current-limit/testbench/tb_current_limit.sch`): pass-current cycling through heating, interruption, cooling and reapplication with the short held, and VOUT recovery after the fault is removed. Evidence for #805 / PR #810 (the DR-008(B) sustained-short estimate). No spec row is graded or changed here; the released-output window is the ratified Output row.
- **Backend**: `local` (`klt sim`); 99 point record(s) under `points/`
- **PDK**: sky130A @ open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (the sim/pdk.json pin; submitter-resolved install `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`); models `/home/ubuntu/.ciel/sky130A/libs.tech/combined/sky130.lib.spice`
- **Execution**: local ngspice with the pinned PDK.
- **Tools**: ngspice ngspice-47 / xschem XSCHEM V3.4.7 (declared baseline {'ngspice': '42', 'xschem': '3.4.4'}); DRIFTED (recorded, not gated)
- **Repo state**: `9f2d242f` on `feature/issue-909`
- **Inputs (sha256)**: `sim/current-limit/testbench/tb_current_limit.sch` `8bbc6bcb3fff337a…`, `design/ldo_3v3in_1v8out.sch` `1378c2d440e6ffc2…`, `design/ldo_3v3in_1v8out.sym` `5e2db71d9ad60b7b…`, `sim/spiceinit` `3cf811e1ae5fc75d…`, `sim/bin/_self_heating_short.py` `b132f39ed46ee207…`, `sim/current-limit/self_heating_short.py` `a50cdfa6e5961bbc…`
- **Netlist body sha256**: `5d27cfdcdfcb6c18167245de7cb82352ba6744eec44ef232f4a4e3f6e4e98c37` (30 seed nodes)
- **Command**: `python3 sim/current-limit/self_heating_short.py --backend local --processes ss --tag regulated-start`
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

ngspice has no time-varying temperature, so the coupling is a staircase of independent `tran … uic` segments at fixed temperatures. Each coarse heating point uses the ambient start seed. Each coarse cooling point uses the same tripped-edge seed. The rising bisection uses the latest conducting endpoint and the falling bisection uses the latest tripped endpoint. klt applies the recorded end voltages through `options.nodeset`. After sampling, Python integrates C_th·dT/dt = P_pass(T) − (T−Ta)/θ. Only pass-device heat enters this model. A 0 V source between the XM_PASS drain and VOUT measures the delivered current. Its product with VIN−VOUT is averaged over the settled window and the resulting power is interpolated between sampled temperatures. The held-short current, TS_CMP and VOUT follow the measured values on the same branch. The die temperature is held within a segment (zero-order hold); the electrical state settles inside each 300 µs segment, more than 100× faster than the shortest thermal time constant (36 ms). After release the trace carries the release segment's window dissipation from the release instant (the recovery transient's own current is not resolved) and the segment's measured VOUT instants. Every trace column shares the one time axis: EN (low at t = 0, the bench's 100 µs edge, then asserted throughout the fault and the release), pass and sensor temperature (one node), pass dissipation and current, the comparator output, VOUT and the fault state. Rows at the same timestamp show successive states in order, including clamp reapplication immediately before fault release.

Per corner: `start` (cold start at Ta, EN edge at 100 µs, the LDO regulating the 36 Ω load with the fault switch open, the short lands at 1.0 ms and is held), a heating grid under the held short seeded from that state, bisection of the rising trip, a cooling grid seeded from the tripped edge, bisection of the falling reset (the current reapplication), then `release` segments (forcing branch open at t = 0, EN high) at the temperatures the cases call for, plus a released cooling grid sharing the tripped-release seed, showing where the output comes back once the fault is gone.

## Results

### ss / 3.63 V

- Held-short pass current at 85 °C: 205.1 mA (744.4 mW).
- Conducting branch at 125 °C: 197.9 mA (718.2 mW).
- Held-short trip: **163.75 °C** (bracket [163.5, 164.0]).
- Held-short reset: **149.25 °C** (bracket [149.0, 149.5]).
- Hysteresis: 14.50 °C.
- Clamp current at the last untripped heating sample was 191.1 mA.
- Tripped-state pass dissipation: 0.165–0.760 µW.
- Released cooling grid: VOUT recovered by 148.75 °C.
- Released cooling grid: VOUT remained outside the window down to 149.75 °C.
- Light-load staircase (≈1 mA, imposed temperature; record 20261105-202028-97cd9a9e-qual-15corner) at this corner: trip bracket [161.875, 162.1875] °C, reset bracket [149.0625, 149.375] °C

| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |
|---|---|---|---|---|---|---|---|
| ref85_90 | 90 | 0.4 mJ/K | powered equilibrium | 148.04 / — | — | 148.29 °C (eq) | **PASS** 1.7984–1.7985 V |
| trip85_200 | 200 | 0.4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.0334 | 149.25 °C (reset) | **PASS** 1.7984–1.7985 V |
| trip85_200_c10 | 200 | 4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.3339 | 149.25 °C (reset) | **PASS** 1.7984–1.7985 V |
| trip85_200_tripped | 200 | 0.4 mJ/K | trips, cycles | 163.75 / 149.25 | 0.0334 | 158.75 °C (tripped) | **FAIL** 0.0000–0.0000 V |

Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):

- `ref85_90`: short_applied @ 1.00 ms / 85.0 °C → released @ 188.84 ms / 148.0 °C
- `trip85_200`: short_applied @ 1.00 ms / 85.0 °C → trip @ 65.47 ms / 163.8 °C (cycle 0) → current_interrupted @ 65.47 ms (cycle 0) → reset @ 81.75 ms / 149.2 °C (cycle 0) → current_reapplied @ 81.75 ms (cycle 0) → trip @ 98.87 ms / 163.8 °C (cycle 1) → current_interrupted @ 98.87 ms (cycle 1) → reset @ 115.15 ms / 149.2 °C (cycle 1) → current_reapplied @ 115.15 ms (cycle 1) → released @ 115.15 ms / 149.2 °C
- `trip85_200_c10`: short_applied @ 1.00 ms / 85.0 °C → trip @ 645.74 ms / 163.8 °C (cycle 0) → current_interrupted @ 645.74 ms (cycle 0) → reset @ 808.54 ms / 149.2 °C (cycle 0) → current_reapplied @ 808.54 ms (cycle 0) → trip @ 979.68 ms / 163.8 °C (cycle 1) → current_interrupted @ 979.68 ms (cycle 1) → reset @ 1142.48 ms / 149.2 °C (cycle 1) → current_reapplied @ 1142.48 ms (cycle 1) → released @ 1142.48 ms / 149.2 °C
- `trip85_200_tripped`: short_applied @ 1.00 ms / 85.0 °C → trip @ 65.47 ms / 163.8 °C (cycle 0) → current_interrupted @ 65.47 ms (cycle 0) → reset @ 81.75 ms / 149.2 °C (cycle 0) → current_reapplied @ 81.75 ms (cycle 0) → trip @ 98.87 ms / 163.8 °C (cycle 1) → current_interrupted @ 98.87 ms (cycle 1) → released @ 104.12 ms / 158.8 °C

## Limits and what is still needed

- **Model extrapolation above 125 °C.** Every sampled temperature above DR-004's characterized 125 °C axis — most of each trajectory — runs the pinned BSIM models in extrapolation, the same caveat the thermal staircase records carry. The fault-state trip and reset temperatures and the clamp dissipation above 125 °C are not confirmed against silicon.
- **Heat capacity and sensor coupling are assumptions.** The time axis scales linearly with the assumed 0.4 mJ/K (the 10× case shows it); whether the die trips at all depends only on θ_JA, Ta and the measured P(T). The single-temperature model has the sensor track the pass device; a sensor that runs cooler than the pass device trips later, at a higher pass temperature, so each peak pass temperature here is a lower bound.
- **Pre-fault state.** The LDO regulates the 36 Ω load itself before the short (the fault switch is open, 1 TΩ), so XM_PASS delivers the load current at the fault edge, and the die is taken to be at the ambient when the short lands (first-trip times start from Ta, not from a load-heated die). A die pre-heated by the rated-load dissipation would start about 8 K warmer at 90 °C/W.
- **Zero-order hold.** The die temperature is constant within each segment; the electrical state is settled before it is read (span witnesses in every point record).
- **Measured high-temperature device and assembly data still needed** to bound the fault temperature and the restart margin: (1) the pass-device current–temperature characteristic under the clamp from 125 °C to the trip region on real silicon — the DR-008(B) extrapolation and this campaign both extend the BSIM models there; (2) the thermal-shutdown trip and reset temperatures under current limiting, with local comparator offset samples (paired trip/reset differences); (3) the assembly's transient thermal impedance (θ_JA(t), the die/package time constant) and the pass-to-sensor thermal coupling of the real die; (4) the output recovery time after a thermal trip at the rated load over temperature.
- **Links**: #805 and PR #810 (DR-008 sustained-short estimate: ≈148.24 °C predicted at 85 °C / 90 °C/W from the November ss/3.63 V short-current record), #908 (the imposed-temperature output-restart campaign), the light-load staircase record `sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner` quoted above, and the 2 ms imposed-temperature short `sim/current-limit/records/20261122-220637-f1d875fa`.

- **Timestamp**: 2026-12-04T05:37:14+00:00
- Written by `sim/current-limit/self_heating_short.py`. Append-only: never edit this file — a correction is a new record directory (see sim/README.md).

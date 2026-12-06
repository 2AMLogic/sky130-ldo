## Self-heating held short: pass-current cycling and VOUT recovery (#909)

Coupled electro-thermal evidence for the sustained-short finding of #805 / PR
#810 (DR-008(B)): the pass current observed through heating, interruption,
cooling and reapplication with the output short held under conditions that reach
shutdown, and VOUT recovery after the fault is removed. Neither the 2 ms short
of `sim/current-limit` (imposed device temperature) nor the light-load staircase
of `sim/thermal` (imposed temperature, ≈1 mA) feeds the dissipation back into
the sensor temperature; this campaign does. Dated evidence lives under
`sim/current-limit/diagnostics/<record-id>/` (append-only): per-point records
in `points/`, every `klt sim` request and response, `result.json`, the aligned
traces `trace_<process>_<case>.csv` (one time axis for EN, pass and sensor
temperature, pass dissipation and current, `TS_CMP`, VOUT and the fault state)
and the human-readable `record.md`.

The current campaign covers `ss` at 3.63 V, started with the LDO regulating the 36 Ω load and the fault switch open until 1.0 ms (the preceding drain-probe record started from a 1.8 V forcing source that supplied the load, so it is superseded for the pre-fault state). The earlier
five-corner campaign measured total input current and its claims about
pass-device interruption and cycling are withdrawn. [Record](../current-limit/diagnostics/20261204-053239-9f2d242f-self-heating-short-regulated-start/record.md) · [Superseded drain-probe record](../current-limit/diagnostics/20261203-233419-287672ba-self-heating-short-drain-probe/record.md) · [Correction to the earlier record](../current-limit/diagnostics/20261203-201654-36a632c4-self-heating-short/README.md)

**Why a seeded staircase and not one transient.** ngspice has no time-varying
`TEMP` (`alter dtemp` and `set temp` do not reach a running transient — measured
on ngspice-47 while building this), so the coupling is a staircase of
independent `tran … uic` segments, each at one fixed temperature on the
current-limit bench's own fixture (`tb_current_limit.sch`: the production DUT,
`C_OUT` 1 µF + 10 mΩ, the 36 Ω rated load, the VFORCE/RFORCE switchable
short). The heating grid consists of independent solves from the ambient
start point. The cooling grid consists of independent solves from the same
tripped-edge point. Rising bisections use the latest conducting bracket
endpoint. Falling bisections use the latest tripped endpoint. Each point names
its seed in `seed_point`, and klt supplies the measured end voltages through
`options.nodeset`. Thermal integration follows collection of the branch curves.

| Segment | Stimulus (the bench's cards, rewritten per kind) | Seed | Read |
|---|---|---|---|
| `start` | EN edge at 100 µs, the LDO regulating the 36 Ω load with the fault switch open (1 TΩ); the switch closes at 1.0 ms (1 µs edge) behind `RFORCE` 1 mΩ (1 µΩ on) | none (cold start at Ta) | pre-fault window 0.9–1.0 ms; settled clamp 1.2–1.3 ms |
| `hold` | EN flat high, VFORCE 0 V, `RFORCE` 1 mΩ (short held) | selected heating or cooling seed | settled window 200–300 µs of a 300 µs segment |
| `release` | EN flat high, `RFORCE` 1e12 (fault removed at t = 0) | selected held-short state, or the tripped-release seed for the released cooling grid | VOUT throughout 0.5–1.0 ms, plus instants |

Per corner: `start`, a heating grid (2 °C steps from Ta to 179 °C) under the
held short, bisection of the rising trip to 0.5 °C, a cooling grid (1 °C steps
over 25 °C) seeded from the tripped edge, bisection of the falling comparator reset
and measurement of the pass current there, then the `release` segments the cases call for and a
released cooling grid sharing the tripped-release seed (1 °C steps) showing where the output
comes back once the fault is gone.

**Thermal model.** One node: `C_th·dT/dt = P_pass(T) − (T − Ta)/θ_JA`, with
`P_pass` the voltage drop VIN−VOUT times the drain current measured by a
0 V source in series with XM_PASS. This model includes only pass-device heat.
The driver averages the instantaneous product over each segment's settled
window. It linearly interpolates power, current, comparator voltage and VOUT
between measured temperatures on the active branch. The trip and reset events
retain the voltages measured at their bracket endpoints. The time axis
follows the measured `P(T)`; the die temperature is held within a segment
(zero-order hold — the electrical state settles inside 300 µs, >100× faster
than the shortest thermal time constant, 36 ms).

| Parameter | Value | Kind |
|---|---|---|
| Ambient | 85 °C | ASSUMED: DR-008(B)'s illustrative value; no ambient is ratified |
| θ_JA, reference | 90 °C/W | ASSEMBLY: DR-008(B)'s illustrative value |
| θ_JA, trip case | 200 °C/W | ASSEMBLY: a small package that meets DR-008(A) at 85 °C and exceeds (B) |
| Heat capacity | 0.4 mJ/K (τ = θ·C: 36 / 80 ms) | ASSUMED: a 1 mm² × 250 µm silicon die is 0.41 mJ/K; a 10× sensitivity is re-integrated |
| Sensor coupling | one temperature: the sensor tracks the pass device | ASSUMED: a cooler sensor trips later, at a higher pass temperature, so each peak pass temperature is a lower bound |

**Grading, stated before the run.** Trip = `TS_CMP < VIN/2` (the staircase
predicate) on the window average; interruption = settled pass current below 10 %
of the untripped clamp current at that temperature, reapplication = above 90 %
of it. The reference current is interpolated on the heating branch. At the
tripped edge it uses the last conducting sample, within the 0.5 °C crossing
bracket. Reapplication uses the measured cooling-side reset current against
that independent reference. An unreachable thermal target ends the trajectory
at its last reached state. VOUT after release must stay inside the ratified 1.764–1.836 V **throughout**
0.5–1.0 ms at the 36 Ω load; a powered equilibrium is identified as the
heat-balance point `P(T) = (T − Ta)/θ_JA` of the measured curve, settled to
within 0.25 °C. If a sweep ends without a crossing, the trace follows the
measured branch to equilibrium or the last supported temperature. Recovery
is measured by releasing from that state. Each case reports its cycling
outcome and its release-window grade separately.

```bash
python3 sim/current-limit/self_heating_short.py                      # all five corners, batch fleet
python3 sim/current-limit/self_heating_short.py --resume sim/current-limit/diagnostics/<record>
python3 sim/current-limit/self_heating_short.py --backend local --processes ss   # ONE corner only
```

New runs store the backend and requested corners in `campaign.json` before
the first simulation. Only batch campaigns support resume. An explicit
`--processes` on resume must contain the original corners. Resume and
publication check every retained point's remote job ID against the campaign
backend. For older records, a first-round batch response also identifies
the original corners and can establish the backend before any job succeeds.
Before planning another batch round or publishing a result, the driver checks
the archived SPICE deck and simulation request for each retained point against
the current stimulus, analysis, measurement cards and seed. Batch response job
IDs identify the executed round when request names repeat. Each batch point's
executed worker stamp must identify the open_pdks commit pinned in
`sim/pdk.json`. Start a new campaign if a request or stamp is missing or
incompatible, if the worker reports a mismatch with the submitter, or if the
record contains mixed or unknown backends.

Incomplete attempts write their JSON, Markdown and CSVs under `incomplete/`.
Completing a batch resume publishes the final artifacts in the record root,
with `result.json` marking completion once all planned measurements are
present. A measured failure or an inconclusive crossing remains visible in a
complete record. A missing solver point keeps the record open for retry.
The append-only failure log retains
earlier attempts. A local solver or measurement diagnostic stops the run.

The fleet runner image and the host client can sit on different klt minors;
klt refuses that skew before simulating (`batch_runner_version_mismatch`) and
the sanctioned route is a throwaway pinned client, e.g.
`--klt "uvx --from klayout-tools==0.9.* klt"` (host rules).

**Limits, stated.**
- Every sampled temperature above DR-004's characterized 125 °C axis runs the
  BSIM models in extrapolation (the staircase records' caveat); the fault-state
  crossings and the clamp dissipation there are not confirmed against silicon.
- Heat capacity and sensor coupling are assumptions (above). Whether the die
  trips at all depends only on θ_JA, Ta and the measured `P(T)`.
- The pre-fault state is the LDO regulating the 36 Ω load (about 50 mA through XM_PASS).
  The thermal initial condition for the first-trip time is the ambient (85 °C), not a
  load-heated die.
- Device mismatch is not swept (five global corners); the clamp window remains
  "TBD over PVT" in the ratified Current-limit row, which this campaign does not
  grade.

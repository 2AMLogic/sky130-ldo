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

**Why a seeded staircase and not one transient.** ngspice has no time-varying
`TEMP` (`alter dtemp` and `set temp` do not reach a running transient — measured
on ngspice-47 while building this), so the coupling is a staircase of
independent `tran … uic` segments, each at one fixed temperature on the
current-limit bench's own fixture (`tb_current_limit.sch`: the production DUT,
`C_OUT` 1 µF + 10 mΩ, the 36 Ω rated load, the VFORCE/RFORCE switchable
short). Each segment is seeded, through klt's `options.nodeset`, with the
settled END state (29 node voltages) of the segment before it **on the same
comparator branch**: under `uic` the `.nodeset` card is the initial node state
of every device, which is what preserves the regenerative comparator's state as
the die heats and cools. (A capacitor `ic=` does not: it charges only the
capacitor, leaving the MOSFET junctions at their zero state, so the block
restarts — measured on the real bench.) The seed is the initial-condition
contract's shape (#178/#189/#647): a measured realizable state, never a guess.

| Segment | Stimulus (the bench's cards, rewritten per kind) | Seed | Read |
|---|---|---|---|
| `start` | as drawn: EN edge at 100 µs, VOUT at the 1.8 V forcing level, VFORCE 1.8 V → 0 at 1.0 ms (1 µs edge), `RFORCE` 1 mΩ | none (cold start at Ta) | pre-fault window 0.9–1.0 ms; settled clamp 1.2–1.3 ms |
| `hold` | EN flat high, VFORCE 0 V, `RFORCE` 1 mΩ (short held) | previous end state, same branch | settled window 200–300 µs of a 300 µs segment |
| `release` | EN flat high, `RFORCE` 1e12 (fault removed at t = 0) | previous end state | VOUT throughout 0.5–1.0 ms, plus instants |

Per corner: `start`, a heating grid (2 °C steps from Ta to 179 °C) under the
held short, bisection of the rising trip to 0.5 °C, a cooling grid (1 °C steps
over 25 °C) seeded from the tripped edge, bisection of the falling reset (the
current reapplication), then the `release` segments the cases call for and a
released-but-still-tripped cooling chain (1 °C steps) showing where the output
comes back once the fault is gone.

**Thermal model.** One node: `C_th·dT/dt = P_pass(T) − (T − Ta)/θ_JA`, with
`P_pass` the pass voltage drop times the delivered current (`i(vvin)`, the
current-limit record's convention), measured over each segment's settled
window and piecewise-linear between the sampled temperatures. The time axis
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
of it; VOUT after release inside the ratified 1.764–1.836 V **throughout**
0.5–1.0 ms at the 36 Ω load; a powered equilibrium is identified as the
heat-balance point `P(T) = (T − Ta)/θ_JA` of the measured curve, settled to
within 0.25 °C. A failed recovery is recorded as the measured result.

```bash
python3 sim/current-limit/self_heating_short.py                      # all five corners, batch fleet
python3 sim/current-limit/self_heating_short.py --resume sim/current-limit/diagnostics/<record>
python3 sim/current-limit/self_heating_short.py --backend local --processes ss   # ONE corner only
```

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
- The pre-fault state is the bench's own: the forcing source holds VOUT at
  1.8 V, so the LDO enters the fault delivering only its small share and the
  die is at the ambient when the short lands.
- Device mismatch is not swept (five global corners); the clamp window remains
  "TBD over PVT" in the ratified Current-limit row, which this campaign does not
  grade.

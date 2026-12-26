# Seed attribution for the four #1050 corners

Record [20261226-102236-2fae481c7](../../records/20261226-102236-2fae481c7.md)
failed four corners on the #171 solver-diagnostic gate. Each raised
`Warning: Dynamic gmin stepping failed`; true gmin stepping then completed and
no bound was exceeded. #1050 asks whether the #1034 five-clamp card causes
them. It does at three corners. The fourth, `fs_-40c_2.97v`, fails at `op3`
with and without the card and is worse without it. A wider card clears all
four and the other 41: every solve in the 45-corner re-run is either plain
Newton or a dynamic gmin stepping that completes, which the gate does not
flag. No measurement moved by more than 0.17 pA.

## Controls on the record's own netlists

From the repository root, run
`python3 sim/enable-shutdown/diagnostics/issue-1050/controls.py`. It fetches
the record's three request netlists and seven engine logs from the artifact
store, checks each against the manifest's SHA-256 digests, and runs every
corner four ways with ngspice-47 on the pinned PDK (sky130A `f6eeac7d`): the
record's card, which must reproduce the stored log byte for byte; no card;
the current card; and the current card with the wrong seed `v(VOUT)=1.8`. The step column reads the `klt_step_begin` index (0-3).
`clean` is plain Newton, `dyn` a dynamic gmin stepping that completed, and
`dyn failed` one that did not (true gmin stepping then completed).

| Corner | Card | `tran1` | `op1` | `op2` | `op3` | Gate |
|---|---|---|---|---|---|---|
| `tt_27c_2.97v` | record | dyn failed | dyn failed | clean | clean | FAIL |
| | none | dyn | dyn | dyn | dyn | clear |
| | current | clean | clean | clean | clean | clear |
| `ss_27c_3.30v` | record | dyn failed | dyn failed | clean | clean | FAIL |
| | none | dyn | dyn | dyn | dyn | clear |
| | current | clean | clean | clean | clean | clear |
| `ff_125c_2.97v` | record | dyn | dyn | dyn | dyn failed | FAIL |
| | none | clean | clean | dyn | clean | clear |
| | current | clean | clean | clean | clean | clear |
| `fs_-40c_2.97v` | record | dyn | dyn | dyn | dyn failed | FAIL |
| | none | `out of range for ^`, dyn | `out of range for ^`, dyn | dyn | dyn failed | FAIL |
| | current | clean | clean | clean | clean | clear |

**Attribution.**

- `tt_27c_2.97v`, `ss_27c_3.30v`, `ff_125c_2.97v`: caused by the seed. With no
  card the gate is clear at all four steps. The record's card removed the
  homotopy from some solves and made it fail at others, so it moved the
  diagnostics rather than only removing them.
- `fs_-40c_2.97v`: not caused by the seed. `op3` fails the same way with and
  without the card, and without it `tran1` and `op1` also raise
  `out of range for ^`. The #1034 card was a net improvement here.

The three clean controls (`tt_27c_3.30v`, `ss_-40c_2.97v`, `ff_125c_3.63v`)
pass the gate under all four cards.

## Why the disabled state is hard for Newton

At EN = 0 the M_ENP clamp family holds `EA_OUT`, `BIASP`, `CL_CMP`, `TS_CMP`
and `PB` at VIN, which is what the #1034 card seeds. The rest of the
amplifier is connected only through off transistors: the switched-off
pseudo-grounds `AMP_ENN` and `BIAS_ENN`, and the sense taps `CL_SNS`,
`RC_TAIL`, `TS_SNS`, `TS_MID` and `TS_REF`. Their currents are near 1e-12 A,
set by ngspice's gmin against subthreshold leakage, so the Jacobian is nearly
singular in those rows and a Newton step there is noise. At tt / 27 °C their
solutions sit at fixed fractions of the supply (`CL_SNS` = 0.6672 · VIN,
`TS_REF` = VIN / 2), which no divider in the schematic produces. A start far
from those values sends the iterate into voltages where the poly-resistor
body model overflows, and the solver falls back to gmin stepping.

The TT / 27 °C disabled operating point at the three supplies is the source
of the card's values. Each node was fitted to `a * vsup + b`; the largest
residual over the three supplies is 2 mV. The internal nodes are the same at
all three DC points to six digits at tt (the output is free, grounded and
held at 1.8 V).

| Node | Card value | Measured at 2.97 / 3.30 / 3.63 V |
|---|---|---|
| `NB`, `EA_CZ`, `ENB`, `RC_A`, `RC_B` | `{vsup}` | at VIN |
| `SS` | `0` | 4e-9 V |
| `AMP_ENN` | `{0.8121*vsup-0.4375}` | 1.9745 / 2.2409 / 2.5105 V |
| `BIAS_ENN` | `{0.8229*vsup-0.2708}` | 2.1732 / 2.4433 / 2.7163 V |
| `CL_SNS` | `{0.6672*vsup}` | 1.9839 / 2.2040 / 2.4242 V |
| `RC_TAIL` | `{0.8122*vsup-0.4395}` | 1.9729 / 2.2393 / 2.5090 V |
| `TS_SNS` | `{0.2912*vsup+0.0472}` | 0.9122 / 1.0085 / 1.1044 V |
| `TS_MID` | `{0.2087*vsup-0.0519}` | 0.5681 / 0.6367 / 0.7058 V |
| `TS_REF` | `{vsup/2}` | 1.4851 / 1.6501 / 1.8151 V |

Three groups stay unseeded, for the reason the contract gives at "Seed only
the branch-defining nodes":

- `VOUT`, `FB`, `N_FBB` follow the forcing branch (free, 0 V, 1.8 V), so no
  single value is right for all four solves.
- `EA_TAIL`, `EA_D1`, `EA_D2` move with `FB` at 125 °C: at ff / 125 °C /
  3.30 V, `EA_TAIL` is 0.964 V with the output free and 1.783 V with it held
  at 1.8 V.

Each group of added nodes was also removed alone at the four probe corners
(`tt_27c_2.97v`, `ss_27c_3.30v`, `ff_125c_2.97v`, `fs_-40c_2.97v`). The gate
stayed clear every time, so no single group is individually necessary there
and the card keeps all of them for margin over the full matrix. Adding the
error-amplifier trio instead turned the `ff_125c_2.97v` `tran1` and `op1`
solves from plain Newton into a completing homotopy, the second reason it
stays out. The values above are TT values; at 125 °C several of the real
nodes sit 1-2 V away from them, and the solves are plain Newton anyway,
because leakage currents there are large enough to define the nodes.

## Release controls

The card is a starting guess, not a forced result. At all seven corners the
current card passes the eight bounds, and its measurements match the
record's: every operating-point row within 1 pA and 1 µV, the largest change
anywhere 0.17 pA. The only change above 1 µV is `vout_pre_disable_v` at
`fs_-40c_2.97v`, by 2 µV, because the transient starts from a different
initial state; ngspice's own voltage tolerance at that node is
`vntol + reltol * 1.81 V`, about 1.8 mV.

With the wrong seed `v(VOUT)=1.8` appended, every solve at the seven corners
is plain Newton and the eight measurements match the current card's to
within 0.0114 pA and 0 µV. The free-output solves (`tran1`'s initial point
and `op1`) release to `vout_disabled_static_v` = 0.4960 mV at tt / 27 °C /
2.97 V under the current card, the wrong seed and no card alike. With no
card the measurements also match the current card's, within 0.163 pA and
the same 2 µV transient drift.

## Fleet matrix

Record [20261226-145358-33c32880](../../records/20261226-145358-33c32880.md)
re-runs the 45-corner matrix with this card: 45/45 corners PASS and no
stored log carries a `SOLVER_DIAGNOSTIC_MARKERS` line. The four corners
above are plain Newton at every step. Of the other 41, 38 are plain Newton
too; `fs_125c_2.97v` (every step), `fs_125c_3.30v` and `tt_125c_3.30v`
(`tran1` and `op1`) reach their operating point through a dynamic gmin
stepping that completes. `sim/README.md` → "Enable/shutdown on the batch
backend" carries the record's numbers.

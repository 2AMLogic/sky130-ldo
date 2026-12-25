# DR-008: Thermal row — what the 12/15 FAIL is (and is not), and the θJA integration constraint the block imposes on its package

- **Status**: proposed — not self-ratifying. It changes no number in
  `spec/target-spec.md`; it records an assumption the ratified Thermal row
  delegates, so its ratification is an operator decision (PR approval, per the
  ratification-via-PR standing policy cited in DR-005's header)
  *Amendment (2026-11-22, #301; additive — the clause above is superseded for this
  record only):* under the #301 operator ruling of 2026-10-19 (option 2), #132's merge
  was **not** this record's ratifying act (see "Ratification path" below). The
  operator decision the clause above names is therefore still owed: DR-008 is
  **unratified** until a fresh ratification PR is reviewed and released under the
  standing process and merged. Read "operator approval of the PR that lands it" in
  the Status notes as naming that fresh PR, not #132. This amendment changes no
  decision text, target value or status word.
- **Ratification path**: fresh ratification required — operator ruling on
  #301, 2026-10-19 (option 2). The historical merge of #132 (`51a2a9f`) is cited
  for context only and is not accepted as this record's ratifying event; the
  record stays `proposed` until a fresh ratification PR is reviewed and released
  under the standing process (2AMLogic/2am#357, #372) and merged. This note
  changes no decision text or target value.
- **Date**: 2026-09-23
- **Author**: Builder agent (drafted per #120)
- **Ratifies against / input to**: #120; #114 (gap-to-T1 tracker, Thermal row)
- **Supersedes**: none. DR-005's Context-section figure (θJA ≤ 149 °C/W) is
  *refreshed*, not superseded — see Consequences

## Context

`spec/target-spec.md`'s Thermal row (ratified by DR-006 / #1) reads:
*continuous worst-case dissipation set by Vin_max × I_load; short-circuit
ceiling set by the current limit; specified to Tj ≤ 125 °C (rated-operation
ceiling); θJA delegated to package/integration*. Its Notes column adds the
DR-005 fault-only thermal-shutdown backstop (150 °C nominal trip / 135 °C
nominal reset, auto-restart).

`measurements/characterization.md` reports that row as **FAIL, 12/15**,
citing `sim/thermal` record
[`20260825-104426-933dfdd`](../../sim/thermal/records/20260825-104426-933dfdd.md).
Issue #120 asked, before treating that as a design defect: which θJA do the
failing corners assume, and is it stated anywhere ratified; are the failures
at short-circuit or continuous rated load; and is `Tj ≤ 125 °C` evaluated
against the right ambient.

### Finding 1 — the three failing corners, and what they failed on

From the record itself (not re-derived):

| Corner | `trip_temp_c` (bound ≥ 125 °C) | `reset_temp_c` | `hysteresis_c` (bound ≥ 0) | Failing bound |
|---|---|---|---|---|
| `tt_27c_3.63v` | 147.0 °C — PASS | 149.0 °C | −2.0 °C | `hysteresis_c` only |
| `ss_27c_2.97v` | 150.6 °C — PASS | 153.0 °C | −2.4 °C | `hysteresis_c` only |
| `ff_27c_3.63v` | 153.0 °C — PASS | 161.0 °C | −8.0 °C | `hysteresis_c` only |

`trip_temp_c` passes the bench's own `min: 125` bound at **all 15** corners
(lowest: 138.8 °C at `sf_27c_3.63v`, 13.8 °C above the rated ceiling). The
"27c" in each corner ID is a manifest placeholder — the bench sweeps `TEMP`
itself from 80 °C to 180 °C and back (`sim/thermal/experiment.json`). All
three FAILs are the known DR-005 auto-restart hysteresis defect root-caused
in #77 and re-confirmed on the re-sized circuit in #91 (DR-005's `#77`
addendum and `#91` append: a marginal regenerative loop gain in the
`M_TSHYS`/`M_TSHYSB` current-injection path, needing a
Schmitt/latch-style redesign, not a sizing knob).

**The hysteresis defect is wider than the three flagged corners.** The
other 12 corners "pass" `hysteresis_c` only because the bench's bound is
`≥ 0`: every one of them measures **exactly 0.0 °C**, against DR-005's
15 °C nominal target. No corner shows resolvable positive hysteresis. And
per `experiment.json`'s own `hysteresis_c` note, a value within ±2 °C of
zero reads as "no resolvable hysteresis at this grid step", not as a
confidently-signed inversion. So −2.0 °C (`tt_27c_3.63v`) and −2.4 °C
(`ss_27c_2.97v`) sit at or just past the 2 °C grid, and only
`ff_27c_3.63v` (−8.0 °C) is an unambiguous inversion. The accurate reading
is therefore that the auto-restart hysteresis is **absent at all 15
corners**, inverted outright at one. It is not "3 inverted corners and 12
working". #131's acceptance bar (> 0 with margin beyond the 2 °C grid at
all 15 corners) already covers this.

**The trip point is also short of DR-005's guard band under its
worst-corner reading.** DR-005's #69 append argues that the 25 °C guard band
above 125 °C must hold at the **worst** corner, which puts the trip-window
floor at ≥ 150 °C. In this record **6 of 15 corners trip below 150 °C**:
`tt_27c_3.63v` 147.0, `ss_27c_3.30v` 144.8, `ss_27c_3.63v` 138.9,
`sf_27c_2.97v` 149.0, `sf_27c_3.30v` 144.5 and `sf_27c_3.63v` 138.8 °C. The
bench does not flag this because its bound is the rated ceiling (125 °C),
not the guard band. Which reading of the guard band binds (worst-corner or
nominal-only) is still owed a ruling by #1, per that append; this record
does not make it. Like the hysteresis defect, this shortfall is a
junction-temperature property of the trip comparator measured directly on
the Tj axis. It is unrelated to θJA.

### Finding 2 — the bench assumes no θJA, no ambient, and no dissipation

- **No θJA.** `sim/thermal/testbench/tb_thermal_trip.sch` contains no
  thermal network, and ngspice's MOS models here have no self-heating. The
  swept `TEMP` is applied uniformly to every device: it *is* the junction
  temperature. There is no θJA value in the bench, the experiment manifest,
  or the record to be stated or mis-stated.
- **Neither short-circuit nor continuous rated load.** The bench's load is
  `RLOAD = 1.8 kΩ` (≈1 mA at the regulated output), a light-load functional
  probe of the shutdown comparator; the load does not set the temperature,
  the sweep does.
- **Ambient is never modelled, anywhere in `sim/`.** Every PVT bench's
  temperature axis (DR-004's `{−40, 27, 125} °C`) is likewise a uniform
  device temperature, i.e. Tj. The ratified row is specified in Tj, so
  evaluating it at the 125 °C corner is the right axis; ambient only enters
  through θJA, which the row delegates.

**Conclusion.** The 12/15 FAIL is not a θJA, ambient, or dissipation
finding. It is a real design defect in the DR-005 thermal-shutdown backstop
the row's Notes column carries: the auto-restart hysteresis is absent at
all 15 corners (0.0 °C at 12, within the ±2 °C grid at two, inverted at
`ff_27c_3.63v`), and the bench's `≥ 0` bound flags only three of them. The
backstop's trip point is also below DR-005's 150 °C worst-corner guard-band
floor at 6 of 15 corners (lowest 138.8 °C), pending #1's ruling on whether
that reading binds. Both are Tj-axis properties of the backstop. Neither is
a matter of an unstated θJA assumption. The FAIL verdict stands unchanged;
this record does not relax or reinterpret it.

What *is* true is #120's underlying observation: the θJA the row delegates
has never been written down as an explicit constraint derived from this
repo's own PVT evidence. DR-005's Context derived one number (θJA ≤
149 °C/W) from a single `tt`/27 °C screening point on an earlier circuit
revision, and nothing else in `spec/` states it. The Decision below records
it from the current `sim/` evidence.

## Decision

Record, as **the integration constraint this block imposes on its package**
(the row's delegated θJA, made explicit, not a new spec number), the two
limits below. `Ta` is the integrator's maximum ambient, which this block
does not own and this record does not choose. Evidence is from the current
records, PDK `sky130A` @ open_pdks `c6d73a35f524070e85faff4a6a9eef49553ebc2b`
(the `sim/pdk.json` pin).

**(A) Binding: continuous rated operation must hold `Tj ≤ 125 °C`.**

```
P_rated = (Vin_max − Vout_min) · I_load,max + Vin_max · I_q
        = (3.63 V − 1.764 V) · 50 mA + 3.63 V · 29.0 µA
        = 93.3 mW + 0.1 mW  ≈ 93.4 mW

θJA ≤ (125 °C − Ta) / 93.4 mW
```

Sources: `Vin_max` (Input row), `Vout_min = 1.8 V − 2 %` (Output row, the
worst case for pass-device drop), `I_load,max` (Load row), `I_q` = 29.0 µA,
the largest full-load bias draw at any of the 35 regulating corners of `sim/iq` record
[`20260910-034648-6c0436d`](../../sim/iq/records/20260910-034648-6c0436d.md)
(`ff_27c_3.63v`). That record's other 10 corners converged to non-regulating
DC solutions (Vout 2.7–3.4 V, mA-level supply current). Those are an Iq/DC
operating-point defect tracked under the Iq row, not a rated-operation
dissipation figure, so they are excluded here and not averaged in. The Iq
term is about 0.1 % of `P_rated`. Even a 10× larger bias draw would not move
the bound materially.

**(B) Informational: a sustained `Vout = 0` short at `Vin_max`.**
This is not bound by the 125 °C rated ceiling, because a short is a fault
and the DR-005 backstop covers it. It is recorded so that an integrator can
choose whether a short is held below the backstop's trip:

```
P_sc(Tj) = Vin_max · I_short(Tj)
θJA ≤ (125 °C − Ta) / P_sc(125 °C) = (125 °C − Ta) / 741 mW
```

`I_short` is the `ishort_sustained_ma` measurement of `sim/current-limit`
record
[`20260825-105322-933dfdd`](../../sim/current-limit/records/20260825-105322-933dfdd.md)
(45/45 PASS). At every process corner it falls monotonically with
temperature (e.g. `ss`: 236.0 → 221.5 → 204.1 mA at −40/27/125 °C, 3.63 V).
Because of that, holding `Tj ≤ 125 °C` under a short is governed by the
current at `Tj = 125 °C`. The worst process there is `ss` at 204.1 mA, which
gives 741 mW. The peak instantaneous short dissipation, into a cold die at
`ss`/−40 °C, is 3.63 V × 236.0 mA = 857 mW.

Illustrative values only. These are not ratified ambients: this block has
no ambient spec, and choosing one is the integrator's decision.

| `Ta` | (A) θJA ≤ (binding) | (B) θJA ≤ (short held below 125 °C) |
|---|---|---|
| 25 °C | 1071 °C/W | 135 °C/W |
| 85 °C | 428 °C/W | 54 °C/W |

If a package exceeds (B) but meets (A), the block is within its row: a
sustained short then drives Tj past 125 °C until the DR-005 backstop trips
(≥ 138.8 °C measured, model extrapolation beyond DR-004's axis) and
auto-restarts. The behaviour of that cycle is exactly what the open
`hysteresis_c` FAIL leaves unverified.

## Alternatives considered

- **Treat the 12/15 FAIL as a θJA-assumption artifact and add a θJA to the
  thermal bench.** Rejected. The bench has no θJA to correct, and the failing
  bound (`hysteresis_c ≥ 0`) does not depend on one. Adding a self-heating
  network would change what the bench measures, which is the shutdown
  comparator's trip/reset over Tj. It would not turn a negative hysteresis
  positive. Doing it to move the verdict would be the "relax a spec line to
  make a result pass" that CLAUDE.md forbids.
- **Close the gap by fixing the hysteresis in this issue.** Deferred, not
  rejected. #77 and #91 each spent a screening cycle on it and concluded it
  needs a regenerative latch/Schmitt redesign of the trip-comparator cluster,
  not another linear sizing knob. That is a full circuit-design cycle,
  outside #120's investigative scope. It is carried by **#131**, filed
  fresh as #91 instructed rather than inheriting an old issue number.
- **Set a ratified maximum ambient (e.g. 85 °C) and a single θJA number.**
  Rejected for this record. The row explicitly delegates θJA to
  package/integration, and there is no ratified ambient to derive a single
  number from. Inventing one would be the invented settled number CLAUDE.md
  forbids. The inequality in `Ta` is the constraint the block actually
  imposes; the table above is labelled illustrative.
- **Use the short-circuit bound (B) as the binding constraint.** Rejected.
  The row separates the continuous rated case (bounded by `Tj ≤ 125 °C`)
  from the short-circuit ceiling ("set by the current limit"), and DR-005
  places short-circuit protection above 125 °C with the backstop. Making (B)
  binding would add a requirement the ratified row does not state.
- **Port parity: take gf180-ldo's θJA figure.** Not applicable. DR-005's
  Context already records that `2AMLogic/gf180-ldo`'s ratified Thermal row
  (DR-0004, item A10) also delegates θJA to package/integration and states
  no θJA number, so there is none to align with. This record keeps the same
  structural choice (delegate, but state the constraint).

## Consequences

- **Answers #120's three questions.** (1) The failing corners assume no θJA;
  none exists in the bench, and none was needed for the failing bound.
  (2) They are neither short-circuit nor rated-load corners: a ≈1 mA
  functional sweep of the shutdown comparator. (3) Tj is evaluated directly
  (uniform device temperature); no bench models ambient, which is correct
  for a Tj-specified row.
- **The Thermal row's FAIL verdict is unchanged.** It is a design defect in
  the DR-005 backstop's auto-restart hysteresis, carried forward to #131. `measurements/characterization.md` now names the
  failing measurement (`hysteresis_c` at 3 corners) per row, so the verdict
  cannot be misread as a θJA question again. (The trip guard-band shortfall
  in Finding 1 is a Tj-axis concern the bench's bounds do not flag; it rests
  on #1's ruling on DR-005's #69 append.) The generator extracts this
  from the record's own per-measurement `pass` flags.
- **Records the delegated θJA constraint explicitly**, as inequalities (A)
  and (B) in the integrator's ambient. This refreshes DR-005's Context-section
  figure: 149 °C/W at 25 °C came from 673 mW, a `tt`/27 °C screening point on
  an earlier circuit revision. The worst-PVT short-circuit equivalent is now
  135 °C/W at 25 °C (741 mW at `ss`/125 °C). DR-005 is not edited. Its figure
  motivated the backstop and remains a correct statement of what it
  measured.
- **Hands to integration, unresolved**: the ambient, and so the actual θJA
  number. An integrator that also wants shorts held below the backstop's
  trip must meet (B), which is about 8× tighter than (A).
- **Hands to design, unresolved**: the hysteresis redesign (#131). Also: (A)'s rated-load term and (B)'s short-current term must be
  re-derived from fresh records if the pass device, output tolerance, or
  current limit changes. This record cites specific record IDs so that a
  stale input is detectable.

## Status notes

`proposed`. The record changes no ratified number; the Thermal row's target
text is unchanged, and its Notes column gains only a cross-reference to this
record. It becomes `ratified` on operator approval of the PR that lands it —
under the #301 ruling, a **fresh** ratification PR reviewed and released under
the standing process, not the already-merged #132 (see the "Ratification path"
bullet and the 2026-11-22 amendment in the Status line).
If a later ruling sets a ratified ambient, or moves θJA ownership into this
block, a superseding record replaces this one. This record is not edited.

---

## Append (2026-11-26, issue #805): restart-evidence reconciliation for the fresh ratification review

The 2026-08-25 FAIL and Finding 1 describe the historical DUT. DR-005's
nominal targets are 150 °C trip, 135 °C reset and a 15 °C interval.
Issue #805 brings the integrated comparator evidence to the fresh EE and
market review under #301. The integrated staircase figures were checked
at `aa5d06ff` (2026-11-26) and `e64fc01e` (2026-11-25).
The 2026-12-03 reconciliation identifies the staircase load, updates
Decision (A)'s rated-power calculation and supersedes Decision (B)'s
prediction that exceeding the short-circuit bound will trigger shutdown
and automatic restart.
The December 4 update compares the November comparator grade with the
two-load output record on the current PDK and records the remaining
qualification gaps for ratification.

### What the market escalation actually measured (historical DUT and method)

The 2026-11-22 market-key reviews on #735 ([comparison][mk1], [formal
escalation][mk2] — both verdict `escalate`, both rating the shutdown/restart
row `uncompetitive` and recommending operator review at ratification) are
reviews of **this record's own Finding 1**, i.e. of the **historical DUT and
method**: the pre-#230 comparator (the #29 5T-OTA with linear
current-injection hysteresis `M_TSHYS`/`M_TSHYSB`, whose marginal
regenerative loop gain #77 root-caused and #91 re-confirmed), measured by a
single continuous ngspice **DC `.dc temp` continuation** — ascending then
descending in one session, 2 °C grid — in record
[`20260825-104426-933dfdd`](../../sim/thermal/records/20260825-104426-933dfdd.md):
hysteresis 0.0 °C at 12 corners, −2.0/−2.4 °C at two more (at/just past the
2 °C grid), −8.0 °C at `ff_27c_3.63v`. Those recommendations are not
withdrawn here; the failure they ask to keep visible is preserved verbatim
above.

[mk1]: https://github.com/2AMLogic/sky130-ldo/pull/735#issuecomment-7077566952
[mk2]: https://github.com/2AMLogic/sky130-ldo/pull/735#issuecomment-7077768812

The August run had solver diagnostics at 14 of 15 corners. The #178
rerun reduced that count to two. After #189 corrected the error-amplifier
tail-node seed, the [September DC record](../../sim/thermal/records/20260926-095154-f6ab418.md)
superseded the #178 run. On the same pre-#230 comparator and 2 °C sweep,
all 15 corners passed without solver diagnostics. Trip and reset coincided
at every corner (155.0–171.0 °C), clearing the bench's zero-width bound.
The record attributes the coincident crossings to DC continuation and
calls for independent temperature staircases prepared in each state.

### What the integrated DUT and the staircase evidence show

#242 (issue #230) integrated the #229 regenerative trip comparator. A DC
continuation follows one solution branch. To test whether each state holds
at the same temperature, `sim/thermal/run_hysteresis.py` (issues #511/#541)
runs independent `uic` transients. For the rising trip, `cold_exc` applies
−0.5 µA at the sense node to prepare the untripped state. For the falling
reset, `hot` applies +0.5 µA to prepare the tripped state. The bench removes
the disturbance before reading the state and bisects each crossing to
0.3125 °C. The graded record
[`20261105-202028-97cd9a9e-qual-15corner`](../../sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner/result.json)
(354 points, 15 process/supply corners, complete, graded on each corner's
conservative bracket edge) resolves **positive hysteresis at all 15
corners**. The dependent record
[`20261112-095143-16b7450c-qual-15corner-dependent`](../../sim/thermal/hysteresis/20261112-095143-16b7450c-qual-15corner-dependent/result.json)
(#231, 682 points) adds the cold-start, EN-re-enable and amplitude-robustness
rounds from each corner's recorded bracket, states recorded with no threshold
applied or relaxed; and the paired campaign
[`20261121-092243-db9f161a-i706-paired`](../../sim/thermal/records/20261121-092243-db9f161a-i706-paired.md)
(#706) independently re-bisects the production DUT and the rev2 candidate —
positive at all 30 corner/variant pairs, |Δtrip| ≤ one 0.3125 °C bisection
step, every thermal limitation inherited identically.

The fine-grid and modified-gmin checks in [DR-005](DR-005-thermal-shutdown-trip.md)
(#91) found near-zero loop gain at the flat corners for the sizing tested.
The September solve removed the negative values but still gave zero
width. The November staircase resolves both states of a different
comparator. These runs cannot apportion the August result between
marginal loop gain and the DC method at any individual corner.

### Figures for both review keys, alongside the original vendor comparisons

The integrated-DUT rows give `TS_CMP` crossings at imposed junction
temperatures. At 1.8 V, 1.8 kΩ draws 1 mA and 36 Ω draws 50 mA.
Each floor is the lowest measured bracket edge for that quantity.
[November comparator grade](../../sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner/result.json) ·
[December two-load regrade](../../sim/thermal/hysteresis/20261203-230838-a15b6033-vout-30case/result-regraded-024516.json).

| DUT / part | Trip (rising) | Reset (falling) | Cooling interval | Kind |
|---|---|---|---|---|
| November, 1.8 kΩ, floors | 161.875 °C (`ss/3.63V`) | 148.75 °C (`sf/3.63V`) | 12.1875 °C (`fs/2.97V`) | 15 corners, volare `c6d73a35` |
| December, 1.8 kΩ, floors | 161.875 °C (`ss/3.63V`) | 148.75 °C (`sf/3.63V`) | 11.875 °C (`fs/2.97V`) | 15 corners, ciel `f6eeac7d` |
| December, 36 Ω, floors | 162.5 °C (`ss/3.63V` and `sf/3.63V`) | 148.75 °C (`sf/3.63V`) | 12.8125 °C (`fs/2.97V`) | 14 trip/interval pairs, 15 resets, ciel `f6eeac7d`. No trip through 180 °C at `ff/2.97V`. |
| November and December, 1.8 kΩ, `tt/3.30V` midpoints | 172.34 °C | 159.22 °C | 13.125 °C | measured |
| December, 36 Ω, `tt/3.30V` midpoints | 172.97 °C | 159.22 °C | 13.75 °C | measured |
| November, 1.8 kΩ, 15-corner midpoint range | 162.03–181.41 °C | 148.91–168.91 °C | 12.5–13.4375 °C (outer edges 12.1875–13.75) | measured |
| December, 1.8 kΩ, 15-corner midpoint range | 162.03–181.41 °C | 148.91–169.22 °C | 12.1875–13.4375 °C (outer edges 11.875–13.75) | measured |
| DR-005 nominal target (unchanged) | 150 °C | 135 °C | 15 °C | spec target |
| Historical DUT, August DC run cited on #735 | 138.8–163.0 °C | equal to trip at 12 corners, above it at 3 | 0.0 °C ×12, −2.0/−2.4/−8.0 °C ×3 | VOUT, FAIL |
| Same historical DUT, September DC run after #189 | 155.0–171.0 °C | equal to trip at all 15 corners | 0.0 °C ×15 | VOUT, PASS against the DC bounds |
| TI TLV700 (SLVSA00E §§6.5, 10.3) | ~160 °C | ~140 °C | ~20 °C | typical, datasheet |
| TI TPS7A02 (SBVS277C §§6.5, 7.3.8) | ~170 °C | ~145 °C | ~25 °C | typical, datasheet |
| TI TLV755P (SBVS320D, formal escalation) | ~165 °C | ~155 °C | ~10 °C | typical, datasheet |
| onsemi NCP161 (November 30 market review) | ~160 °C | ~140 °C | ~20 °C | typical, datasheet |

**Three claims that must not be conflated** — the distinction both review
keys need:

1. **A demonstrated positive interval.** The bound the recorded failures
   violate is the hysteresis *sign*: `spec/target-spec.md:93` itself names
   failing corners as failing only "the backstop's auto-restart
   hysteresis-sign bound (`hysteresis_c`)". The row also carries the
   150/135 °C nominals, which this claim does not address. The
   staircase demonstrates a positive interval **at the comparator** at
   all 15 light-load corners. The conservative floor was 12.1875 °C in
   November and 11.875 °C in the December two-load run. At 36 Ω the
   December run found a positive interval at the 14 corners that tripped.
   The [characterization report](../../measurements/characterization.md)
   grades the December comparator bounds **PARTIAL**. All 29 resolved
   cases meet the manifest bounds (trip lower edge ≥ 125 °C and interval
   lower edge ≥ 0 °C). The rated-load trip at ff/2.97 V is unresolved.
   The 15 °C nominal interval and VOUT restart require separate evidence.
   The staircase predicate is `TS_CMP < VIN/2`. All 354 November point records sample `ts_cmp_v` alone.
   The earlier single-corner development run at `tt/3.30V`
   does include VOUT samples alongside `TS_CMP`. Its crossing brackets
   were determined from the comparator state. [Development record](../../sim/thermal/hysteresis/20261008-190150-0275a8b-dev1/result.json).
   `sim/thermal/experiment.json` defines the historical bench's
   `trip_temp_c`/`reset_temp_c` as V(VOUT) crossing 0.9 V, so the graded
   table and the historical FAIL it is compared against are not measured at
   the same node. The trip direction is a defensible proxy (`XM_TSHUT` is a
   PMOS from VIN, gated by `TS_CMP`, onto `EA_OUT`, so a low `TS_CMP`
   turns the pass device off). The reset direction runs through the error
   amplifier re-acquiring the pass gate. The separate Startup / soft-start
   row failed at all 45 corners. The dependent EN-re-enable and cold-start
   tests record state only. The December output qualification grades VOUT
   separately on heating and cooling at both loads (see “Output turn-off
   and restart” below). [Output qualification (#908)](https://github.com/2AMLogic/sky130-ldo/issues/908).
2. **Production nominal targets fail.** Carry this FAIL into any release
   disposition under #301. At tt/3.30 V the comparator trip/reset midpoints
   are 172.34/159.22 °C at 1.8 kΩ and 172.97/159.22 °C at 36 Ω.
   Both miss 150/135 °C, and the respective intervals of 13.125 and
   13.75 °C miss 15 °C. At light load the November interval
   midpoints missed the 15 °C target by 1.5625–2.5 °C. The December
   midpoints miss by 1.5625–2.8125 °C. The worst conservative edge falls
   short by 2.8125 °C in November and 3.125 °C in December.
   Light-load trip and reset exceed 150/135 °C at every corner. Across
   the 15 light-load corners, the interval midpoints span 0.9375 °C in
   November and 1.25 °C in December. The trip midpoints span 19.375 °C
   in both runs. The comparator's cross-coupled
   and diode-connected PMOS loads have a width ratio of 17/10. This
   ratio sets the input-voltage window, which the sense/reference slope
   (about 4 mV/°C at nominal) converts to a temperature interval.
   Widening the window alone can also raise an already-high trip. For
   example, a 15 °C interval about the measured nominal-corner center
   of 165.78 °C would give 173.28 °C trip and 158.28 °C reset. The
   #907 sizing study measured 16.25 °C at the nominal corner with a
   1.85 load ratio and production sense bias, but trip rose to 173.91 °C.
   Increasing the sense-bias device width to 11 µm at that ratio gave
   146.09/131.72 °C and a 14.375 °C interval in the nominal screen.
   The [#919 partial corner sweep](../../sim/thermal/records/20261204-062747-760aeee8-i907-sizing-compare.md)
   gives conservative lower bounds of 6.25 °C for trip headroom above
   125 °C and 1.25 °C for the cooling interval. No crossing pair
   reached the requested tolerance at any of the 15 corners in that sweep. The production DUT retains the 17/10 ratio.
   [Comparator design](../../design/README.md#regenerative-thermal-comparator-229-standalone-development-cell) ·
   [Sizing study](../../sim/thermal/records/20261204-040313-92d6fd22-i907-sizing-compare.md).

   DR-005's #69 append, as carried in
   Finding 1 (lines 78-81 of this record), reads the guard band as requiring
   trip ≥ 150 °C at every corner; Finding 1 itself leaves that reading unruled
   (lines 85-87). Six August DC corners fell below that floor. Zero
   September DC corners did. At light load the integrated DUT clears it at all 15,
   with a lowest trip bracket edge of 161.875 °C. Five integrated trip
   midpoints exceed the 175 °C upper end of DR-005's #69 as-built window,
   reaching 181.41 °C at `fs/2.97V`. Those five of 15 and the 181.41 °C
   maximum describe light load. At rated load (36 Ω), 14 of 15 trips resolve
   and five of those 14 midpoints exceed 175 °C, reaching 182.34375 °C at
   `fs/2.97V`; the 15th, `ff/2.97V`, never tripped through the 180 °C
   search ceiling. Issue #1 closed after
   the operator chose to ratify the targets as written.
   [Operator ruling](https://github.com/2AMLogic/sky130-ldo/issues/1#issuecomment-5673311328),
   [ratification record](DR-006-spec-ratification.md).
   Under #301 the operator must resolve whether the 25 °C guard band
   above rated operation binds at every corner or at nominal. A safe
   maximum fault temperature and margin for restart still require
   high-temperature validation and paired trip/reset mismatch samples.
3. **Matching a vendor's typical interval.** The vendor datasheets give
   *typical* intervals ranging from 10 to 25 °C across the comparable parts.
   A typical value alone establishes no guaranteed minimum. The integrated
   DUT's December light-load interval midpoints span 12.1875–13.4375 °C,
   below the TLV700, TPS7A02 and NCP161 typicals and above the TLV755P
   typical. Nine light-load trip midpoints exceed the highest of the
   four typical trips (170 °C), and all 15 exceed the TLV700's 150 °C
   absolute-maximum junction temperature. All reset midpoints exceed
   145 °C and 11 exceed the highest typical reset (155 °C). The four
   vendors describe disabling and re-enabling the regulator at the output.
   [TLV700 §§6.1, 6.5, 10.3](https://www.ti.com/lit/ds/symlink/tlv700.pdf),
   [TPS7A02 §§6.5, 7.3.8](https://www.ti.com/lit/ds/symlink/tps7a02.pdf),
   [TLV755P §6.3.4](https://www.ti.com/lit/ds/symlink/tlv755p.pdf),
   [NCP161 electrical characteristics and Thermal Shutdown](https://www.onsemi.com/download/data-sheet/pdf/ncp161-d.pdf).

### Qualification limits that survive

- **Load and fault state.** The November graded, dependent and both #706 staircase
  netlists use `RLOAD VOUT 0 1.8k`, with 1 µF output capacitance and
  10 mΩ ESR. Each temperature step imposes one temperature on all
  devices. They measure switching at about 1 mA when VOUT regulates at
  1.8 V. The load current falls with VOUT during shutdown.
  The December sweep adds 36 Ω and resolves turn-off at 14 of 15
  rated-load corners. Both loads are resistive. A held short engages the
  active current clamp. The clamp (`XM_CLIM`) and thermal shutdown
  (`XM_TSHUT`) both drive the pass gate at `EA_OUT`. The held-short study below
  exercises both controls with the pass device and sensor at one temperature. [Graded netlist](../../sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner/netlist.spice).
- **Model extrapolation.** The measured bracket edges span 148.75–181.56 °C
  at light load and 148.75–182.50 °C at rated load in December.
  These runs use the BSIM models above DR-004's characterized
  125 °C axis — the caveat DR-005's own records and the paired campaign
  carry. The simulated fault temperatures exceed the characterized model
  range.
- **PDK revision.** The graded and dependent staircase records both list
  open_pdks `c6d73a35f524070e85faff4a6a9eef49553ebc2b` (volare) as
  installed and pinned. The Decision's phrase “the `sim/pdk.json` pin”
  refers to that earlier build. [The current pin](../../sim/pdk.json) is
  `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (ciel) following
  [DR-015 / #767](DR-015-pdk-pin-migration.md). DR-015 compared FET
  models across builds and found all 40,651 non-comment FET-model lines
  identical. At tt/27 °C/3.30 V all 55 finite loop-gain measurements had
  zero difference. Decision (A) uses the production Iq matrix executed on
  `f6eeac7d`, detailed below. Decision (B)'s 197.912 mA at 125 °C and
  −0.18719 mA/°C slope come from the November record on `c6d73a35` and
  enter the short-equilibrium calculation as estimates.
  A PDK pin change requires re-deriving both θJA estimates, in addition
  to the design changes listed under Consequences. The November thermal
  records do not establish trip or reset on the new pin. In #706 the
  submitter resolved the volare build. Only sibling jobs reported the
  ciel worker stamp, leaving the thermal workers' revision unverified.
  Issue #908 (PR #917) later reran the committed bench on `f6eeac7d`:
  its [record](../../sim/thermal/records/20261203-230838-a15b6033-vout-30case.md)
  stamps the executed worker PDK revision on all 703 points and lists the
  DUT, deck and grading-input hashes. It re-brackets the comparator at both
  loads. At light load 14 of 15 pairs of brackets match November. At
  fs/2.97 V reset is one 0.3125 °C step higher, reducing the interval
  midpoint to 12.1875 °C and its lower edge to 11.875 °C. The separate
  #907 production control measured a 12.1875 °C lower edge on the same
  ciel pin with its sizing-study bench. The 11.875 °C value above is
  the lower edge for #908's two-load bench.
- **Output turn-off and restart (#908).** The
  [VOUT record](../../sim/thermal/records/20261203-230838-a15b6033-vout-30case.md)
  grades the output at the 1.8 kΩ light load and a 36 Ω (~50 mA) rated
  load over the 15 corners (30 cases), EN held: turn-off on heating 29/30
  PASS, 1 UNRESOLVED, 0 FAIL; automatic recovery to the ratified
  1.764–1.836 V Output window on cooling 30/30 PASS (the measured
  recovered VOUT spans 1.797421–1.801435 V). All 30 recoveries release
  a +0.5 µA-prepared trip. In the 29 cases with a resolved heating
  bracket, the recovery point is 12.2–14.1 °C below its lower edge.
  Restart following a thermally reached shutdown remains untested by
  this staircase. The unresolved turn-off case, ff/2.97 V at 36 Ω, has no
  thermal trip up to the 180 °C ceiling (`t_trip_rising_c` errors); its
  166.72 °C reset is released from the prepared state like the rest.
  Onset order is unresolved on all 59 graded edges. The final regrade reports that both signals had moved
  before the post-removal sample on 40 edges and that the samples could
  not establish order on the other 19. At 49 µs after stimulus removal,
  `TS_CMP` had crossed half the supply while VOUT had yet to reach its
  final threshold on 56 of the 59 edges. The bench sampled signal levels
  without measuring crossing times. The model extrapolates above 125 °C
  at every crossing. The fixed ±0.5 µA preparation pulse holds regulation
  only to about 17 °C above trip. Silicon validation and recovery after
  a held short are separate qualification gaps.
- **ff search ceiling.** The ff bisection upper bound is 180 °C (190 °C
  aborts with `timestep_too_small` in the original bench). At 1.8 kΩ the
  `ff/2.97V` trip bracket [179.6875, 180] touches that cap. At 36 Ω the
  heating branch reached the cap with the comparator still untripped.
- **Scenario coverage.** The graded record covers the hot/cold_exc staircase
  only; cold-start, EN-re-enable and amplitude-robustness states live in the
  dependent record (recorded, not threshold-graded).
- **Toolchain and provenance.** The graded record ran ngspice-46 / XSCHEM
  V3.4.7 against the declared baseline ngspice 42 / xschem 3.4.4
  (`on_baseline: False`, recorded not gated; the paired campaign ran
  ngspice-47 on remote executors); it carries no input fingerprint, so
  the previous characterization report listed its inputs and netlist
  freshness as `unverified`. The report now cites December's final regrade.
- **Run provenance.** Both records name `feature/issue-231`. The graded
  run used a clean tree at `9d3e4fca`, which landed on main via #542.
  The dependent run names `16b7450c`, the #545 merge commit on main.
  Its `repo.dirty: true` flag means the commit alone cannot reproduce
  the exact source used for its additional scenarios. The November
  threshold figures come from the clean graded run.
- **The historical FAIL itself** stays as an artifact on its own DUT and
  method, per the append-only convention.
- **Device mismatch.** The staircase sweeps five global process corners
  and three supplies with fixed device matching. An input offset can move
  the two crossings together. The effect of local mismatch on the absolute
  trip and reset temperatures and on the cooling interval remains
  unquantified. A statistical margin would require measuring both crossings
  for each mismatch sample and taking their paired difference.

### Decision (A) rated power on the production DUT

The #706 production leg independently measured full-load Iq on the current
ciel pin. The three 50 mA requests each cover five process corners at
−40, 27 and 125 °C. All three worker reports stamp `f6eeac7d` as the
executed revision. The submitter recorded `c6d73a35`. The production
DUT schematic matches the recorded SHA-256, and the Iq bench changes
since `db9f161a` affect comments only.
[Production leg and source hashes](../../sim/iq/diagnostics/issue-706/runs/iq-base/leg.json) ·
[Worker reports at 2.97 V](../../sim/iq/diagnostics/issue-706/runs/iq-base/klt-out/v2.97-tran2/report.json),
[3.30 V](../../sim/iq/diagnostics/issue-706/runs/iq-base/klt-out/v3.30-tran2/report.json) and
[3.63 V](../../sim/iq/diagnostics/issue-706/runs/iq-base/klt-out/v3.63-tran2/report.json).

Across the 45 regulated full-load points, the largest reported supply
current magnitude is 50.0313 mA at ff/3.63 V, at both −40 and 27 °C.
Subtracting the 50 mA load gives **31.3 µA** to the record's 0.1 µA
print resolution. This reproduces the earlier November maximum and
exceeds the 30 µA Iq target. Decision (A) pairs that input with the
specified 1.764 V minimum output for the worst-case voltage drop.
[Paired Iq record](../../sim/iq/records/20261121-042335-db9f161a-i706-paired.md) ·
[Earlier Iq record](../../sim/iq/records/20261105-052332-05df7a01.md).

```
P_rated = (3.63 − 1.764) V × 50 mA + 3.63 V × 31.3 µA = 93.413619 mW
θJA ≤ (125 °C − Ta) / 0.093413619 W
```

Use the actual package and board θJA and the integrator's maximum ambient
in this comparison. With the reported inputs, the ceiling is about
1070.51 °C/W at 25 °C and 428.20 °C/W at 85 °C. The 93.4 mW and
1071 °C/W figures in (A) are rounded illustrations. Use the unrounded
quotient for the binding comparison.

### Decision (B) fault-cycle narrative, read against the integrated DUT

Decision (B) above says a sustained short drives Tj past 125 °C "until the
DR-005 backstop trips (≥ 138.8 °C measured …)". That figure is the
August DC minimum (`sf_27c_3.63v`). The unconditional trip and restart
claim is superseded. Exceeding (B) alone does not establish that the
backstop trips. A package that meets (A) can sustain a powered short
above 125 °C while the sensor stays below the trip temperature under
current limiting. The table below uses the production light-load trip
floor as its reference.

Decision (B)'s [August current-limit record](../../sim/current-limit/records/20260825-105322-933dfdd.md)
predates the #139 pass/sense-device resize and #242 comparator integration.
It measured 204.137 mA at `ss/3.63V` and 125 °C (741 mW). On the resized
DUT, the [November current-limit record](../../sim/current-limit/records/20261122-220637-f1d875fa.md)
passed all 45 corners. At the same process and supply, sustained short
current fell from 216.257 mA at 27 °C to 197.912 mA at 125 °C (718 mW).
The historical Decision (B) figures above (≤ 135 °C/W at 25 °C and
≤ 54 °C/W at 85 °C) rest on the August DUT. On the resized DUT they
become θJA ≤ 139 °C/W at 25 °C and ≤ 56 °C/W at 85 °C (100/0.718 and
40/0.718, rounded), the lower endpoints of the table below. The historical
text is not edited; this sentence supersedes those two figures.
Extending the November slope (−0.18719 mA/°C) gives the thermal
resistance for a powered equilibrium at temperature T as
`θJA = (T − Ta) / (3.63 V × I_short(T))`, with current in amperes.

| Ambient | θJA for equilibrium between 125 °C and the integrated light-load trip floor (161.875 °C) | Portion above the August 138.8 °C floor | Portion above the September 155.0 °C floor |
|---|---|---|---|
| 85 °C | 56–111 °C/W | 76–111 °C/W | 100–111 °C/W |
| 25 °C | 139–197 °C/W | 160–197 °C/W | 186–197 °C/W |

Endpoints are rounded. Each column uses the same November current curve
with the indicated temperature limits. Using the August current curve
instead gave 54–107 °C/W and 135–191 °C/W against the integrated floor.
At 85 °C ambient and 90 °C/W, the November curve predicts about 148.24 °C
while the pass device conducts into the short. This exceeds the August
light-load trip floor and lies below the September and integrated floors.
The upper endpoints extrapolate short current above its last measured
temperature of 125 °C. The table assumes the pass FET and sensor share
one temperature. During a powered short the pass FET generates the heat.
A cooler sensor reaches trip only at a higher pass-device junction
temperature. The 161.875 °C upper edge and the corresponding upper θJA
endpoints (111 and 197 °C/W) therefore give an optimistic estimate of
where shutdown begins. The pass device can remain powered over a wider
temperature range. The gradient magnitude is unmeasured.
If the sensor tracks that equilibrium and the
light-load trip floor holds under current limiting, a short can persist
above the rated temperature without triggering shutdown. In the #908
bench, going from 1.8 kΩ to 36 Ω raised the trip midpoint by
0.3125–0.9375 °C at all 14 corners with paired trips. At the remaining
corner (`ff/2.97V`), the 36 Ω run reached 180 °C without tripping.
If trip rises further under current limiting, the powered band extends
beyond the tabulated upper endpoint. Neither resistive load establishes
the fault threshold or a safe upper bound on junction temperature.

The short-current record imposes temperature and holds the short for
2 ms. Neither bench couples dissipation back into sensor temperature.
Qualifying the sustained-short cycle requires observing shutdown and
reapplication of pass current as the die heats and cools with the fault
held. VOUT stays near zero while shorted. Recovery at the output requires
a separate observation of VOUT returning to regulation after fault
removal. The two θJA constraints in the original Decision use
dissipation at rated load and under short, respectively.

The gf180-ldo Thermal row delegates sustained-short survivability to the
assembly. Its 62–95 mA untrimmed window applies at clamp onset.
At dead short its measured maximum is 95.1005 mA at ff/125 °C/3.63 V.
That operating point dissipates 345.215 mW, rounded up to the specified
346 mW ceiling. [gf180-ldo DR-0005](https://github.com/2AMLogic/gf180-ldo/blob/7212732aaa14bebe6d2d82fff81594e79e17f2ee/spec/decision-records/DR-0005-current-limit-window.md). Its
specification leaves thermal shutdown to a superseding decision if an
assembly cannot absorb that power. SKY130's current-limit window is TBD
over PVT. In the 45-corner November record the largest observed sustained
short current is 231.725 mA at `ss/−40 °C/3.63 V`, about 841 mW of
dissipation at this imposed temperature (3.63 V × 231.725 mA). That
observed maximum cannot set an assembly power ceiling while the SKY130
clamp has no specified maximum and the safe fault envelope is open. The
SKY130 clamp window and corresponding power ceiling need an operator
decision under #301. DR-005 calls for a thermal backstop because the
current clamp allows heating above 125 °C. Extending the single-corner
study to an assembly rating requires measured pass-to-sensor coupling
and clamp dissipation across the fault envelope, plus regulated VOUT
after fault removal in both the conducting and tripped states.
[gf180-ldo Thermal row and notes 5 and 9](https://github.com/2AMLogic/gf180-ldo/blob/7212732aaa14bebe6d2d82fff81594e79e17f2ee/spec/spec-table-lock.json) ·
[DR-005 rationale](DR-005-thermal-shutdown-trip.md) ·
[Held-short qualification (#909)](https://github.com/2AMLogic/sky130-ldo/issues/909).

### Dispositions owed

DR-008 stays `proposed` under the Status and Ratification path above. Link
the fresh EE and market reviews of the ratifying PR back to #805 at the
revision they assessed. On `a024aa6a` the EE key requested the light-load
qualification above. The market key found the interval competitive despite
the shortfall against 15 °C and escalated the missing output evidence.
[EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7296261788) ·
[market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7296262280).
At `79f2568f` EE requested the corrections to (A), (B) and the mismatch
discussion above. Market again escalated output restart. [EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7386303423) ·
[market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7386304617).

On `1fd8d616`, EE requested changes and market escalated output restart.
The Judge accepted the corrected package-power and conditional short
calculations. EE also requested a sizing investigation and the reason
for diverging from gf180-ldo's short-power specification.
[EE qualification findings](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7386795047) ·
[Judge disposition](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7386929283) ·
[EE sizing and short-power findings](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7386986559) ·
[Market escalation](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7386987544).

On `094e51f6`, EE requested changes (F1–F5) and market escalated output
restart. [EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7387931872).

On `904cc9e7`, EE requested the current-pin floors, rated-load coverage
and corrected timing count. Market credited the measured output recovery
and escalated sustained-short protection against the TLV700 and NCP161
short-duration specifications. Judge requested the timing correction and
a PR description tied to the two-load evidence. [EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7401198891) ·
[Market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7401199175) ·
[Judge review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7401154472) ·
[Dispositions on #805](https://github.com/2AMLogic/sky130-ldo/issues/805#issuecomment-7401168667).

On `f77c3176`, EE requested the current-pin characterization citation, the
direction of the pass-to-sensor gradient and the provenance of the (A)/(B)
currents. The market key escalated thermally reached restart, sustained-short
survivability and the trip guard band, and requested the characterization
correction. The generated report and its signoff evidence now cite the
December two-load regrade. [EE findings](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7433774788) ·
[Market findings](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7433775102) ·
[Characterization report](../../measurements/characterization.md).

Three qualification gaps remain for ratification under #301.

- **Rated-load turn-off.** #917 closed #908 with 15/15 light-load and
  14/15 rated-load turn-offs, and recovery from a prepared shutdown at
  both loads at every corner. The heating transition at `ff/2.97V` and
  36 Ω still needs a validated bracket or an explicit operator disposition.
  The two-load staircase leaves restart after a thermally reached trip open.
- **Thresholds and margins.** #924 closed the #907 sizing study.
  Candidate results do not change the production nominal misses. The
  guard-band interpretation, high-temperature model validity and paired
  trip/reset mismatch margins still need evidence or an operator ruling.
- **Held-short protection.** #914 closed #909 with a single-temperature
  electrothermal simulation at ss/3.63 V and 85 °C ambient. At 90 °C/W
  the powered short settled at 148.04 °C. At 200 °C/W the pass current
  cycled between trip (163.75 °C) and reset (149.25 °C). VOUT recovered
  into its window after release at reset, but stayed at 0 V in the
  0.5–1 ms observation window after release at 158.75 °C while tripped.
  This one corner leaves the safe assembly envelope, a short-power ceiling
  and protection across corners open for qualification or operator disposition.
  [Regulated-start held-short record](../../sim/current-limit/diagnostics/20261204-053239-9f2d242f-self-heating-short-regulated-start/record.md).

At `0ae62226` EE requested the three corrections above (characterization
evidence tier, 29 + 1 recovery qualification, Decision (B)'s November
figures) and market escalated held-short protection, the rated-load trip,
the cooling-interval claim grade, the trip window above the 150 °C
absolute-maximum Tj of the compared parts, and a short-circuit power
ceiling. The three EE items are addressed by this revision; the market
items remain open for operator disposition under #301 and are not
resolved here. [EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7401657165) ·
[Market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7401761902).

On 2026-12-06 at `8b81d384`, EE requested changes and market escalated.
The production nominal targets carry a FAIL at both loads. T1 item 5
identifies the comparator measurement node and records continuous-short
survival as a coverage gap alongside the passing electrical clamp.
Decision (A) now cites the current-pin production Iq sweep. The missing
rated-load heating bracket, same-device recovery after a thermally reached
trip, upper fault-temperature and mismatch margins, and assembly-specific
short-power and recovery limits remain open under #301.
[EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7452037285) ·
[Market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7452103026).

On 2026-12-06 at `1dc5a22d`, EE requested a visible nominal FAIL,
disclosure of the partial item 8 regeneration and identification of the
superseded TS_CMP envelope. Market escalated continuous-short survival
and restart after a thermal trip. The revised report carries both the
nominal FAIL and the 29/30 comparator coverage. The qualification gaps
above remain open. [EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7456141179) ·
[Market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7456141550).

At `4bcd7f90`, EE requested a current characterization rollup and market
again escalated continuous-short survival and automatic restart. At that
revision item 8 was unmet pending regeneration of four superseded citations. Item 5 credits
the 2 ms electrical clamp separately and identifies the ratified Current
limit row as incomplete. The physical qualification gaps above remain open.
[EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7457278056) ·
[Market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7457250568).

### December 7 disposition of the reviews at `1eb95a4e`

**Threshold correction and guard band (EE F1, F2, F4).** The production
150/135/15 °C nominal grade is FAIL at both loads. The #907 sizing screen
identifies separate adjustments for the interval and its centre. #919
tracks qualification of the re-centred candidate. At rated load the
production ff/2.97 V turn-off remains unqualified through 180 °C.
Ratification under #301 needs a validated fault-temperature range and
paired trip/reset measurements for each local-mismatch sample before a
restart margin can be assigned. [Sizing results and candidate bounds](../../sim/thermal/records/20261204-062747-760aeee8-i907-sizing-compare.md)

**Automatic restart and continuous short (EE F3, F5).** Qualification
requires following the same powered DUT at 1.8 kΩ and 36 Ω with EN held,
from a heat-induced turn-off through cooling until VOUT returns to
1.764–1.836 V. The December staircase prepared a new state for every
cooling point. In the ss/3.63 V assembly model, releasing the short at
the powered equilibrium or at reset restored regulation at 36 Ω.
Releasing while tripped at 158.75 °C gave 0 V during the 0.5–1 ms
observation window. Eventual recovery from that release remains open.
An assembly rating also needs measured pass-to-sensor thermal coupling,
a safe pass-junction temperature, and a worst-case dead-short power
bound across the claimed corners and assemblies. #301 retains the
market escalation. [Coupled short and release measurements](../../sim/current-limit/diagnostics/20261204-053239-9f2d242f-self-heating-short-regulated-start/record.md)

**Evidence currency (EE F5 provenance and F6).** A live xschem 3.4.7
netlist of the current clamp bench matched the November snapshot SHA-256
`b18233e6ee86fe06ad5c3fac54caea9af01754c1af832b974f6b75fc7e45bb24`.
Its 45/45 electrical PASS covers a 2 ms short at imposed temperature on
the November PDK. The rollup and item 5 now cite the November Load
transient, PSRR, Stability and Enable/shutdown campaigns. All four
grade FAIL. All nine failing Enable/shutdown corners generated solver
diagnostics on volare `c6d73a35`. Their shutdown-current and leakage
measurements met the 3 µA and 1 µA limits. T1 item 8 is met for the
updated rollup. [Characterization report](../../measurements/characterization.md) ·
[Clamp snapshot digest](../../manifests/artifacts/current-limit-20261122-220637-f1d875fa.manifest.json) ·
[Enable/shutdown corner results](../../sim/enable-shutdown/records/20261124-042548-d0bee518.md)

The EE key requested changes and the market key escalated at the reviewed
head. [EE review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7458498909) ·
[EE provenance finding](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7458463928) ·
[Market review](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7458464380)

DR-008 requires fresh EE, market and Judge reviews of the revised head
and operator release under #301.

---

## Append (2026-12-25, #301): fresh ratification request

Status stays `proposed`. This section changes no decision text, target value or
status word, and reports no new simulation.

**What is asked.** This is the fresh ratification PR that the "Ratification
path" bullet names. Merging this PR, after the EE key, the market key and
rjwalters' approval, ratifies DR-008 under the standing process
(2AMLogic/2am#357, #372). The receipt and any status change are recorded
afterwards, separately. The subject is the Decision above (the delegated θJA
constraint) as read with the 2026-11-26 append.

**Earlier approval.** #810 appended the evidence reconciliation and was released
by operator approval at head `7949191d` on 2026-12-10, with a market escalation
override ([approval](https://github.com/2AMLogic/sky130-ldo/pull/810#issuecomment-7579334989)). The
record still read `proposed` there, and #301 has since asked for this PR. This
section does not count that approval as the ratification receipt.

### The DUT has changed since that approval

The k2h bias was adopted in `design/ldo_3v3in_1v8out.sch` on 2026-12-13
(commit `34e49b924`, #1001; [DR-013](DR-013-bias-retopology.md) 2026-12-07
addendum): `R_BIAS` changed and `M_BIASN2` is now a 1:2 mirror. The thermal and
current-limit figures in the 2026-11-26 append predate it.

Bias-current shifts below are k2h against the previous design of record, from
the [branch ledger](../../sim/bias-retopo/20261207-iq-ledger-968/record.md). It
samples 27 °C and 125 °C points only, with no `ss` corner and nothing above
125 °C.

- **Comparator trip and reset.** Not re-run on this DUT. The sense and reference
  currents (`M_TSPS`, `M_TSPR`) are BIASP-gated and move little: +0.3 to −2.5 %
  at the sampled 125 °C points and −6 to −8 % at 27 °C. The comparator tail
  (`M_RCTAIL`) and offset branch (`M_RCOS`) are NB-gated and roughly halve. How
  far trip and reset move is not established, so treat every trip, reset and
  interval figure above as evidence about the earlier DUT.
- **Short-circuit current, Decision (B).** Not re-run on this DUT, so the
  Consequences requirement to re-derive this term from fresh records after a
  current-limit change is **not met**. The held-short study (#909) also predates
  the change. The expected effect is small when hot, but it is an inference and
  not a current-limit measurement: the limit reference `M_CLP` is a copy of the
  `M_BIASP1` unit, whose current moves +0.2 to −2.5 % at the sampled 125 °C
  points, −8 % at 27 °C and about −12 % at −40 °C
  ([record](../../sim/bias-retopo/20261207-highvin-iq-968/record.md)). The
  corner behind the 718 mW figure, `ss`/125 °C/3.63 V, was not sampled.
- **Rated-load Iq, Decision (A).** The k2h campaign measured at most 29.4 µA at
  full load over 63 points on PDK `f6eeac7d`
  ([record](../../sim/bias-retopo/20261207-highvin-iq-968/record.md)), against
  31.3 µA used in the 2026-11-26 append. By arithmetic,
  `P_rated` = 93.3 mW + 3.63 V × 29.4 µA = 93.41 mW, so θJA ≤ about
  1070.6 °C/W at 25 °C and 428.2 °C/W at 85 °C. The rounded 93.4 mW in
  `spec/target-spec.md` is unaffected. That record notes that its resistor
  model's temperature coefficient does not take effect as executed. The campaign
  ran `candidate-k2h.patch` rather than a committed schematic; applying that
  patch to the parent of `34e49b924` reproduces the adopted schematic byte for
  byte. Later edits to that file (`cf790e5e`) change annotation text only.

### Question for the approver: what does the 25 °C guard band bind?

Is the 25 °C margin above the 125 °C rated ceiling a **nominal** figure
(150 °C trip at the nominal corner) or a **worst-corner floor** (trip ≥ 150 °C
at every corner)? This record does not answer it. All figures below are from
the pre-k2h DUT and extrapolate the device models above 125 °C.

| Comparator | Nominal trip / reset | Smallest trip margin above 125 °C | Read as worst-corner floor | Read as nominal |
|---|---|---|---|---|
| Production, 1.8 kΩ | 172.34 / 159.22 °C | 36.875 °C | clears 150 °C at all 15 corners | misses 150 / 135 °C |
| Production, 36 Ω | 172.97 / 159.22 °C | 37.5 °C over 14 resolved corners | clears at 14; `ff/2.97 V` did not trip through 180 °C | misses 150 / 135 °C |
| [Re-centred candidate](../../sim/thermal/records/20261204-062747-760aeee8-i907-sizing-compare.md) (#907, partial sweep, #919 open) | 146.09 / 131.72 °C | 6.25 °C | misses 150 °C | closer to 150 / 135 °C |

### Gaps that ratification would leave open

- Trip, reset, interval and short current on the k2h DUT; Decision (B)'s
  short-current term is therefore not re-derived as Consequences requires.
- Turn-off at `ff/2.97 V`, 36 Ω; restart after a thermally reached trip.
- Continuous-short survival: one ss/3.63 V electrothermal model, earlier DUT.
- A safe maximum fault temperature, pass-to-sensor coupling and paired
  trip/reset mismatch margins. Five light-load trip midpoints exceed the 175 °C
  upper end of DR-005's as-built window.

Ratifying DR-008 records the package constraint. It does not turn the Thermal
row's nominal FAIL into a pass or accept these gaps as qualified.

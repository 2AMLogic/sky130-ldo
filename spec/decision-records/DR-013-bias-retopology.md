# DR-013: bias re-topology — `R_BIAS` as a single straight `res_xhigh_po` body, so no folded long resistor sets the core area

- **Status**: **proposed** — drafted per #467. It does not ratify itself. Ratification
  needs the two-key step (EE and market keys) and then operator ratification
  (2am#5346), which are human gates outside this PR. #461 (layout) stays parked
  until that completes.
- **Status amendment (2026-11-04, #489; additive — the line above is the original
  text, kept as written)**: this record is **ratified**. The operator ratified
  DR-013 itself on 2026-11-01 on #470 (fleet-decide round 20261031-r5, question
  r5-q34), at #470 head `191f1ffe`, after the EE-key and market-key reviews there; the
  operator's comment on #470 (2026-11-01T17:55:18Z) records it, and #470 merged at
  that head (2026-11-01T17:55:32Z). The #482 PR (operator release 2026-11-04T06:39Z,
  merged 2026-11-04; #467: "#478 landed via #482 (ratified 2026-11-04)") ratified
  the #478 additions only: the `ll`/`hh` Iq corners and the DR-0033 departure
  paragraph. The status line above reads `proposed` only because the merged copy was
  never rewritten after #470. No decision text or target value changes.
- **Date**: 2026-10-29
- **Author**: Builder agent (#467)
- **Ratifies against / input to**: #467 (operator ruling 2026-10-29 on #461: fix the
  design, not the spec); #458 / #459 (area study); #263 / #416 (`R_BIAS` fold
  mismatch gates); DR-007 and DR-009 (both `proposed`, coordinated below).
- **Supersedes**: none. Edits no earlier record and changes no spec row.

## Context

The #459 study (`layout/area-study/20261028-study-459/report.md`) found the routed
`ldo_core` meets the ratified `Area < 0.1 mm²` row (0.0831 mm², 16.9 % margin) only
with all four capacitors overlaid **and** `R_BIAS` (`res_high_po` W=0.42 L=1500,
≈1.22 MΩ) folded to N=4. #263's mismatch gate M2 fails for that fold (sigma ratio
1.1316 > 1.1; already 1.1114 at N=2). Straight, `res_high_po` costs 0.2765 mm².
The operator ruled: no gate waived, no target lowered; redesign the bias so no
long straight resistor is needed.

Fact the argument rests on (sky130A, `sim/pdk.json` pin): the PDK's
`sky130_fd_pr__res_xhigh_po` has a sheet resistance roughly 6x that of
`res_high_po`, so the same ≈1.22 MΩ is a ≈211 µm body instead of 1500 µm.

## Decision

Propose replacing `R_BIAS` with `res_xhigh_po` W=0.42 **L=211**, drawn as one
straight body (no fold, so #263's folded-vs-unsplit criteria have nothing to
compare). The rest of the bias generator (`M_BIASN1/N2/P1`, `M_ENN`) is unchanged.
This is a **geometric** estimate plus screening simulation, **not** a qualified
design: the Iq row is not shown met (see Consequences). The schematic of record
is unchanged by this PR; the candidate is `sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch`.

## Alternatives considered

- **(a) Smaller `R_BIAS` plus a mirror ratio** (the issue's suggested first
  candidate). Case for it: cuts R length by about the ratio at the same branch
  current, with no new resistor type. Not chosen: it adds a branch whose leakage
  must be re-checked against the EN=0 ≈150 pA floor, it moves current-ratio
  matching onto `M_BIASN1/N2`, and it is a topology change that moves DR-007's
  capacitor/Iq budget, whereas the resistor-type change leaves the circuit
  identical. **It was not simulated**; if the candidate below is rejected on Iq,
  this is the next one to evaluate, not a settled loser.
- **(b) A different reference generation** (VBE / bandgap-derived bias). Case for
  it: removes the large R and the supply-proportional current. Rejected for now:
  DR-012 records there is no in-tree reference block and no `reuse.lock.json`
  entry; adopting one is a larger scope than a bias fix and would reopen DR-007/DR-009.
- **(c) Segmented / switched resistor qualifying under #263.** Case for it: keeps
  `res_high_po`. Rejected: it is the fold problem again — #263 already shows
  the segment fold failing M2 at N=2 (1.1114) and N=4 (1.1316), and a switch adds
  series-resistance error and leakage.
- **(d) Re-run Monte Carlo at larger n (#416) to argue the N=4 fold passes.**
  Rejected by the operator ruling (fix the design, not the gate).
- **(e) Single straight `res_xhigh_po` (recommended).**

## Consequences

**Area (geometric).** `layout/area-study/20261029-study-467/report.md` (script
`layout/bin/ldo-area-budget-dr013.py`, same inputs as #459, new append-only record):
0.0831 mm² with stacked 4 fF capacitors, 16.9 % margin, `< 0.1`; the counterfactual
single-2 fF-density cases are 0.0944 / 0.0962 mm² (`< 0.1`, thin). The figure equals
#459's because `R_BIAS` is charged the same full-width strip, so the gain here is
removing the unqualified fold, not shrinking the rectangle. Not established: a
drawn core (DRC/LVS/PEX), MiM-over-MOS coupling, real routing. W=0.42 on
`res_xhigh_po` is the same drawn width the record design uses on `res_high_po`;
it is not DRC-checked for this device here.

**Bias current across PVT** (`sim/bias-retopo/20261029-bias-grid-467/record.md`, batch):
bias-pair current shifts −5.6 % … +8.4 % vs the design of record, worst at 125 °C, 0 unusable points.

**Iq (DR-009, `< 30 µA`).** `sim/bias-retopo/20261029-fullloop-467/record.md`: full 45-point
matrix on the full LDO. No-load Iq 10.5–17.2 µA, all in budget. **Full-load Iq 23.3–31.9 µA,
6 of 45 points over 30 µA** (all ff or fs, VIN 3.30–3.63 V, mostly hot). This is
reported, not loosened. No same-method baseline was run, so whether the candidate
causes it, or the design of record already has it, is **unattributed**; the +8.4 % hot
bias shift points the same way. DR-009 must not ratify `< 30 µA` on this candidate's
evidence without resolving this. Not a no-qualified-candidate verdict: alternative
(a) is unevaluated.

*Addendum (#478, additive; the text above is unchanged).* That 45-point matrix omitted the `ll`/`hh`
resistor-skew corners. `sim/bias-retopo/20261101-llhh-478/record.md` adds them
(18 points, batch, same deck and same `< 30 µA` bound) and re-tabulates all 63: **10 of 63 points exceed
30 µA at full load**, the original 6 plus 4 at `ll` (31.3 @ −40 °C/3.63 V, 31.9 @ 27 °C/3.63 V,
30.3 @ 125 °C/3.30 V, 32.4 @ 125 °C/3.63 V); `hh` is 9/9 in budget; no-load Iq is in budget at all 63.
The worst full-load figure is now 32.4 µA (`ll`/125 °C/3.63 V). The carried FAIL stands at the unchanged bound.

*Provenance and receipt notes (2026-11-04, #489; additive).* **Engine versions.** All 63 graded rows were
built by the same engine. In all 12 response files (`20261029-fullloop-467/` and `20261101-llhh-478/`)
`environment.engine_host` is `worker`, and the batch worker's banner is **ngspice-46** with the same worker PDK
stamp (`d5ac5295…`). Only the client-side probe binary differs: its banner reads **ngspice-42** (sha256
`82065831…`) on the 6 carried-row responses and **ngspice-46** (sha256 `c874869b…`) on the 6 new `ll`/`hh`
responses; that binary did not build the graded numbers. `models_lib_sha256` (`48de7c67…`) is the same in 12
of 12 responses, but it is client-scoped (`models_lib_sha256_scope: client`). The pin gap is that the
worker's ngspice-46 differs from the `ngspice: 42` pin in `sim/pdk.json` for all 63 rows; no cross-version
check against ngspice-42 was run. **Receipt hash.** `request_sha256` in `batch-receipt`/`*.receipt.json`
is the SHA-256 of the request JSON in canonical sorted-key form (`json.dumps(obj, sort_keys=True)`), not of the
committed request file's bytes; `sha256sum requests/<name>.json` will not match it. Checked on
`20261101-llhh-478/requests/v2.97-tran1.json` → `dc4a7f19…`, equal to its receipt.

*Attribution of the exceedances (#478).* The candidate changes only `R_BIAS`, so it can change Iq only
through the bias current; the bias-only grid (`sim/bias-retopo/20261029-bias-grid-467/record.md`) gives
the pair-current shift at every point. At **ff / −40 °C / 3.63 V (31.2 µA)** the shift is −0.45 %
(4.6346 → 4.6137 µA) and at **fs / 27 °C / 3.63 V (30.2 µA)** it is −0.34 % (4.5480 → 4.5325 µA): the
candidate lowers bias current there, so **these two of the six cannot be caused by it**, and the design of
record is **inferred** to be at or marginally above the same value (already over 30 µA); the two `ll`
points at 3.63 V cold/room (−2.85 %, −0.08 %) are likewise not candidate-caused.
*Amendment (2026-11-04, #489; additive — the sentence above is unchanged, this bounds "marginally").* The
size of that margin follows from the mirror gain, not from the pair-current shift alone. Taking the
whole-circuit Iq as proportional to the bias current is an upper bound on the gain, since the load-dependent
part does not scale with it. The gain is then at most Iq / I_pair, using the 63-point table and the
bias-only grid. At **ll / −40 °C / 3.63 V** the candidate lowers I_pair by 0.156 µA (5.4711 → 5.3153), and
Iq / I_pair is 17.56 / 5.3153 ≈ 3.3 (no load) to 31.3 / 5.3153 ≈ 5.9 (full load). The design of record is
therefore about **0.5–0.9 µA** higher at that point (≈ 31.8–32.2 µA at full load), not ≤ 0.16 µA, which is
the unscaled pair shift. The same bound at ff / −40 °C / 3.63 V (ΔI_pair = 0.021 µA, Iq / I_pair ≈ 3.3–6.7)
gives about 0.07–0.14 µA. The conclusion stands: the design of record is at or above the candidate at these
points, so these exceedances are not candidate-caused. The bound is derived from the committed tables and
is not a measured baseline. This is an inference
from the bias-only grid, **not a measured baseline** (none was run). The remaining six exceedances all
have a positive bias shift (+2.4 % … +8.4 %, five of them hot), which is consistent with, not proof of,
the candidate contributing; they stay **unattributed**.

*Departure from gf180-ldo DR-0033 (#478; port parity, CLAUDE.md).* `2AMLogic/gf180-ldo`
`DR-0033-poly-resistor-flavour-is-set-by-dc-current-not-by-area.md` (status `proposed` in that repo as of
2026-11-04, #489, so what follows is its proposed rule, not a ratified one) holds that a poly resistor which sets a
**DC current** keeps the low-spread flavour (its `Rbias` stays `ppolyf_u_1k`; only resistors with no DC
current in their branch, `Rz`/`Rza`/`Rbufb`, move to the dense, high-spread `ppolyf_u_3k`), because the
wider-spread flavour costs +1.97 µA of Iq at the hot/fast corner where the ratified 30 µA row already
binds. This record does the opposite for the same role: `R_BIAS`, the resistor that sets the bias current,
goes from `res_high_po` to the denser `res_xhigh_po`. It is forced by the area gate here: the straight
`res_high_po` body costs 0.2765 mm² and its fold fails #263's M2, while `res_xhigh_po` (≈6x sheet
resistance) makes the same ≈1.22 MΩ a ≈211 µm straight body, and gf180's option of leaving that resistor
alone does not close the core-area row on sky130. The consequence is the one DR-0033 warns about: more
spread on the Iq-setting resistor, hence on Iq at its worst corner. That spread is what the bias-only grid
and the `ll`/`hh` Iq points above measure (bias-pair current −5.6 % … +8.4 % vs the design of record), and
it is why the Iq FAIL is carried here rather than waived. It does not change the ratified decision.

**PSRR and stability (DR-007).** Only one corner (tt / 27 °C / 3.30 V), because
`corner-run.py` refuses batch for `psrr-dc`/`loop-gain` and local grids are not
permitted on this host: PSRR and PM/GM are indistinguishable from the design of
record (e.g. PM 40.54° vs 40.48°; PSRR 100 kHz @ 50 mA 11.31 vs 11.32 dB). The
existing DR-007 gaps remain exactly as they were. **PVT evidence for these rows
does not exist for this candidate**; a batch adapter for `psrr-dc`/`loop-gain` is a
tool gap to be filed generically on `2AMLogic/klayout-tools`.
The candidate does not change the topology, so DR-007's capacitor and Iq budget move
only through the bias-current shift above.

**Left to design / later steps.** Full-load Iq at ff/fs high-VIN; PVT PSRR/stability;
the #263 criteria re-stated for a single-body `res_xhigh_po`; layout (#461);
two-key and operator ratification.

## Status notes

`proposed`. Stays `proposed` until the two-key step and operator ratification. The
schematic of record changes only on ratification, not with this PR. A `sim/iq`
batch attempt (`sim/iq/records/20261029-063823-5ba605f.md`) is a recorded FAIL
(per-unit 300 s cap), kept as append-only evidence; the `psrr-dc` / `loop-gain`
records of this date are single-corner debug probes.

## Evidence update (2026-11-01, issue #467)

Additive; the decision text and Status line above are unchanged. Ratification stays a human step.
All three records below are new and append-only, run with the candidate `R_BIAS`
(`candidate-R_BIAS.patch`, applied for netlisting/running only) on the batch fleet (no local grid).

- **PSRR, 45 PVT points x {1 mA, 50 mA}**: `sim/bias-retopo/20261101-psrr-pvt-467/`.
  Worst PSRR at 1 kHz is 20.64 dB (1 mA) / 20.79 dB (50 mA) against the unchanged `> 50 dB` bound,
  and at 100 kHz 31.81 dB (1 mA, passes `> 20 dB`) / 10.38 dB (50 mA, fails). No point meets the 1 kHz
  bound and none meets the 50 mA 100 kHz bound: these are the DR-007 gaps already recorded for the design of
  record, not new failures attributable to this candidate. At tt/27 C/3.30 V the values match the earlier local
  single-corner record (23.21 / 33.52 dB at 1 mA; 23.31 / 11.28 dB at 50 mA).
- **Stability, 45 PVT points x 18 legs (C_out x ESR x load)**: `sim/bias-retopo/20261101-loop-pvt-467/`.
  GM stays above 10 dB wherever it is defined (min 14.84 dB). PM `< 45 deg` at 197 of 810 points, concentrated in the
  0.33 uF legs at 50 mA and 0 mA and the 4.7 uF / 0 mA legs; worst 15.18 deg (0.33 uF, 0 mA, ss/-40 C/2.97 V).
  GM is not defined at 51 points and PM at 6 (`no_downward_phase_crossing` and similar): those are listed as
  not established, never counted as passes. Method note: PM/GM/fc come from klt `transfer` metrics, not the local
  ngspice `meas` cards, and differ slightly (tt/27 C/3.30 V, 0.33 uF / 10 mOhm / 50 mA: PM 40.15 vs 40.54 deg local
  candidate, 40.48 deg local baseline; the 0 mA and 1 mA legs agree to 0.02 deg). A same-method design-of-record
  baseline was NOT run, so a candidate-vs-baseline delta over PVT is not claimed; the only same-method evidence
  of "no movement" remains the single tt/27 C/3.30 V comparison in `20261029-fullloop-467/record.md`.
- **Iq, 45 points, minted**: `sim/iq/records/20261101-205815-8db2f9c4.md` (manifest
  `manifests/artifacts/iq-20261101-205815-8db2f9c4.manifest.json`), replacing the hand aggregate `iq-graded.json`
  as the citable artifact (the 20261029 FAIL record stays). Overall FAIL: the same 6 of 45 points exceed 30 uA at
  full load (30.2 to 31.9 uA, all at VIN >= 3.30 V in ff/fs), reproduced exactly. The cause is still **not
  attributed**: no same-method design-of-record run was made at those points.

Alternative (a) (mirror ratio) was not simulated. The candidate fails spec rows (PSRR, stability, Iq), but the
PSRR and stability failures are pre-existing DR-007 gaps, and the Iq exceedance is unattributed, so this update does
not claim the candidate alone is the cause and does not declare a no-qualified-candidate verdict. That follow-up is
left to a human decision after #478's attribution lands.

## Addendum 2026-11-04 (issue #492, operator ruling r5-q42): alternative (a) simulated

Additive; the text above is unchanged. Status stays `proposed`; no spec row or bound is changed. Record:
`sim/bias-retopo/20261104-ratio-a-492/record.md` (patch `candidate-ratio-a.patch`, plus `../20261104-psrr-ratio-a-492/`, `../20261104-loop-ratio-a-492/`).

Alternative (a) was simulated with one ratio, k = 2: `R_BIAS` `res_high_po` W=0.42 L=750 (half of 1500) and `M_BIASN2` W=2 (mirror 1:0.5), same method, deck, models and
bounds as the candidate's runs, on the Spot batch fleet:

- **Iq, 63-point matrix, `< 30 uA` unchanged:** (a) exceeds 30 uA at full load at **21 of 63** points (candidate: 10 of 63), worst **34.4 uA** at ll/27C/3.63V (candidate worst 32.4 uA);
  no-load Iq in budget at all 63. (a) is worse than the candidate at every point (+0.4 to +3.5 uA) because the reference branch carries about twice the current.
- **PSRR / stability:** the DR-007 gaps are unchanged in kind and slightly worse (worst 1 kHz PSRR 19.6/19.8 dB vs 20.6/20.8 dB; PM < 45 deg at 212 vs 197 leg-points; GM < 10 dB at 0 in both).
- **EN=0 leakage** (one corner, ff/125C/3.63V, existing `enable-shutdown` deck): 86 pA static, below the ~150 pA floor; other corners not established.
- **Mirror matching:** the pinned PDK carries a mismatch model for `nfet_g5v0d10v5` (`vth0_slope = 0`, but nonzero `toxe_slope`, `voff_slope`, `nfactor_slope`), so Monte Carlo mismatch is available on this pin and was not run. The ratio error is an assumed range, not a PDK-derived sigma: +-1% moves I_pair by about +-0.05 uA, and even +-30% (about +-1.2 to +-1.65 uA) stays below the 4.4 uA overshoot, so mismatch cannot rescue (a) (calculation, no Monte Carlo).
- **Area:** a straight L=750 body (751 um) is wider than the 439 um core; it needs the unqualified #263 fold, so the `< 0.1 mm^2` row is **not** met without a fold waiver (the candidate's straight `res_xhigh_po` body needs none).

Consequence for the record: (a) is **not** a better answer than the candidate on Iq, PSRR/PM or area. Both fail the `< 30 uA` bound at the high-VIN, low-R / hot corners, and the
DR-007 PSRR/stability gaps are independent of the `R_BIAS` change. This points the next ruling at the `< 30 uA` bound (at VIN 3.63 V) and DR-007, not at the resistor choice.
Not established: a second ratio, Monte Carlo mismatch (available, not run), a measured baseline Iq grid of the schematic of record. This addendum does not ratify DR-013 or DR-009.

## Addendum 2026-12-07 (issue #968, operator rulings of 2026-11-10 and 2026-12-06 on #467): the high-VIN Iq candidate

Additive; the text above is unchanged. Status stays `proposed`; no spec row or bound is changed; this addendum does not ratify DR-013 or DR-009. Record:
`sim/bias-retopo/20261207-highvin-iq-968/record.md` (patch `candidate-k2h.patch`; ledger `../20261207-iq-ledger-968/`; PSRR `../20261207-psrr-k2h-968/`; loop
`../20261207-loop-k2h-968/`; area `layout/area-study/20261207-study-968/`).

The #536 attribution found three of the DR-013 candidate's ten full-load Iq exceedances caused by the bias change (ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V), all
at 125 C, where that candidate's bias is +5.5 to +8.4 % above the design of record's. The rulings commissioned one new candidate aimed at high-VIN Iq. It was designed
from a branch-current ledger of the full LDO and measured on the Spot batch fleet (one candidate, no revision, no sweep):

- **Candidate:** `R_BIAS` `res_xhigh_po` W=0.35 L=370 (one straight body, 2.24 x the DR-013 candidate's body in the executed models) and `M_BIASN2` as two unit copies of `M_BIASN1`
  (mirror 1:2). The 1:2 mirror halves the reference branch, which pays one of the 6.5 units of `I_ref` that make up the bias share of Iq (alternative (a) turned the
  other way); the length is aimed at the design of record's ff/125 C bias, the largest hot shift in the bias grid, instead of at 27 C (the ledger shows it landing
  within +0.2 / -2.5 / -2.1 % of the design of record at the three caused points); W=0.35 um keeps the 2.24 x body one straight body inside the 439 um core width.
- **Ledger** (`sim/iq` deck, a 0 V source in every branch, 7 points x 2 loads, three designs): full-load Iq is no-load Iq plus `M_SENSE`'s replica of the pass current
  (12.5 to 14.3 uA, 1.5 to 1.7 x its geometric ratio) and the `M_CLP` current that balances its 1/12.5 mirror. Both are load-only and did not move with either
  resistor. The rest scales with `I_ref = (VIN - V_GS) / R_BIAS` (+30 % from 2.97 to 3.63 V at tt/27C) and is the only thing the resistor change moves.
- **Iq, 63 points, same campaign** (one engine and pin for all three designs; the design of record and the DR-013 candidate re-run beside, reproducing their
  ngspice-46 records to 0.1 uA): the candidate is over 30 uA at **0 of 63** points at full load (21.6 to 29.4 uA; no-load 8.3 to 16.1 uA). The three caused
  points: 27.8 / 28.0 / 27.7 uA. The seven pre-existing points: **all cleared** (28.5 to 29.4 uA). No point in budget for the other two designs fails. On the
  same campaign the design of record fails 8 of 63 and the DR-013 candidate 10 of 63.
- **PSRR / stability** (45 points on the #467 legs, beside the DR-013 candidate): PSRR at 1 kHz 0.5 dB lower at every point (worst 20.15 / 20.32 dB against
  > 50 dB); at 100 kHz within 0.4 dB (1 mA passes, 50 mA fails, as before). PM < 45 deg at 213 leg-points against 197 (worst per leg 0.4 to 1.1 deg lower at
  0 mA, 0.3 to 1.4 deg higher at 1 and 50 mA); GM < 10 dB at 0. The DR-007 gaps stand, unchanged in kind.
- **EN=0 leakage** (one corner, ff/125C/3.63V, the #492 method): 86 pA static. The candidate adds no branch.
- **Model note** (resistor-only probe, `res-tcr-probe/` in the record): in the executed models `res_xhigh_po` has no temperature dependence (its model card
  declares `tc1 = -1.47e-3`, which does not reach the result) while `res_high_po` rises 6.1 % at 125 C. That is the whole of the DR-013 candidate's hot bias shift.
  If the declared xhigh coefficients should apply, the candidate's hot Iq would be about 1.6 to 2.1 uA higher: the three caused points would still pass and the two
  hot pre-existing points (ff/125C/3.63V, ll/125C/3.63V) would be carried again. Not established either way here.
- **Area** (`layout/bin/ldo-area-budget-dr013-968.py`, the #467 method): 0.0831 mm^2 with the stacked-MiM overlay (0.0944 to 0.0962 mm^2 in the single-level
  counterfactuals), `< 0.1 mm^2` **without a fold waiver**: one straight body.

Verdict: **qualified under both gates** -- the `< 30 uA` Iq row at all 63 points and the `< 0.1 mm^2` Area row without a fold waiver (geometric estimate). Nothing
blocks it on those two rows. Not established: Monte Carlo (the corner matrix is deterministic; a 1:2 mirror moves ratio matching onto `M_BIASN1/N2`), the temperature coefficient of `res_xhigh_po` as executed (none), the 0.6 to
1.5 uA margins at six hot / high-VIN points, DRC of W=0.35 um on `res_xhigh_po`, and the bias-scaled rows not re-run here (current-limit window, soft-start ramp,
thermal trip). PSRR and stability still fail their rows as before (DR-007). Adoption remains the two-key and operator step; the schematic of record is unchanged.

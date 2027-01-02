# signoff/ — this block's T1 state, graded rather than hand-read

`signoff/records/t1-tier-report.json` is **this block's verdict of record**
against the klayout-tools design-evidence ladder
([`docs/design-evidence-tiers.md`](https://github.com/2AMLogic/klayout-tools/blob/main/docs/design-evidence-tiers.md)).
It is not prose about where the block stands; it is the output of

```bash
klt signoff --manifest signoff/block-manifest.json --format json
```

re-run by CI on every push and pull request, so it cannot quietly go stale the
way a hand-maintained checkbox list does. Issue #114 — this repo's gap-to-T1
tracker — cites it as the item-level verdict and no longer keeps a parallel
checklist of its own.

**Today: `tier: null`, T1 9/11 items met** (items 1, 2, 3, 4, 6, 8, 9, 10 and 11; issue #423 added 1, 2, 9 and 10). That is
the honest state of the block, not a placeholder. Read the per-item notes below
before reading anything into either the nine `met` rows or the two `unmet`
ones (5 and 7) — none of the `met` rows means what it might look like it
means.

## What is here

```
signoff/
  block-manifest.json                     the manifest: block, kind, per-item evidence
  artifact-pins.json                      what each citation is really about, by sha256
  evidence/characterization.generic.json  item 8's generic evidence envelope
  records/t1-tier-report.json             the verdict of record (generated)
  check.sh                                re-grade + freshness gate (CI runs this)
  verify-pins.py                          check.sh stage 1: verify each pinned artifact (re-hash or store manifest)
  tests/test_verify_pins.py               mutation coverage for that stage (runs in check:ci)
  check-item9-pins.py                     check.sh stage 1: item 9's pins must mirror sim/pdk.json
  tests/test_item9_pins.py                mutation coverage for that check (runs in check:ci)
```

- `block` is `"sky130-ldo"`. It is required: it is how this block's row is
  identified in the fleet roll-up (`klt signoff --fleet`, 2AMLogic/2am#956),
  which consumes exactly this manifest.
- `kind` is `"analog"` — confirmed against the block, not taken on faith. The
  whole design is one hand-captured xschem schematic
  (`design/ldo_3v3in_1v8out.sch`) plus the netlist derived from it; there is no
  RTL anywhere in the repo, no synthesis step, no place-and-route flow (the
  layout is generated device-by-device by `layout/bin/gen-ldo-blocks.py` from
  that same netlist), and no digital partition to declare a boundary for. The
  thermal-shutdown and enable logic are drawn as ordinary MOS devices in the
  same schematic, not as standard cells. So the **Analog** column of items 1,
  2, 5, 7 and 11 applies, and `mixed-signal`'s partition-boundary declaration
  does not arise.

## Running it

```bash
bash signoff/check.sh          # verify (what CI runs)
bash signoff/check.sh --write  # regenerate the verdict of record
```

`check.sh` pins the klayout-tools release it grades against
(`klayout-tools==0.9.0`; bumped 0.8.0 → 0.9.0 by issue #423 for `klt signoff --attest 2 --input`, which moved no item's status except the four newly cited; earlier bumped from 0.6.0 by issue #449 because `spec_rows` — the declared item-5 row set — is first read by 0.8.0, and the bump moved no item's status) — see its header for why that pin is load-bearing:
T1 item 11 landed on 2026-09-17 (klayout-tools#2025), *after* the 0.5.0
release, so grading this block on 0.5.0 renders a ten-item checklist with no
item-11 row at all. That pin is deliberately independent of
`layout/requirements.txt`'s `klt` pin, which fixes the toolchain that
*produced* this repo's DRC/LVS/PEX evidence (klt 0.2.0) rather than the grader
that *reads* it.

It fails on three separable conditions, so a red build says which one:

1. **A pinned `content_hash` no longer matches the artifact it covers.** `klt
   signoff` compares a manifest's pin against the *cited envelope's own*
   `provenance.input.content_hash`; it never opens the underlying artifact, and
   says so on every pinned citation it prints (`input: not re-hashed …`). Two
   hand-written files agreeing with each other proves nothing by itself, so
   `signoff/artifact-pins.json` records the sha256 of the artifact behind every
   citation and `check.sh` re-hashes each one on disk. Regenerate
   `measurements/characterization.md`, or recompose the layout GDS, without
   re-pinning, and this fails — which is the point: a citation that cannot rot
   is a citation that proves nothing.

   Both directions of that cross-check — pin → manifest and manifest → pin —
   are correlated **by the file each side names** (a manifest citation's
   `file` against a pin's `cited_envelope`), not by whether the hash turns up
   anywhere under the same item (issue #222). This matters for item 11, whose
   compound citation has two halves with *legitimately identical*
   `content_hash` values because both read the same GDS: pooling the item's
   hashes let either half's pin satisfy the other half's check, so deleting
   one of the two pins outright still passed. Nothing was actually unchecked
   at the time — item 4's own pin independently covers the same LVS envelope
   — but the check now stands on its own. The stage lives in
   `verify-pins.py`, and `tests/test_verify_pins.py` performs that exact
   deletion and asserts it fails; because that stage needs only `python3`
   (no `klt`, no PDK, no network), its coverage runs in `npm run check:ci` on
   every push rather than only in the `klt`-gated job below.
2. **`klt signoff --manifest` could not run.** Exit 0 (T1 reached) and exit 3
   (ran fine, not yet T1) are both clean runs; 1 and 2 mean a broken manifest
   or a tier doc this `klt` cannot parse.
3. **The committed record no longer matches a fresh run.** Either this block's
   evidence moved or the checklist did. Both are real news; neither should be
   discoverable only by someone re-reading prose.

## Why each item reads the way it does

The grader's verdict is in `records/t1-tier-report.json`. This section is the
part the grader structurally *cannot* check — what was cited, what was
deliberately not cited, and the disclosures `design-evidence-tiers.md` requires
of the claimant rather than of the tool.

| # | Status | Reading |
|---|---|---|
| 1 | **`met`** | `klt signoff --attest 1 --inventory signoff/evidence/item1-inventory.json` (issue #423) checks the LDO and thermal-comparator schematics and symbols. The DR-013 k2h adoption ran `klt netlist --check --ignore-comments` with xschem 3.4.7 and the pinned sky130A PDK against `design/ldo_3v3in_1v8out.spice`. The review update verified that the schematic differs only in two drawing annotations and carried forward that netlist check. `check.sh` re-hashes the sources, netlist and inventory and carries the committed `local_only` check result. |
| 2 | **`met`** | `klt signoff --attest 2 --input` (issue #423), re-minted by issue #461 on `layout/ldo-core/reports/20261215-204213-e1483423/ldo_core.gds` (`17a62621…`) — the compact-core GDS items 3, 4 and 11 cite: readable, non-empty top cell `ldo_core`, dbu on grid. **Disclosed:** the attestation says the stream is readable, nothing about how it was generated; the regeneration claim is the layout record's (`layout/ldo-core/reports/20261215-204213-e1483423/record.md`, minted from the schematic's own netlist by `layout/bin/run-ldo-layout-flow.sh`). Items 2, 3, 4 and 11 are aligned again (the #553 divergence is closed). Remaining divergence: item 7's PEX pin stays on the older `52307a20…` GDS (`20260825-123551-3b4e121`); its errored PEX envelope was not re-run, and the post-layout leg has not been re-cut on the compact core. |
| 3 | **`met`** | `klt drc` on that GDS, `status: clean`, `violation_count: 0`, pinned to the GDS's own sha256. **Read the coverage disclosure below before treating this as "DRC clean".** |
| 4 | **`met`** | `klt lvs`, `status: match`, the layout's extracted netlist vs. the schematic-derived reference netlist. **Twelve disclosed warnings below.** Re-pinned by issue #461 to the compact-core record (every capacitor drawn and compared). Re-pointed by issue #127 at a klt 0.6.0 re-run whose `provenance.input.content_hash` is non-null, so the manifest now pins this citation directly instead of relying only on `signoff/artifact-pins.json`. |
| 5 | `unmet` / `check_failed` | **Graded from evidence since issue #449.** `signoff/make_item5_envelope.py` wraps the eleven committed corner-matrix records into `klt sim`-shaped envelopes (`signoff/evidence/item5-<bench>-<record>.sim.json`) **without re-simulating** — the *wrap* route, not a `klt sim` re-run. Every value, limit and verdict is copied verbatim from the record; the ratified bound is checked against the record's own limit before anything is written, and each envelope is pinned to the netlist snapshot its record simulated (not necessarily the current schematic — `measurements/characterization.md` reports freshness). `spec_rows."5"` declares 16 entries, including the electrical clamp clause and the full Current limit row. Failing rows, named by the grader: `thermal-comparator` (partial comparator coverage; the full `thermal` row is a declared gap), `dropout`, `load-regulation`, `load-transient`, `psrr`, `stability`, `startup` (`startup` is measurement-driven, PR #652: the #336 twelve-leg ESR grid measures ramp monotonicity, and in `20261231-033720-abf339a4` (issue #1069) all 540 legs fail the strict 0 V drawdown tolerance — the open decision-record question in `sim/README.md`, #309; peak and settled floor are inside their bounds on every leg, but 78 legs at 10 corners carry ngspice solver diagnostics and are non-passing on every metric; `enable-shutdown` passed on the August 45/45 record, failed on the November `20261124-042548-d0bee518` (36/45, issue #945) and the December `20261226-102236-2fae481c7` (41/45, issue #1034), each failing only on run-level solver diagnostics under the #171 gate with every bounded shutdown-Iq and leakage value inside its bound, and passes again on `20261226-145358-33c32880` since issue #1050 (45/45 corners, no diagnostic in any stored log); `load-transient` and `stability` are cited on `20261230-065849-bbc009b2` and `20261230-053118-671ea42b` (issue #1069, unchanged FAIL). `current-limit-electrical` and `output` are also `unmet` since issue #1069: both map to the current-limit envelope `20261229-164230-eb246de5`, where 39 of 45 corners pass and 6 are non-passing on ngspice solver diagnostics with every bounded value inside its limit. `psrr` is cited on `20261229-164230-eb246de5` (issue #1069, unchanged FAIL). Covered and passing: `line-regulation`, `iq` (since issue #1067: `20270102-005859-9e952efb`, 45/45 corners on the current schematic; it failed at 40/45 on `20261105-052332-05df7a01`) and `enable-shutdown` (the #1050 record `20261226-145358-33c32880`, 45/45 with zero #171 solver diagnostics; every graded value matches the superseded 41/45 record at print precision — no ratified bound was touched). Thermal has partial comparator coverage at 29 of 30 load/corner pairs. The missing pair is rated load at ff/2.97 V. `iq` is declared `ratified: false` (DR-009 is `proposed`). Declared gaps: `current-limit` (continuous-short survival requires a qualified assembly and output recovery after fault removal), `area` (a layout measurement, not a netlist sim; a **passing** row since issue #461 at 0.084136 mm² against the ratified < 0.1 mm² with all four capacitors C_COMP, C_CL, C_SS and C_TS drawn; graded by the layout record `20261215-204251-e1483423` and rolled up in `measurements/characterization.md`; `klt economy --budget-um2` can grade it, but no grader envelope kind exists for it) and `output-noise` (waived). Dropout and load regulation are cited on their issue #1067 records (each bench's `20270101-225147-6c1bb17b`), full 45-corner runs on the current schematic that both fail; line regulation is still cited on its #550 record (`20261112-110736-820ba8b3`). Input and Load are stimulus conditions, not graded rows. As each row-level issue lands a new record, re-mint its envelope (append-only: a new file, re-point the manifest and pin). Row-level design work: #314, #370, #375, #345, #381, #213. |
| 6 | **`met`** | Cites a real `klt yield` report (`sim/mc-output-accuracy/klt-responses/20260927-093538-227be3e.yield.json`) over the n=200 Monte Carlo campaign: empirical yield **at least 98.1725 % at 95 % confidence** (100 % of 200 samples inside the ratified ±2 % Output window, so the interval is bounded only from below), Cpk 1.34664, sigma-to-spec 4.04σ, sample size `sufficient`, and a deterministic **negative control graded `detected`** — a seeded known-bad variant (feedback divider mis-ratioed +10 %) whose 0/40 in-window draws the same statistics reject with non-overlapping intervals. Issue #203 minted the report (the evidence *kind* the checklist names, which this repo had none of until then); issue #211 added the negative control the item's text also asks for. **The payload status is `reported`, not `pass` — read "Item 6 is `met` — what it says, and the one thing it does not" below before reading anything into this row.** |
| 7 | `unmet` / `check_failed` | Cites the real `klt pex` run (`sim/pex-post-layout/klt-responses/20260825-125102-3b4e121.pex.json`), pinned to the same layout GDS items 3 and 4 were run on: `status: error`, **135 of 135 delta rows errored, 0 passed**. Item 7 accepts no other evidence kind, so nothing weaker could stand in. A newer `klt pex` record now exists that does *not* error — **and is deliberately still not cited**; see "Item 7 has a passing record that this manifest declines to cite" below. Tracked as issues #122 and #142. |
| 8 | **`met`** | Cites `evidence/characterization.generic.json`, a generic envelope wrapping `measurements/characterization.md`. **This says the rollup exists and is current — not that its rows pass.** See below. |
| 9 | **`met`** | `klt signoff --attest 9` (issue #423): all 20 tracked `sim/*/testbench/*.sch` exist, the PDK and tool versions are pinned; the exact values are the attested pins in [`evidence/item9-attestation.generic.json`](evidence/item9-attestation.generic.json) (the envelope the block manifest cites), which `check-item9-pins.py` compares against `sim/pdk.json`. **Disclosed:** the declared cold start is the PDK-free harness unit suite (`sim/tests`), not the PDK-gated end-to-end smoke run (`ciel` is absent on the sweep worker). |
| 10 | **`met`** | `klt signoff --attest 10` (issue #423): README, LICENSE, `docs/environment-setup.md`, `sim/README.md` and the CI workflow exist; `npm run lint` and the pin re-hash exit 0. |
| 11 | **`met`** | Power delivery (structural). A compound citation, as `klt signoff` requires for this item. The first part is the `klt erc` supply-spec run `layout/ldo-core/reports/20261215-211016-593dd3e0/erc_supply.json`, on the layout record `LATEST` names: both supplies are one island each, both ties are checked, and four falsification controls fired. The second part is item 4's own LVS report, extracted from the byte-identical GDS. **Read "Item 11 is `met` — what it says, and what it does not" below; one of its two ties rests on an asserted substrate region, and the antenna half is `clean_partial`.** Issue #112. |

### Item 3 is `met`, and the coverage its "clean" was measured inside

`design-evidence-tiers.md` item 3 requires known deck coverage gaps to be
enumerated **in the claim**, and is explicit that this is claimant-enforced:
`klt signoff` grades item 3 on `status: "clean"` alone, so a `met` verdict is
not evidence that the gaps were disclosed. Quoted verbatim from the cited
envelope's own `coverage` block:

- Cited envelope (issue #461): [`20261215-204213-e1483423/drc.json`](../layout/ldo-core/reports/20261215-204213-e1483423/drc.json)
  — `status: clean`, `violation_count: 0`, the compact-core layout record's own
  `klt drc` run from the repo root on `layout/ldo-core/reports/20261215-204213-e1483423/ldo_core.gds`
  (`17a62621…`, the one items 2, 4 and 11 also cite). It records that GDS
  repo-relative (`file.path`, `scope: repo`), so the grader re-hashes it itself
  and item 3 reads `input_verified: true` on any checkout. It supersedes the
  #553-era envelopes (`20261112-125900-820ba8b3`, `20261112-110205-820ba8b3`),
  which stay in place as append-only records, as do the older
  `20260924-221821-a947aa8` and `20260825-123551-3b4e121` envelopes.
- `layers_checked` — twenty-three layers: `64/20` (nwell), `65/20` (diff),
  `65/44` (tap), `66/20` (poly), `66/44` (licon1), `67/20` (li1), `67/44`
  (mcon), `68/20` (met1), `68/44` (via), `69/20` (met2), `69/44` (via2),
  `70/20` (met3), `70/44` (via3), `71/20` (met4), `71/44` (via4), `72/20`
  (met5), `75/20` (hvi), `79/20` (urpm), `89/44` (capm), `93/44` (nsdm),
  `94/20` (psdm), `95/20` (npc), `97/44` (capm2). `86/20` (rpm) left the list
  with #461's schematic: every resistor is `res_xhigh_po` now, so the stream
  draws no rpm geometry.
- `layers_in_stream_without_rules` — three layers are drawn in this stream that
  the deck has no rule for: `66/13` (poly.res marker), `68/5` (met1.pin) and
  `69/5` (met2.pin). `marker_blind_layers_in_stream` is empty. A "clean"
  verdict says nothing about these three.
- `rules_skipped` — **36 rules the deck carries but this run did not
  evaluate** (`no_applicable_geometry`): the `.angle.1`/`.ongrid.1` checks for
  layers this stream does not draw (`dnwell`, `hvntm`, `hvtp`, `hvtr`, `lvtn`,
  `mf`, `ncm`, `nsm`, `pad`, `pwbm`, `pwde`, `pwell_rs`, `rpm`, `tunm`, `uhvi`,
  `vhvi`, `vpp`), `rpm.width.1` and `areaid_re.ongrid.1`. Since #461 the
  `capm`/`capm2` MIM capacitor rules and the `met4`/`met5`/`via3`/`via4`
  rules are **exercised** (the MiM overlay draws them) and pass; the official
  PDK deck additionally checks the two-adjacent-edge enclosures and `capm.2b`
  this curated deck lists under `unmodeled_rules`.
- `deck_scope` — `cap2m`, `capm`, `ct`, `difftap`, `li`, `licon`, `m1`, `m2`,
  `m3`, `m4`, `m5`, `npc`, `nsdm`, `nwell`, `poly`, `psdm`, `rpm`, `urpm`,
  `via`, `via2`, `via3`, `via4`, `x`: the DRM chapters this deck transcribes.
  Everything outside that list is outside what "clean" was measured inside.
- `rule_counts` — `{}`: the report names no per-rule violation counts (none
  were found).

### Item 4 is `met`, and what that compare did and did not ask

`status: match`, 27/27 nets, 59/59 devices, 4/4 pins, engine `klayout`
0.30.14, the layout's `klt extract` netlist vs. `reference.spice` (mechanically
translated from the schematic's own xschem netlist by
`layout/bin/gen-ldo-reference-netlist.py`, so both sides descend from the one
schematic). Cited record:
[`20261215-204244-e1483423`](../layout/ldo-core/reports/20261215-204244-e1483423/record.md)
(issue #461, the record `layout/ldo-core/reports/LATEST-LVS` names), extracted
from the same GDS as items 2, 3 and 11 (`layout/ldo-core/reports/20261215-204213-e1483423/ldo_core.gds`,
`sha256:17a62621…`, the record its `layout-record-id.txt` names). Since #461
the compare reads the pre-extracted netlist (`layout.netlist`), because the
pinned klt's GDS-direct path mis-combines the two stacked MiM classes
(klayout-tools#3019); so the envelope's `provenance.input.content_hash` — and
the manifest's pin — is the extracted netlist's hash (`f5b2ce87…`), and the GDS
is pinned on disk by `signoff/artifact-pins.json` against the layout record's
copy. The 59 devices are the 48 MOS, the 5 resistors (each folded chain folded
back into one element by `options.combine_devices`) and the 8 MiM elements
(the four capacitors, one element per MiM class). It replaces the earlier
`20261112-110237-820ba8b3` record (and the #127 and klt 0.2.0 records before
it), which stay in place as append-only history. Item 4 requires warnings-only
mismatches to be listed with the claim; there are twelve, all
`severity: warning`:

- One `device.bulk_reconciled` — the request added a `W` (bulk) terminal to the
  reference class `RES_XHIGH_PO` (5 instances) and tied it to reference net `0`.
  **That terminal's connectivity was asserted by the request, not read from
  the reference netlist**, so the resistor-body dimension of this compare is
  not independently verified.
- Three `device.geometry_not_compared` — `res_xhigh_po` and the two MiM classes
  `sky130_fd_pr__model__cap_mim` / `_mim_m4` are device classes whose
  `A`/`P` (and `L`/`W` for the resistor) parameters KLayout declares
  *secondary*, so they took no part in the compare: **geometry is not verified
  by this LVS beyond the compared `R` and `C`**, and could differ between the
  two sides by any amount.
- Eight `device.parameter_tolerated` — the capacitors' `C` differs from the
  schematic value by 0.0058 % to 0.0312 %, inside the request's
  `options.parameter_tolerance` of 0.1 %. The plates are sized on the 0.005 µm
  grid, so their drawn value reproduces the schematic value to within 0.04 %,
  never exactly. **The tolerance is a single number for the whole compare**, so
  the record's renderer scopes it: a `device.parameter_tolerated` entry on any
  non-capacitor class fails the record, and none is present — every other
  class compared exactly. A negative control (C_COMP perturbed by 2 %, 20× the
  tolerance) reports `mismatch` in the same record.
- One `topology` — the `pnp` device class has no counterpart on the other side,
  and no devices of that class were extracted either; not a real topology
  mismatch.

Two further questions the superseded klt-0.2.0 record could never ask, and
this klt-0.6.0 record now answers, both weakly:

- **`power_connectivity.status` is `"unchecked"`** — the field itself is no
  longer absent, but its own `reason` says why it still does not apply:
  `reference.form` is `"plain-element"`, whose reference netlist "carries its
  own power/ground pins and nets" that "take part in the ordinary compare"
  instead. Per the checklist, `"unchecked"` means "the question was never
  asked", not "verified" — the same reading the prior absence required, just
  now stated by the tool instead of inferred from a missing field. It is still
  why item 11 cannot lean on this report.
- **`body_verification.status` is `"verified"`**, with `device_count: 0` and
  no findings — this compare has no device class needing a body check to
  verify, so the field reports the (trivial) all-clear rather than being
  silent about the question.

The scope limit the #553 record carried — the schematic's four MiM capacitors
dropped from both sides — is closed: since #461 they are drawn (stacked-MiM
overlay) and stated in the reference as one element per MiM class at half the
schematic value, so the compare covers the whole schematic. What the compare
still does not ask is the overlay's electrical effect: plate-to-routing
coupling and the loop's behaviour with the real parasitics are not measured
by any record on the compact core (the post-layout leg is item 7's, and it
has not been re-cut on this layout).

### Item 5 Thermal evidence

The active December envelope reports the lower edges of the TS_CMP trip and cooling-interval brackets as `ts_cmp_trip_lower_c` and `ts_cmp_hysteresis_lower_c`. The manifest cites this file. [Active TS_CMP envelope](evidence/item5-thermal-20261203-230838-a15b6033-vout-30case-ts-cmp-comparator.sim.json)

That envelope tags the trip ≥125 °C and interval ≥0 °C floors as `thermal-comparator`, not `thermal`. The full `thermal` row also depends on the nominal trip/reset/interval grade (still FAIL) and on the rated-load bracket at ff/2.97 V, so it is a declared gap and can never read `met` from comparator floors alone. Two earlier December envelopes mis-scoped these floors and were never merged; they are not published. Their history stays in the PR revisions: commit `1dc5a22d` tagged the TS_CMP floors with the full `thermal` row, and commit `faa59739` additionally labeled them with the historical VOUT metric names `trip_temp_c` and `hysteresis_c`. Use this envelope for comparator evidence.

**Why `thermal` and `current-limit` are declared gaps, not graded rows.** Both rows carry a failing grade that this repo already computes, and neither is graded as a full row. The signoff rollup (`klt signoff`) grades a row only from a `klt sim`-shaped envelope, and a declared gap is a prose entry with no grade field. A gap is still the right home for the two rows, for these reasons:

- **`thermal`**: the nominal grade is FAIL (`measurements/build_characterization_report.py` `thermal_nominal_result`; trip/reset/interval 172.34/159.22/13.125 °C against 150/135/15 °C, DR-005). It is recorded as FAIL in the `thermal` gap text, in `measurements/characterization.md` (the `DR-005 nominal **FAIL**` rollup line) and in DR-008. The only envelope that could carry it as a graded field is a wrap of that nominal result, which no sim record produced, so minting one would present a rollup computation as simulation evidence. The comparator floors stay in `thermal-comparator`, which grades the 29 of 30 covered load/corner pairs and is not a stand-in for the row.
- **`current-limit`**: the grade is FAIL. The electrical clamp clause is graded as `current-limit-electrical`, which is `unmet` (issue #1069: solver diagnostics at 6 of 45 corners). Continuous-short survival needs a qualified assembly thermal envelope and recovery after fault removal, and neither exists as evidence, so that remainder has no value to grade.

**Reader's rule until a graded form exists.** Do not read an empty `failed_rows` as "no failing item 5 row". Read `declared_gaps` together with it: any gap whose text opens with a FAIL or PARTIAL grade is a recorded failure. Once the other failing rows are fixed, `failed_rows` will name only `thermal-comparator`, whose measurements pass, so the gap text is then the only place the Thermal FAIL is recorded.

Use the VOUT regrade for output turn-off and prepared-state recovery: [VOUT regrade](../sim/thermal/hysteresis/20261203-230838-a15b6033-vout-30case/result-regraded-024516.json)

### Item 6 is `met` — what it says, and the one thing it does not

Issue #203 minted this repo's first `klt yield` report and moved item 6
`unmet`/`wrong_kind` → **`met`** (`t1_met_count` 3 → 4 of 11). Issue #211 then
added the **deterministic negative control** the item's own text also asks for,
and item 6 now cites the report carrying it:
[`sim/mc-output-accuracy/klt-responses/20260927-093538-227be3e.yield.json`](../sim/mc-output-accuracy/klt-responses/20260927-093538-227be3e.yield.json),
summarised in
[`records/20260927-093538-227be3e.md`](../sim/mc-output-accuracy/records/20260927-093538-227be3e.md)
(it supersedes `20260927-030409-1a14401`, #203's report, which remains
committed). The verdict does not move — it was `met` before #211 and is `met`
now — but one of the two disclosures below closed, so this section is about
**one** remaining gap rather than two.

**What the report actually says**, over the same n=200 sample set the campaign
already committed (`20260925-131502-808cece`, seed `20260817`), against the
ratified 1.764–1.836 V Output window:

| | Reported |
|---|---|
| Empirical yield (Clopper-Pearson) | 100 % of 200 samples in window → **at least 98.1725 % at 95 % confidence** |
| Normal-fit yield (delta method) | 99.9968 % (CI 99.9911 %–100 %) |
| Normality (Anderson-Darling, 5 %) | `consistent` (A2\* 0.344 vs critical 0.787) |
| Capability | Cp 1.40797, **Cpk 1.34664** (CI 1.20651–1.48677) |
| Sigma-to-spec | **4.03992σ** (CI 3.61952–4.46032), limiting side `upper` |
| Sample size | **`sufficient`** — observed CI half-width 0.00913767 against the 0.01 target; `required_n` 183 |
| Negative control (#211) | **`detected`** — the seeded known-bad variant's own empirical yield is 0 % of 40 draws (CP CI 0 %–8.8097 %), an interval that does not overlap the nominal's 98.1725 %–100 % |

The "100 %" is deliberately not the headline. The tool refuses to print a bare
point estimate and says so in its own warning: with zero observed failures the
interval is bounded only from below, so *"at least 98.1725 % at 95 %
confidence, N = 200"* is the honest statement. The distribution-free
(empirical) and distribution-assuming (normal-fit) estimates agree, and the
normality verdict says the latter's assumption is not violated — which is the
useful part, since the two fail in opposite directions.

The nominal statistics involve no new simulation and no PDK access: `klt yield`
re-reads the per-sample values already committed in the campaign's response, and
what was missing for this item through #203 was never a measurement, only an
analysis of the right *kind* — see "How item 6 got here" below. The **negative
control** is the exception, and had to be: it is a second, deliberately degraded
campaign, and producing it meant really running ngspice against the pinned PDK.
See "The negative control, and what it found" below.

**The one thing `met` does not say: no yield claim was checked.** The payload
status is `reported`, not `pass`, and the report says why: *"no measurement
declared a `target_yield`, so no yield claim was checked — the estimates below
are reported, never failed"*. `klt signoff` accepts `reported` as passing on
exactly that ground (`docs/cli/signoff.md`: "no measurement declared a
`target_yield`, so nothing could fail"). **No `target_yield` is declared here
because `spec/target-spec.md` ratifies none** — this block's spec has no yield,
sigma or Cpk row, and a ratified table that deliberately carries no number is
left open rather than filled in by an agent (`CLAUDE.md`, "The spec is a
gate"). Picking, say, 99 % to make the row read `pass` would have been
inventing the standard and then grading against it. So read item 6's `met` as
*"statistical evidence of the required kind now exists, is sound, and is
pinned"* — not as *"the block met a yield target"*. Ratifying such a target is
a `spec/` decision record, not a manifest edit.

The remaining disclosure is also recorded in `signoff/artifact-pins.json`'s
item-6 note, so it travels with the pin rather than only with this prose. And it
is not a reading unique to this repo: the gap between what `klt signoff` grades
on a yield citation (the payload `status`) and what item 6's text actually asks
for is filed upstream as
[klayout-tools#2467](https://github.com/2AMLogic/klayout-tools/issues/2467) —
"`klt signoff` grades a yield citation on status alone, so an
admittedly-undersized campaign with no negative control renders T1 item 6
`met`". Whichever way that is resolved upstream, the honest statement about
*this* block is the one above, and it is written here rather than left to be
inferred from a `met` token.

**What CI now re-hashes for this item changed too.** A `klt yield` report
carries no `provenance` block, so `klt signoff` hashes the *samples document*
the report names (`report["samples"]`) and uses that both for the citation and
for the staleness pin. `sim/bin/yield-run.py` therefore invokes `klt yield`
from inside `klt-responses/`, so the `samples` field is a bare filename the
grader resolves report-relative. Since #211 that document is not the campaign
response itself but the **derived sample-set document**
`20260927-093538-227be3e.samples.json` (see below), so the manifest pin for
item 6 is that document's sha256 (`sha256:82988e25…`). Both campaign responses
underneath it, and both netlist snapshots, are re-hashed on disk by `check.sh`
as unpinned second claims — and the two responses are additionally cross-checked
against the derived document's own `provenance` block, so the pin cannot be
re-pointed at a different pair of runs than the report analysed. See
"Freshness, and the two independent places it is pinned" below.

#### The negative control, and what it found

Item 6's text asks for "a recorded seed, sample count, **a deterministic
negative control**, and results combined with (not instead of) process
corners". The seed and sample count were always recorded (`20260817`, N=200),
and the mismatch campaign has always sat alongside — not instead of — the PVT
matrix under `sim/*/`. Through #203 the negative control did not exist, and the
report said so in a run-level warning: *"this campaign has no seeded, known-bad
variant demonstrating that the statistics above can actually detect a degraded
design"*. Issue #211 built one. **That warning is gone from the cited report**,
and the only run-level warning left is the `target_yield` one above.

**What was deliberately broken, and why that.** The control is
[`sim/mc-output-accuracy-negctl`](../sim/mc-output-accuracy-negctl/experiment.json):
the nominal bench *verbatim* — same testbench schematic (referenced, not
copied), same tt_mm/27 °C/V<sub>IN</sub>=3.3 V mismatch point, same #164 `uic`
initial-condition contract, same `vout_ss` measurement, same **unrelaxed**
ratified 1.764–1.836 V window, same seed — with exactly one declared defect: the
feedback divider's top leg `XR_FB_A` lengthened 180 µm → 198 µm (+10 %).

That choice is the point of the exercise, so the reasoning is on the record
rather than implied. A divider ratio error is *the* canonical accuracy defect
for an LDO and is precisely what a ratified ±2 % Output row exists to catch, so
a control that this window failed to reject would be indicting the window. The
divider is three nominally identical `res_xhigh_po` legs tapping FB at 2/3 of
V<sub>OUT</sub>, so +10 % on the top leg moves the ideal regulation point
1.2 V·3/2 = 1.8 V → 1.2 V·558/360 = **1.86 V**: +3.33 %, i.e. 1.67× the ratified
window. The magnitude is deliberate in *both* directions — large enough that a
statistic with any detection power must reject it, small enough that the loop
still regulates so every draw stays measurable and the control tests *detection*
rather than producing an avalanche of `errored` samples. It degrades the design
(the on-chip divider), not the testbench stimulus. And it does not depend on
resistor-family mismatch being sampled — `klt sim` reports resistor mismatch as
`unconfirmed` for sky130 — so the defect is deterministic and the only
stochastic ingredient is the same MOS mismatch the nominal campaign draws.

**How it is expressed.** As a `netlist_patch` block in the control's own
manifest: an exact-string substitution with an **asserted occurrence count**,
applied by `sim/bin/mc-run.py` to the netlisted deck between xschem and
`klt sim`. `design/ldo_3v3in_1v8out.sch` is untouched — it stays the single
source of truth for the design under test — and no frozen duplicate of it is
introduced to rot alongside. If the divider in the real design ever changes, the
count stops matching and **the campaign refuses to run** rather than quietly
sampling an undegraded circuit and reporting it as a negative control.

**What it found.** `detected`.

| | Nominal (campaign of record) | Negative control |
|---|---|---|
| N | 200 | 40 |
| Mean `vout_ss` | 1.801568 V | **1.860065 V** |
| Std dev | 8.5229 mV | 8.8530 mV |
| In the ratified window | 200 / 200 | **0 / 40** |
| Empirical yield (Clopper-Pearson, 95 %) | ≥ 98.1725 % | ≤ 8.8097 % |

The two exact intervals do not overlap, which is what `detected` means — a gap
too large to be sampling noise, not merely a lower point estimate
(`docs/cli/yield.md#negative-control`). The control's mean sits 24.07 mV, or
2.72 σ of its own spread, above the window's upper edge, and its σ is within
4 % of the nominal's: the defect moved the distribution without deforming it,
which is the behaviour a divider ratio error should produce and a sign the
control is testing what it claims to.

**So: these statistics can reject a degraded design of this block.** That is
now a measurement, not an assumption — which was the entire point of the
clause. It bounds the claim narrowly and honestly, though: it shows the
`vout_ss` window catches a **mean shift** of this size. It says nothing about
sensitivity to a defect that widens the *spread* without moving the mean, and
nothing about how small a mean shift this statistic could still resolve. A
`not_detected` result would have been an equally reportable finding; this one
simply is not that.

**One confound, measured rather than waved away.** The campaign of record ran on
the EC2 batch fleet (`engine_version` 42, Linux x86_64). The control could not:
`klt sim --backend batch` has no resolvable submit credential on this host
(`aws sts get-caller-identity --profile batch-runner-submit` → `NoCredentials`),
so it ran locally on ngspice 47 / Darwin arm64. An executor difference sits
underneath any control-vs-nominal comparison, so it gets its own committed
campaign:
[`sim/mc-output-accuracy-engine-check`](../sim/mc-output-accuracy-engine-check/experiment.json)
runs the nominal bench **undegraded** — a netlisted deck byte-identical to the
campaign of record's committed snapshot — at the same point, same seed, on the
host and engine that produced the control. Result: mean 1.800071 V (σ 8.4753 mV,
40/40 in window) against the campaign of record's 1.801568 V (σ 8.5229 mV). The
executor's own contribution to the mean is **−1.50 mV**; the seeded defect's is
**+59.99 mV**, **40×** larger. The σ agree to within 0.6 %.

Two smaller findings fell out of that cross-check and are worth recording:

- **The seed contract does not survive an engine change.** On byte-identical
  decks with the same seed, per-sample values differ by ±6–12 mV (mc0: 1.797838
  vs 1.807250 V; mc1: 1.798959 vs 1.790570 V). The two engines do not reproduce
  each other's per-instance AGAUSS draws, so the sample sets are **independent
  draws from the same distribution**, not a paired series — which is exactly why
  the comparison above is made distribution-to-distribution.
- **A PDK-provenance bug in this repo's own harness, now fixed.** `klt sim`'s
  request names `models.lib` by a relative path, so `klt` resolved the PDK root
  itself, and `mc-run.py` passed it no `PDK_ROOT`. On this host that meant
  `mc-run.py` verified `~/.volare/sky130A` against `sim/pdk.json`'s pin and
  recorded `matches_pin: true` while `klt sim` actually read `~/.ciel/sky130A` —
  a different open_pdks build whose `models_fet.spice` is not byte-identical to
  the pinned root's. A record naming a commit the simulation never read is a
  false provenance claim, and for a negative control it would have meant the
  control and the nominal differing by model build as well as by the declared
  defect. `mc-run.py` now passes `PDK_ROOT` explicitly **and** asserts after the
  run that `klt`'s own `provenance.pdk.version` names the pinned commit, so this
  fails loudly instead of silently. All three campaigns above record
  `open_pdks c6d73a35…`, the pin. (Measured aside: re-running against the pinned
  root reproduced the other build's values exactly, so the divergence was
  immaterial *to this measurement* — the provenance claim was wrong, the numbers
  were not. That is luck, not a reason to leave it unfixed.) Filed generically
  upstream as
  [klayout-tools#2564](https://github.com/2AMLogic/klayout-tools/issues/2564).

**Why the analysed artifact is a derived document.** `klt yield` reads a
`negative_control` from either input shape it accepts, but `klt sim` has no
request-side field for one and never emits one on its response rollup — so a
`klt sim` response can carry a negative control only if a committed response is
hand-edited, which this repo's append-only `sim/` discipline forbids outright.
`sim/bin/yield-run.py --negative-control` therefore mints a **sample-set
document** carrying both campaigns' own per-sample values, and `klt yield`
analyses that. Nothing in it is a new number: every value is copied out of a
committed `klt sim` response by the same rule `klt yield` applies to a sim
report itself. That copy is not taken on trust either — the runner re-runs
`klt yield` directly over the nominal response alone and requires the nominal
`distribution`, `capability`, `sample_size` and `yield.empirical` blocks to be
**byte-equal**, aborting rather than recording on any difference. The cited
record reports that check as `IDENTICAL`. The tool gap behind the whole
arrangement is filed generically upstream as
[klayout-tools#2563](https://github.com/2AMLogic/klayout-tools/issues/2563).

#### How item 6 got here

Issue #127 set out to re-point item 6 at a fresh, non-`provenance.input: null`
Monte Carlo envelope the same way it re-pointed item 4, and found the campaign
itself had moved, not just its provenance metadata. The record this manifest
cited until now, `20260825-083111-4cb27f8` (`status: fail`, 177/200), is
**twice superseded** — `20260925-110312-8280915` supersedes it and
`20260925-131502-808cece` supersedes that, each by its own record's
`Supersedes` field — so it had stopped being this block's campaign of record
before this change, and `measurements/characterization.md`'s Output row
already cited `808cece`. The three candidates:

- **`20260825-083111-4cb27f8`** (klt 0.2.0, `status: fail`, 177/200) — the
  outgoing citation. Unpinnable by the manifest (`provenance.input: null`),
  and measured by the bench issue #164 later showed was handing 11–12 of its
  200 mismatch draws a start state that is not a circuit state. Its 177/200
  is a bench artefact, not this block's statistical result.
- **`20260925-110312-8280915`** — an intermediate klt 0.6.0 re-run: `klt sim`
  grades it `status: error` (185 pass / 12 fail / 3 error of 200). Citing it
  would have held `klt signoff`'s graded reason at `check_failed` — but only
  by pointing signoff at a record its own successor replaces. Citing a
  superseded record to keep a reason token steady is the opposite of a
  freshness pin, and `sim/README.md`'s append-only discipline exists so the
  *current* record is always identifiable, not so an old one stays quotable.
- **`20260925-131502-808cece`** — the current record, and the one now cited:
  `status: pass`, 200/200, `vout_ss` mean 1.80157 V inside the ratified
  1.764–1.836 V window, 3σ window [1.776, 1.82714]. Its
  `provenance.input.content_hash` is real, so the manifest pins it directly.

**What changed and what did not, at that point.** Item 6 was `unmet` before
#127 and was still `unmet` after it; `t1_met_count` stayed 3 and `tier` stayed
`null`. The one field that moved in `records/t1-tier-report.json` was item 6's
`reason`:
`check_failed` → `wrong_kind`. Per `docs/cli/signoff.md`, `check_failed`
means the cited check ran and failed; `wrong_kind` means the cited check did
not fail on its own terms but is not the kind this item asks for. Both
sentences are true of the respective records, and the new one is the more
informative statement of where this block stood at that point: **a passing
n=200 campaign with no yield report over it**, where before it was a failing
campaign measured on a bench with a known, since-fixed defect. `wrong_kind`
there meant "the gap is the missing `klt yield` report", not "the wrong file
got cited" — and that reading is what issue #203 then acted on.

That interval is worth keeping on the record rather than folding away: issue
#127's own acceptance criteria asked for item 6's verdict to be unaffected by
the re-pointing, and it was — but its reason token was not, and no citation of
a *current* record could have left it unchanged. Naming the gap precisely is
what made it closable: the missing piece was an analysis of the committed
samples, not a new campaign, and #203 closed it without running a single new
simulation. The campaign response `20260925-131502-808cece` is still the
evidence underneath item 6; it is now cited *through* the yield report rather
than directly, and still pinned on disk by `check.sh`.

### Item 7 has a passing record that this manifest declines to cite

Issue #142 closed the last blocker under "What would move the needle" item 2:
`layout/bin/gen-ldo-blocks.py` now draws sky130's `hvi` (75/20)
voltage-domain marker on every MOS block, so `klt extract --pdk` binds the
schematic's own `sky130_fd_pr__{n,p}fet_g5v0d10v5` models instead of
substituting the 1.8 V core flavour. The resulting record,
[`20260924-181248-50554fe`](../sim/pex-post-layout/records/20260924-181248-50554fe.md),
reports `status: pass, passed: 135, failed: 0, errored: 0` — the erroring
this section previously said had to stop has stopped.

**It was not cited then, on purpose**, for two reasons:

- **The `pass` was ungraded.** `tb_pex_post_layout.request.json` declared no
  limits on any of its three measurements, so `klt pex` graded every `delta[]`
  row against nothing; `pass` meant only "both legs produced a number", not
  "the extracted values agree with the schematic values".
- **The full-load rows were non-physical.** 44 of the 45 full-load corners
  returned a *negative* extracted `VOUT` at 50 mA — the spread ran from
  +1.6 V (`ff/3.630V/-40C`, the one non-negative row) down to −61.9 V
  (`ss/3.300V/-40C`), median |delta| 385 %, max 3543 % — attributed at the
  time to `gen-ldo-blocks.py` drawing every net, power rails included, as a
  0.30 µm met1 signal trunk. Tracked as #154.

**Update (issue #154): the first reason is closed, the second is not — and
its cause turned out not to be this repo's.** The current record,
[`20260924-230726-a947aa8`](../sim/pex-post-layout/records/20260924-230726-a947aa8.md),
was cut against a layout whose `VIN`/`VOUT` are strapped, spec-sized power
rails rather than 0.30 µm signal trunks (still DRC-`clean` and LVS-`match`),
and against a request that now declares limits on all three measurements. Its
verdict is `status: fail` (39 passed / 96 failed, exit 3): it grades, and it
does not pass.

The full-load rows are still non-physical — **45 of 45** corners now return a
negative extracted `VOUT`, median −5.141 V. Extracting the before and after
GDS with `--parasitics` and reading the per-level breakdown shows why the
routing fix could not have moved it: **98–99 % of the modelled per-net
resistance is the li1 term** (`VOUT` total 165 901 Ω → 154 538 Ω, of which
165 467 Ω → 153 677 Ω is li1), and the metal levels the layout flow controls
are under 1 % of the total — and went *up* when the rails were strapped onto a
second level, because the model sums levels in series. The lumped-R model
reduces each level's merged geometry to one equivalent rectangle, so N
parallel device fingers read as one N-times-longer series wire. Both facets
are filed at the tool, generically, per `CLAUDE.md`'s friction protocol:
[klayout-tools#2391](https://github.com/2AMLogic/klayout-tools/issues/2391)
(cross-confirmed, not re-filed) and
[#2458](https://github.com/2AMLogic/klayout-tools/issues/2458). Full evidence:
`sim/pex-post-layout/README.md`, the 2026-09-24/#154 update.

So item 7 remains *substantiable in kind but not in substance*, and the
blocker has **moved out of this repo**: there is no longer a known layout
change that would make those rows physical at this `klt` pin. Citing a row
over non-physical numbers is exactly the failure mode the items-1/2/9/10 note
below refuses ("a `MET` row the tool has no basis to object to and that would
mean nothing"), and `CLAUDE.md`'s "no claim without a testbench" rule reads the
same way. The citation should move when a `klt` build whose parasitic-R model
can distinguish the two GDS files above produces a record whose full-load rows
are physical — not before. That is tracked as **#162**, blocked on the two
upstream issues. *(2026-11-20, issue #690: #162 and #583 have since closed;
the closed #2391/#2458 filings are history, and the per-net reason census
named two further upstream gaps, 2AMLogic/klayout-tools#6964 and #6899 — see
"What would move the needle" item 2. 2026-12-21: both have since closed as
**completed** — #6964 on 2026-11-23 and #6899 on 2026-11-24. 2026-12-25,
issue #1033: the recheck on a build carrying both changes has run (`klt`
0.10.10, compact-core GDS), and `VIN` and `VOUT` are still not
graph-derived; with all four build caps raised the extraction did not finish
in 6000 s. Item 7 now waits on the open upstream filing
[klayout-tools#11173](https://github.com/2AMLogic/klayout-tools/issues/11173).
Evidence:
`sim/pex-post-layout/diagnostics/20261225-100407-a892db98-rgraph-recheck/`.
Until a record shows `VIN` and `VOUT` graph-derived and a physical extracted
`VOUT` on all 45 full-load rows, item 7 stays `unmet` and this manifest keeps
its current citation.)*

### Item 8 is `met`, and what that verdict does and does not say

`measurements/characterization.md` is the one aggregated, current,
per-spec-row rollup this item asks for, and it names the `sim/<slug>/records/`
(or `layout/ldo-core/reports/`) evidence record behind every verdict. It is
generated by `measurements/build_characterization_report.py`, never
hand-edited, byte-reproducible against an unchanged tree, and carries its own
`--check` mode.

The report grades **8 FAIL, 5 PASS and 3 N/A**. Dropout,
Load regulation, Load transient, PSRR, Startup/soft-start, Thermal and
Stability fail. Output, Line regulation, Iq, Enable / shutdown and Area pass (Iq moved
FAIL → PASS with issue #1067: record `20270102-005859-9e952efb`, 45/45 corners
on the current schematic, full-load Iq 21.6 to 29.3 µA against 30 µA; Area moved
FAIL → PASS with issue #461: the compact core measures 0.084136 mm² with every
capacitor drawn; the ratified row is unchanged).
Current limit fails: in `20261229-164230-eb246de5` (issue #1069) 39 of 45
corners pass, and 6 are non-passing on ngspice solver diagnostics with no
measurement outside its bound. Continuous-short survival also remains
unqualified.

Thermal grades DR-005 nominal FAIL, comparator bounds PARTIAL (29/30 resolved).
At tt/3.30 V both loads miss the 150/135/15 °C trip/reset/interval targets.
At ff/2.97 V the 36 Ω trip remains unresolved through 180 °C. [December regrade](../sim/thermal/hysteresis/20261203-230838-a15b6033-vout-30case/result-regraded-024516.json)

`Output` moved FAIL → PASS with issue #164, and the move is a *bench* fix, not
a result getting better: no ratified bound was touched and
`design/ldo_3v3in_1v8out.sch` is unchanged. #164 measured that the
`mc-output-accuracy` bench's unconstrained operating-point solve was handing 12
of its 200 mismatch draws a start state that is not a circuit state — `FB`
hundreds of volts *above* the `VOUT` node that is the only thing feeding it
through a passive divider — and that with any physically realizable initial
condition all 200 draws regulate inside the ratified ±2 % window. See
`design/README.md` → "#164".

`Line regulation` moved FAIL → PASS with issue #196, on the same footing and
for a closely related reason: no ratified bound was touched and
`design/ldo_3v3in_1v8out.sch` is unchanged. That bench drove `EN` at the corner
runner's `'vsup'` label while its own `VVIN` was `alter`-ed 2.97–3.63 V *inside*
every corner, so the VIN = 3.63 V point of every `*_2.97v` corner ran with `EN`
0.66 V **below** VIN — the enable-headroom geometry #187 root-caused on
`sim/dropout-vs-load`, against shutdown clamps whose sources are VIN. With `EN`
at the instantaneous VIN the full 45-corner matrix is 45/45 PASS (worst
0.595 mV/V at 1 mA, 0.368 mV/V at 50 mA against the ratified 5 mV/V), and the
superseded record's five FAILs were exactly the `*_125c_2.97v` column. See
`sim/README.md` → "#196".

`Enable / shutdown` moved PASS → FAIL with issue #945, and the move is a
*currency* correction rather than a result getting worse or a bound moving: the
rollup had not been regenerated since four November campaign records landed, so
it still published the superseded August record's 45/45 PASS. The row cited
`sim/enable-shutdown/records/20261124-042548-d0bee518` after #945, which records nine solver failures
under the #171 gate across 45 corners on volare `c6d73a35`, and since issue #1034 cites
`sim/enable-shutdown/records/20261226-102236-2fae481c7` (41/45 corners, four solver failures, ciel
`f6eeac7d`). The bounded
shutdown-Iq and leakage measurements all met their limits in both records. The same regeneration
re-cites Load transient, PSRR and Stability on their November records behind
unchanged FAILs (Load transient reads `STALE`, because that record ran on a DUT
whose `XR_CZ` differs from the current schematic); see
`measurements/characterization.md`.

`Enable / shutdown` moved FAIL → PASS with issue #1050, again on that footing:
no ratified bound, DUT or `experiment.json` bound changed. The #1034 record's
four gate failures were attributed on that record's own netlists, and three of
the four were caused by the five-clamp seed itself. The testbench's IC_SEED
`.nodeset` card now also seeds the disabled state's two pseudo-grounds and its
sense taps, and the re-run record
`sim/enable-shutdown/records/20261226-145358-33c32880` is 45/45 corners PASS
with no `SOLVER_DIAGNOSTIC_MARKERS` line in any stored log. The bounded values
match the superseded record at its print precision. See
`sim/enable-shutdown/diagnostics/issue-1050/README.md`.

Item 8 is also the only T1 item a `generic` envelope may satisfy. Every other
item rejects `"kind": "generic"` outright, so this hand-rolled wrapper cannot
be pointed at items 3–7 to make their rows go green.

### Item 11 is `met` — what it says, and what it does not

Item 11 went `unmet`/`no_evidence` → **`met`** (`t1_met_count` 4 → 5 of 11)
when issue #112's `klt erc` supply spec landed. The manifest entry is a
**list** of two citations, the compound shape `klt signoff` grades this item
from:

1. `layout/ldo-core/reports/20261215-211016-593dd3e0/erc_supply.json`. This is
   the `klt erc` run of `layout/ldo-core/erc-supply-spec.json` against layout
   record `20261215-204213-e1483423` (issue #461). `erc_status` is `clean`.
   `VIN` and `0` are both declared `kind: supply` and each resolves to exactly
   one electrical island. Both `ties[]` are checked, none skipped as
   degenerate. The record's four falsification controls each fire the rule
   the clean verdict claims the absence of (`record.md` there).
2. `layout/ldo-core/reports/20261215-204244-e1483423/lvs.json`, item 4's own
   report, `status: match`, with `VIN` and `0` both paired in
   `net_correspondence` against the schematic-derived reference.

The ERC part is pinned to the GDS hash (`sha256:17a62621…`); the LVS part is
pinned to the extracted netlist's hash (`sha256:f5b2ce87…`) and names the
same layout record, whose GDS copy it carries byte-identical: the ERC run and
the LVS compare are provably about the same layout revision.
`input_verified: true` — the grader re-hashed that GDS itself, which works
from any checkout because `run-ldo-erc-flow.sh` records repo-relative paths.

What it does **not** say:

- **One tie rests on an assertion.** sky130 NMOS sit in the native
  p-substrate and this stream draws no pwell, so `substrate_tie` declares the
  region as `well_boxes` (klayout-tools#2255). The grader reports it
  separately (`ties_checked_by_well_assertion: erc.missing_tie:["substrate_tie"]`).
  The box is re-derived from the GDS before every run, and control C1 moves it
  off its tap and gets `erc.missing_tie`. It is still the caller's word about
  where the substrate is.
- **Connectivity, not robustness.** The block draws exactly one substrate tap
  and one n-well tap across ~0.44 mm (the compact core; ~2.4 mm before #461). Item 11 asks whether each region's tap
  reaches its net. It asks nothing about tap density or latch-up.
- **The antenna half is `clean_partial`**, not `clean`. Declaring met3 (which
  #154's VIN rail is drawn on) adds 18 gate × met3 pairs that `klt` has no
  sky130 limit for, so they are skipped as `missing_antenna_limit`; since #461
  the met4/met5 pairs join them (the MiM overlay draws those levels, and a
  supply's outer plate is strapped to them, so they had to be declared).
  Item 11 does not grade antenna (klayout-tools#1994). The grader carries the
  skip list in the citation's `coverage_qualification` rather than hiding it.
  The large plates sit on exactly the levels whose limits are skipped, so the
  antenna question for the nets they join is the part this run does not answer.
- **The MiM capacitors are carved out as device bodies.** `klt erc` traces
  conductors with no device recognition (klayout-tools#2183), and a MiM unit's
  via array sits on the capm top plate above the dielectric: with via3 declared
  met3↔met4, the first #461 run read every capacitor as a short between its
  plates (the gate net `CL_CMP,TS_CMP,VIN` carried VIN's whole metal area and
  an antenna ratio of 113 on li1 against a limit of 75). The spec's `devices[]`
  now declares `89/44` (capm) on the met3 role and `97/44` (capm2) on met4,
  which subtracts each top plate's footprint from the bottom plate under it —
  exactly the area the dielectric separates — and the plates read as separate
  terminals. `provenance.devices` in the cited envelope records all three
  carve-outs (`poly_res`, `mim_cap_m3`, `mim_cap_m4`).
- **Not IR-drop or EM.** `klt power` stays outside this item by design; see
  the current-density note in `layout/README.md`.
- **`power_connectivity` in the LVS part is still `"unchecked"`** (see item 4
  above). `unchecked` would fail item 11 for a digital block that cites a
  PDN. With no PDN cited, the grader instead requires every declared supply
  to be paired in the LVS `net_correspondence`, and `VIN` and `0` both are.

### Items 1, 2, 9 and 10 are graded from tool-produced envelopes

Until issue #423 these four were left uncited on purpose: with klt 0.6.0 the
grader only asked whether *some* passing envelope was cited, so a citation
could not be topical. klayout-tools#2718 made the envelope **artifact-anchored**
(it pins the audited artifact by path and content hash; the row is `met` only
while the artifact still re-hashes to the pin) and #2844/#4188 added
`klt signoff --attest`, which *derives* the status from mechanical checks
instead of the author's assertion.

- Items 1, 9, 10: a versioned inventory `signoff/evidence/itemN-inventory.json`
  and the envelope `itemN-attestation.generic.json` produced from it.
- Item 2: `--attest 2 --input <GDS>`; the envelope pins the GDS bytes.
- `signoff/artifact-pins.json` pins each (item 1 as an input *set*, recomputed
  by `verify-pins.py`), and `check.sh` stage 1b re-runs `klt signoff --attest N
  --check`, so inventory, artifact or check-outcome drift fails CI. Commands
  marked `local_only` are skipped there and carry their committed outcome.
- Re-mint after a legitimate change: `klt signoff --attest N --inventory … -o …`
  (item 1 needs the klt batch backend or xschem ≥ 3.4.5), then re-pin and
  `bash signoff/check.sh --write`.

### Attested hygiene files: a content edit is drift

Item 10's inventory
([`evidence/item10-inventory.json`](evidence/item10-inventory.json)) carries a
`hygiene` list of root-level docs and the CI workflows (`ci.yml`, the
`pdk-smoke.yml` it calls, and the `pdk-smoke-on-demand.yml` label entry point
that calls it too), and this document states
the item above as those files **existing**. The tool is stricter than that
wording. `klt signoff --attest` stamps a `content_hash`
onto every inventoried file, and `--check` diffs the whole fresh envelope
against the committed one (excluding only the producing build's version
strings). So **any byte change to any inventoried hygiene file is attestation
drift**, and the branch that makes it must carry a re-minted
`item10-attestation.generic.json` or stage 1b fails:

```
signoff/check.sh: item 10 attestation drifted -- re-mint with klt signoff --attest 10
```

Nothing about this is specific to `README.md`. In practice the file it bites is
`sim/README.md` — the sim-harness design log, and the most-edited prose file in
the repo: all six re-mints of the item-10 envelope between 2026-11-05 and
2026-11-14 were driven by it, and every one was *reactive*, landing after a red
`T1 tier report` job had already cost a CI round trip (issue #579).

`npm run check:ci` now catches it before the push.
`signoff/check-attested-hygiene.sh` compares each inventoried hygiene file's
sha256 against that path's `content_hash` pin in the committed
`item10-attestation.generic.json` — an exact envelope-vs-tree comparison, so
any byte change, any deleted inventoried file, and any inventoried file with
no pin in the envelope fail the guard with the path named, until the envelope
is re-minted against the current tree. It reads the hygiene list out of the
inventory at runtime (it holds no copy of that list, so a path added to the
inventory is covered the day it is added) and the klt pin out of
`signoff/check.sh`. It needs only `python3` — no klt, no network, about a
second — and carries a `--self-test` fixture suite that `check:ci` runs
before the check itself. It checks only that one question — whether the
envelope describes the tree; whether a re-mint is *correct* is stage 1b's
job, authoritatively.

The re-mint, from the repo root:

```bash
uvx --from klayout-tools==0.9.0 klt signoff --attest 10 \
  --inventory signoff/evidence/item10-inventory.json \
  -o signoff/evidence/item10-attestation.generic.json
```

Commit the re-minted envelope in the same branch as the edit that caused it.

Narrowing the inventory so prose docs were attested by presence rather than
content hash would change what this block attests, so it is **not** something
to reach for here — it needs its own decision record under `spec/`. It is also
not expressible in `klt` today: inventory entries are bare path strings with no
per-entry options, and `_file_check()` always stamps a `content_hash`. Filed as
a capability gap on the tool
([klayout-tools#5615](https://github.com/2AMLogic/klayout-tools/issues/5615)).

### Item 9's pins are checked against `sim/pdk.json`, not just each other

`sim/pdk.json` is the harness's authoritative declaration of the PDK
(`variant`, `open_pdks_commit`) and toolchain (`tools`) every simulation
record is pinned against. Item 9's evidence hardcodes the same values in
two more places — the inventory's `pins` and the `{"check": "pin"}` entries
of the attested envelope — and `klt signoff --attest 9 --check` only compares
the inventory with the envelope: it never reads `sim/pdk.json`. Until issue
#780 nothing compared the two sides, so a PDK re-pin could move
`sim/pdk.json` while the envelope kept attesting the old revision, with CI
green the whole way. The tool-pin migrations (#639 `xschem`, #645 `ngspice`)
touch the same `tools` object and would hit the identical blind spot.

The item 9 row above restates no pin value; it links to the envelope
([`evidence/item9-attestation.generic.json`](evidence/item9-attestation.generic.json))
so there is no prose copy to keep in step (issue #972, reversing the README
parity #780 added).

`signoff/check-item9-pins.py`, in `npm run check:ci` and `check.sh` stage 1,
fails unless the three machine-readable sources agree. When `sim/pdk.json`'s
pin moves, the same branch must:

1. update `pins` (and, if the host tooling disclosure moved, the cold-start
   `description`) in
   [`evidence/item9-inventory.json`](evidence/item9-inventory.json);
2. re-mint the envelope:

   ```bash
   uvx --from klayout-tools==0.9.0 klt signoff --attest 9 \
     --inventory signoff/evidence/item9-inventory.json \
     -o signoff/evidence/item9-attestation.generic.json
   ```

3. re-pin `artifact-pins.json` and `block-manifest.json` for the re-minted
   envelope and regenerate the verdict of record with
   `bash signoff/check.sh --write`.

### The T1 headline in the root README is checked, not asserted

`README.md`'s evidence-ladder headline — the `### Where this block sits on the
evidence ladder: **T1 <met>/<total>, tier: <tier>**` line — claims of itself
that it "is not prose" and that CI makes it "fail rather than go stale". Until
issue #579 nothing compared it with `signoff/records/t1-tier-report.json`, and
it sat four items stale.
`signoff/check-t1-headline.py`, in `npm run check:ci`, now recomputes
`met`/`total` from the record and fails on a mismatch.

The denominator is the number of `items` entries carrying a **numeric** `id`.
The record also holds trailing entries with `id: null` — those are the T2/T3/T4
*tier* rows, not T1 items — so the correct total is 11, not the file's 14
entries. When a re-grade (`bash signoff/check.sh --write`) moves either number,
update the README headline in the same branch.

### Freshness, and the two independent places it is pinned

**Every one of the six citations now carries a manifest `content_hash`**
(item 11's compound entry pins both of its parts).
Items 4 and 6 were the two that could not: both were produced by `klt` 0.2.0,
which wrote `provenance.input: null`, and a manifest pin against an envelope
that claims no input hash renders the item `unmet`/`stale_evidence` — a false
negative, not a stronger claim. Issue #127 re-pointed both at klt 0.6.0
records whose `provenance.input.content_hash` is real (see "Item 4 is `met`"
and "Item 6 is `met`" above), so the manifest now pins
items 3, 4, 6, 7, 8 and 11 — all of them.

Item 6 is pinned by a different mechanism since issue #203 re-pointed it at a
`klt yield` report: a yield report carries no `provenance` block, so
`klt signoff` hashes the *samples document the report names* and uses that for
the citation and the pin alike (`docs/cli/signoff.md`). It is the one citation
here whose `content_hash` the grader computes by reading a file rather than by
quoting an envelope's claim — so for this item the two checks below agree by
construction (`input_verified: true`), and the independent on-disk claims are the
other item-6 rows instead. Since issue #211 the hashed document is the *derived
sample-set document* rather than the campaign response, because a
`negative_control` cannot be carried on a `klt sim` response at all — see "The
negative control, and what it found" above.

The manifest pin is the weaker of the two checks, though, and it did not
replace the stronger one. `klt signoff` grades a manifest pin against the
*cited envelope's own* claim about its input and never opens the artifact
(items 6 and 11 excepted, which the grader re-hashes itself), so **all
fourteen artifacts behind all six citations are also pinned in
`signoff/artifact-pins.json` and re-hashed on disk by `check.sh`**:

| Item | Artifact re-hashed by CI | Hash claim cross-checked against |
|---|---|---|
| 3 | `…/20261215-204213-e1483423/ldo_core.gds` | envelope `provenance.input.content_hash` + manifest pin |
| 4 | `…/20261215-204244-e1483423/ldo_core.extract.spice` | envelope `environment.layout_sha256` + manifest pin (since #461 the compare hashes the extracted netlist) |
| 4 | `…/20261215-204244-e1483423/ldo_core.gds` | on-disk only: the layout record's GDS copy, byte-identical to the one items 2, 3 and 11 pin |
| 4 | `…/20261215-204244-e1483423/reference.spice` | envelope `environment.reference_sha256` |
| 6 | `…/klt-responses/20260927-093538-227be3e.samples.json` | the samples document the cited `klt yield` report names + manifest pin (no envelope claim to cross-check — a yield report makes none) |
| 6 | `sim/mc-output-accuracy/klt-responses/20260925-131502-808cece.json` | derived sample-set document `provenance.nominal.sha256` |
| 6 | `sim/mc-output-accuracy/netlist-snapshots/20260925-131502-808cece.spice` | campaign envelope `provenance.input.content_hash` (== `environment.netlist_sha256`) |
| 6 | `sim/mc-output-accuracy-negctl/klt-responses/20260927-092313-227be3e.json` | derived sample-set document `provenance.negative_control.sha256` |
| 6 | `sim/mc-output-accuracy-negctl/netlist-snapshots/20260927-092313-227be3e.spice` | negative-control envelope `provenance.input.content_hash` — the DEGRADED deck |
| 7 | `…/20260825-123551-3b4e121/ldo_core.gds` | envelope `provenance.input.content_hash` + manifest pin |
| 7 | `sim/pex-post-layout/netlist-snapshots/20260825-125102-3b4e121.pex.extract.spice` | envelope `extraction.netlist_sha256` |
| 8 | `measurements/characterization.md` | envelope `provenance.input.content_hash` + manifest pin |
| 11 | `…/20261215-204213-e1483423/ldo_core.gds` | ERC envelope `provenance.input.content_hash` + manifest pin (part 1) |
| 11 | `…/20261215-204244-e1483423/ldo_core.extract.spice` | LVS envelope `environment.layout_sha256` + manifest pin (part 2) |

Neither half is redundant: the manifest pin is what the *grader* (and the
fleet roll-up that consumes this manifest) can verify without this repo's
cooperation, and the on-disk re-hash is what keeps two hand-written files
from merely agreeing with each other.

### Disclosures the claimant owes, not the grader

- **Item 3's DRC coverage** is *reported* by `klt signoff`, never graded — see
  the item-3 section above for all five fields, including the two the artifact
  does not carry.
- **Item 7's `body_bias`** is likewise reported and not graded: a `klt pex`
  citation whose `body_bias.status` is `"unbiased"` still renders `met`, and a
  resimulation of an unbiased extracted netlist is physically wrong rather than
  merely imprecise. This repo's `pex` envelope carries **no `body_bias` block
  at all** (klt 0.2.0 predates it), which per the checklist means "this
  artifact made no body-bias statement", never "every device body was biased".
  Moot for the *cited* run — it errored on all 135 rows, so there are no
  post-layout numbers to qualify — but it must be stated with any future
  item-7 claim. The uncited 2026-09-24 record does carry the block, and it
  reads `status: biased, unbiased_device_count: 0, unbiased_nets: []`, so the
  physically-wrong-resimulation hazard would not bite for that layout.
- **Item 4's `power_connectivity`** reads `"unchecked"` (not absent, since
  issue #127's re-pointing) and **`body_verification`** reads `"verified"`
  (trivially — `device_count: 0`); `"unchecked"` is not `"verified"` either
  way. See the item-4 section.

## What would move the needle

In dependency order, not effort order:

1. **Item 5** is the block's real gap and the largest one: nine graded rows
   FAIL (see the item-5 row above). The tier grader's `failed_rows` at
   `53c00989` (2026-12-21) lists eight `check_failed` rows (`dropout`,
   `enable-shutdown`, `iq`, `load-regulation`, `load-transient`, `psrr`,
   `stability`, `startup`) and `thermal-comparator` as `partial_coverage`;
   the full `thermal` row is a declared gap, which the characterization
   rollup counts under its own DR-005 nominal FAIL verdict. That is a design
   program (issues #115–#121), not a manifest problem, and no citation here
   can shortcut it. The envelope
   conversion (issue #449) is done, so the grader now names the failing rows;
   `area` stays a declared gap (a **passing** row since #461: 0.084136 mm²
   against < 0.1 mm² with every capacitor drawn, per the layout record
   `20261215-204251-e1483423`) until a layout-area envelope kind exists;
   `klt economy --budget-um2` can grade it meanwhile.
2. **Item 7** no longer needs the `klt pex` leg to stop erroring (issue #142
   did that), nor the request to declare limits (issue #154 did that), nor the
   power rails to stop being drawn as 0.30 µm signal trunks (#154 did that
   too, and the layout is still DRC-clean and LVS-matched). The last
   measurement is the **2026-11-20 diagnostic** (issue #690), run on the
   regenerated core (2026-11-12, PR #557) in
   `sim/pex-post-layout/diagnostics/20261120-223209-542c11e1-rgraph-recheck/`
   (first build carrying klayout-tools#6130's per-net `fallback_reason`,
   pinned `main` @ `6bd18bbc8637` — no release contained it at that date):
   **still 1 of 28 nets graph-derived** (`N_FBB`, unchanged from the
   2026-11-14 diagnostic's release legs), but every legacy net now carries a
   reason. `VIN` and `VOUT` fall back with **`graph_too_large`**, not
   `terminal_count_not_two`: `VIN` has 77 terminals over the
   `MAX_GRAPH_TERMINALS = 64` cap, and `VOUT`'s `metal1` polygon needs up to
   85,680 mesh cells against `DEFAULT_MAX_DECOMPOSITION_CELLS = 4096` — caps
   that no `klt extract`/`klt pex` flag could raise at that build, filed as
   [klayout-tools#6964](https://github.com/2AMLogic/klayout-tools/issues/6964)
   (newly filed from that diagnostic; `klt power` got its own knob in #3124).
   The other 22 legacy multi-terminal nets solve `ok` and fall back only for
   `terminal_count_not_two` — the selection rule #5894's curation inferred,
   whose removal is
   [klayout-tools#6899](https://github.com/2AMLogic/klayout-tools/issues/6899)'s
   opt-in graph netlist mode (in scope for `klt pex`; #5894 / PR #6053 echo
   and document only). **Both filings have since closed as completed** —
   #6964 on 2026-11-23 and #6899 on 2026-11-24 — and the 1-of-28 reading above
   is that diagnostic's, not a measurement of a build carrying both changes.
   **The recheck on such a build has now run** (2026-12-25, issue #1033, `klt` 0.10.10, compact-core GDS):
   `sim/pex-post-layout/diagnostics/20261225-100407-a892db98-rgraph-recheck/`.
   With `--resistance-network`, **19 of 31 nets are graph-derived** at default
   caps, and **`VIN` and `VOUT` are not among them**. Both fall back with
   `graph_too_large`, and raising only the terminal cap leaves both there: each
   needs more mesh cells than the 4096 cap. With all four caps raised the
   extraction **did not finish** in 6000 s and wrote no report, so neither rail
   has a graph-derived value. The tool gap is filed as
   [klayout-tools#11173](https://github.com/2AMLogic/klayout-tools/issues/11173).
   The re-mint condition — a build where `VIN`/`VOUT` are graph-derived and the
   45 full-load rows return a physical extracted `VOUT` — is therefore not met:
   no `klt pex` bench was run, no record was minted, the citation has not
   moved, and item 7 stays `unmet`. See "Item 7 has a passing record that this
   manifest declines to cite" above.
3. **Item 11** is `met` as of issue #112: the `klt erc` supply spec and report
   this list previously asked for exist, ran, and are cited — the compound
   citation is that `erc_supply.json` plus item 4's own LVS report on the
   byte-identical GDS. Nothing remains to build. Two disclosures remain on that
   row, and neither is a build task: one of the two ties rests on an asserted
   substrate region (sky130 NMOS sit in the native p-substrate and this stream
   draws no pwell, so the region is declared rather than drawn —
   klayout-tools#2255), and the antenna half is `clean_partial` because `klt`
   has no sky130 limit for the 18 gate × met3 pairs #154's VIN rail adds
   (klayout-tools#1994). Both move through the tool, not through this design.
   See "Item 11 is `met` — what it says, and what it does not" above.
4. **Item 6** is `met` as of issue #203, and as of issue #211 the
   **deterministic negative control** this list previously asked for exists,
   ran, and is cited: `detected`, on a seeded +10 % divider mis-ratio the
   ratified window rejects 40/40 (see "The negative control, and what it found"
   above). Nothing about that was needed for the grader — it is what the item's
   own text asks for and `klt signoff` cannot check — which is exactly why it
   was worth building. One disclosure remains on that row, and it is **not** a
   build task: the report's status is `reported` rather than `pass` because this
   block's spec ratifies no yield target. That moves only through a `spec/`
   decision record, and a number invented to make the row read `pass` would be
   worse than the honest `reported`. See "Item 6 is `met` — what it says, and
   the one thing it does not" above.
5. **Items 1, 2, 9 and 10** need nothing built, and since issue #423 they are
   all four `met` — graded from tool-produced envelopes (`klt signoff --attest`)
   rather than from an author's assertion. They were left uncited before that,
   by choice and not by gap; the choice is now moot. Disclosures remain on three
   of the rows, and none is a build task: item 1's netlist freshness check is
   `local_only` and carries its committed outcome, item 2's attestation is still
   bound to the older GDS and so is no longer aligned with items 3, 4 and 11
   (re-minting it was out of scope for #553), and item 9's declared cold start is
   the PDK-free harness unit suite rather than the PDK-gated end-to-end smoke
   run. See "Items 1, 2, 9 and 10 are graded from tool-produced envelopes" above
   and each item's row in the table at the top.

Filing the tool-side friction this surfaces belongs at
`2AMLogic/klayout-tools`, per this repo's friction protocol in `CLAUDE.md` —
generically, describing the tool gap and not this design.

## Note from #230 (regenerative thermal comparator integrated)

`design/ldo_3v3in_1v8out.sch` changed (trip comparator replaced). The pins for
items 3, 4 and 11 still hash-match, but the DRC/LVS/ERC/area records they cite
describe the pre-#230 schematic and are STALE against it (the regenerated
`measurements/characterization.md` says so for DRC and LVS). Only item 8's pin
was moved (that file was regenerated). The tier stays `null`, 5/11. The full
inventory is in `sim/README.md`, "Stale artifacts caused by the schematic change";
re-running them belongs to #231.

*Added 2026-11-14 (issue #582):* the sentences above are left as written, as the
record of what was true at #230. The count has since moved — issue #423 brought
items 1, 2, 9 and 10 to `met`, so the verdict of record now reads **9/11**. The
tier is still `null`. Read `records/t1-tier-report.json` for the current verdict
rather than any count in this note.

## Note from #553 review round (rollup regenerated, item 8 re-pinned)

The DRC/LVS records minted for the regenerated core (`20261112-110205-820ba8b3`,
`20261112-110237-820ba8b3`) and the new area record
(`20261112-110316-820ba8b3`) were not yet reflected in
`measurements/characterization.md`. The layout-verification rows (DRC with its
freshness detail, LVS, post-layout PEX, now `STALE` against the new GDS) and the
Area row were regenerated from `measurements/build_characterization_report.py`;
no other rollup row was touched. Only item 8's pin moved
(`artifact-pins.json`, `block-manifest.json`,
`evidence/characterization.generic.json`), and the re-graded
`records/t1-tier-report.json` differs from the previous one in that
`content_hash` alone: no item changed status or reason, so no per-item reading
above needed to change.

## Reproducing the #805 rollup

Use xschem 3.4.7 with sky130A `f6eeac7d`, and `klt` with store access
(`$KLT_ARTIFACT_BROKER`): since #984 the generator fetches a store-held
netlist snapshot itself, sha256-verified against the record's artifact
manifest, so nothing is staged. Run
`python3 measurements/build_characterization_report.py --check`.
At this tool version the clamp, Enable/shutdown, PSRR and Stability
netlists match their snapshots. The Load transient snapshot used a
different compensation resistor and grades STALE. Dropout also grades
STALE with this xschem version. The source campaigns retain their
original operating conditions and solver grades.

## Note from #1050 (Enable/shutdown seed widened, row FAIL → PASS, item 5 re-wrapped, item 8 re-pinned)

Issue #1050 closes the attribution question #1034 left open. On the
`20261226-102236-2fae481c7` record's own request netlists, run with no card at
all, `tt_27c_2.97v`, `ss_27c_3.30v` and `ff_125c_2.97v` are clear of the #171
gate, so the five-clamp card caused those three failures; `fs_-40c_2.97v`
fails at `op3` with and without it. The testbench's IC_SEED `.nodeset` card
(`batch_enable_shutdown.NODESET_CARD`) now seeds the disabled state's two
switched-off pseudo-grounds and its sense taps at their tt / 27 °C values in
addition to the five clamps, and leaves VOUT, the divider taps and the error
amplifier's floating trio unseeded. The 45-corner matrix was re-run on the
batch fleet (record `20261226-145358-33c32880`, supersedes
`20261226-102236-2fae481c7`; same DUT, engine build and PDK pin) and the rollup
was regenerated on the declared toolchain with a plain `--check` passing. The
Enable / shutdown row's verdict moves **FAIL → PASS** and the rollup is
8 FAIL / 4 PASS / 1 PARTIAL / 3 N/A. Item 5 cites a new envelope
(`signoff/evidence/item5-enable-shutdown-20261226-145358-33c32880.sim.json`);
the superseded envelopes stay in place, append-only. In
`records/t1-tier-report.json` only item 5's enable-shutdown citation (now
`met`), its `failed_citations` / `failed_rows` lists and its `row_sources`
(which gains `enable-shutdown`), and item 8's `content_hash`, differ from the
previous report; item 5 stays `unmet`, so the
headline stays 9/11, `tier: null`. No spec row, DR, ratified bound, DUT,
`experiment.json` bound or gate marker changed.

What moved: 41/45 → 45/45 corners PASS, with no bound exceeded in either
record. No stored log carries a `SOLVER_DIAGNOSTIC_MARKERS` line; 42 corners
are plain Newton at all four solves and three (`fs_125c_2.97v`;
`fs_125c_3.30v` and `tt_125c_3.30v` at `tran1` and `op1`) complete through a
dynamic gmin stepping, which the gate does not flag. At the JSON envelopes'
recorded precision, three of the eight measurements are identical to the
superseded record at every corner. `vout_pre_disable_v` and `vout_hold_2ms_v`
differ at `fs_-40c_2.97v` only (+2 µV and +1 µV, both inside their bounds;
the rounded Markdown values do not show it), and the three shutdown-current
rows differ by at most 1.7e-7 µA (about 0.17 pA). A wrong-seed control
(`v(VOUT)=1.8` appended) leaves every probed solve plain Newton and returns the
same measurements, so the card is a starting guess and not a forced result.
The record was minted with the card edit uncommitted (the harness stamps the
tree dirty). `sim/README.md` → "Enable/shutdown on the batch backend" and
`sim/enable-shutdown/diagnostics/issue-1050/README.md` carry the per-corner
evidence.

## Note from #1034 (Enable/shutdown re-run with the disabled-state seed, item 5 re-wrapped, item 8 re-pinned)

PR #1039 seeded the enable/shutdown testbench's four disabled solves with the
five EN-clamped gates at VIN. Issue #1034's remaining step re-ran the full
45-corner matrix on the batch fleet (record `20261226-102236-2fae481c7`,
supersedes `20261124-042548-d0bee518`) and regenerated the rollup on the
declared toolchain with a plain `--check` passing. The Enable / shutdown row's
verdict stays **FAIL** and the rollup is still 9 FAIL / 3 PASS / 1 PARTIAL /
3 N/A. Item 5 cites a new envelope
(`signoff/evidence/item5-enable-shutdown-20261226-102236-2fae481c7.sim.json`);
the superseded `20261124` and `20260825` envelopes stay in place, append-only.
The re-graded `records/t1-tier-report.json` differs from the previous one in
item 5's enable-shutdown citation and item 8's `content_hash`; no item changed
status, so the headline stays 9/11, `tier: null`. No spec row, DR, ratified
bound, DUT or `experiment.json` bound changed, and the #171 gate's markers are
unchanged.

What moved: 36/45 → 41/45 corners PASS, with no bound exceeded in either
record. The two records did not run the same DUT: the `20261124` record
predates the DR-013 bias change (`34e49b92`), which the `20261226` record
includes. The delta is therefore not attributable to the seed alone. The nine
corners the superseded record flagged are clean in the new run. Four corners
that record passed now trip the gate, each on
`Warning: Dynamic gmin stepping failed`: `tt_27c_2.97v` and `ss_27c_3.30v`
(the transient's initial point and the free-output `op`), `ff_125c_2.97v` and
`fs_-40c_2.97v` (the 1.8 V-held `op` only). Unseeded controls for these four on
the current DUT are scoped to #1050. The row's Freshness flips STALE → fresh
because the new record was netlisted from the current testbench. `sim/README.md`
→ "Enable/shutdown on the batch backend" carries the per-step attribution and
the value comparison.

## Note from #945 (rollup regenerated on four November records, item 5 re-wrapped, item 8 re-pinned)

`measurements/characterization.md` had not been re-cut since four superseding
campaign records landed, so the rollup still published the August Enable /
shutdown PASS (45/45) while the November record's own headline is FAIL (36/45).
It was regenerated with freshness enabled on a pinned-PDK host. The four rows
now cite `20261124-042548-d0bee518` (Enable / shutdown, PASS → FAIL),
`20261121-173321-7fd5183b` (Load transient), `20261125-113226-f6089144` (PSRR,
no longer a PVT subset) and `20261124-152314-4ddb44da` (Stability); the last
three change the evidence behind an unchanged FAIL. Item 5 cites a new envelope
for each (append-only: the superseded envelope files are kept), and otherwise
only item 8's pin moved. The re-graded `records/t1-tier-report.json` differs
from the previous one in item 5's four citations — `enable-shutdown` joins the
failing rows — and item 8's `content_hash`; no item changed status, so the
headline stays 9/11, `tier: null`.

*Reproducing the four evaluated Freshness cells:* those records' netlist
snapshots are store-held, and the generator compares against a local snapshot
before it invokes `xschem`. Stage them at the paths the records name — fetch
with `klt artifact get <manifest>#<name>`, which emits bytes only when they
hash to the committed store manifest's digest — and a plain
`build_characterization_report.py --check` passes. Without them those four
cells read `netlist snapshot not found`, so a plain `--check` reports a
freshness-only diff while `--check --ignore-sim-freshness` and
`--check --offline` still pass. CI's headless job runs `npm run check:ci`, whose
`check:characterization` is `--check --offline` (cited records exist and match
their manifest digests); it does not run `--ignore-sim-freshness` and does not
evaluate any Freshness cell. Never commit the staged copies: a tracked file
duplicating a stored object is what `scripts/check_artifact_manifests.py`
rejects. *Superseded by issue #984:* the generator now fetches a store-held
snapshot itself, so nothing is staged; see the #984 note below.

*Freshness re-graded on the declared toolchain (#945 review round):* the first
cut of the rollup was generated with xschem 3.4.7, so PSRR, Enable / shutdown and
Stability published `fresh`. `sim/pdk.json` declares xschem 3.4.4; with 3.4.4
(sky130A PDK at `f6eeac7d`, the four netlist snapshots staged from the store and
each re-verified against its manifest sha256) all three read `STALE`, and
Dropout @ 50 mA reads `fresh`. Load transient is `STALE` under both versions. The
rollup was regenerated with plain `build_characterization_report.py` and item 8's
pin re-moved (`artifact-pins.json`, `block-manifest.json`,
`evidence/characterization.generic.json`, `records/t1-tier-report.json`); no
item changed status. The item 5 records and their ratified bounds are untouched.

## Note from #503 (Iq row re-pinned to the full-matrix record, item 5 re-wrapped, item 8 re-pinned)

Operator ruling 2026-12-06 on #503 (`/fleet:decide` round 20261206-r27, slate
H, option a): re-pin Iq only; keep PSRR/Stability on their records. The Iq row
had cited `20261110-223334-f66373a0`, an 18-corner ll/hh PVT subset, only
because the generator's newest-first rule picks the newest campaign record.
The generator now carries one per-slug pin (`RECORD_OVERRIDES` in
`measurements/build_characterization_report.py`) naming
`20261105-052332-05df7a01`, the full 45-corner PVT matrix record, for the `iq`
row and nothing else; a pin that cannot be honoured fails loud rather than
falling back to newest-first. A global "prefer the newest full-matrix record"
rule was rejected when the ruling was read, because it would also move the
Stability row.

Only the Iq table row and its evidence-detail bullet move. The verdict stays
**FAIL** and the row is no longer marked `(PVT subset)`: 40/45 corners PASS,
with `iq_full_load_ua` above the 30 µA bound at the five 3.63 V corners
(30.2–31.3 µA, worst 31.3 µA at ff / −40 °C). The rollup is still 9 FAIL /
4 PASS / 3 N/A. Item 5 cites a new envelope
(`signoff/evidence/item5-iq-20261105-052332-05df7a01.sim.json`); the superseded
`20261110` and `20260910` envelopes stay in place, append-only. Both records
simulated byte-identical netlist snapshots, so the item-5 pin's digest is
unchanged. The re-graded `records/t1-tier-report.json` differs from the
previous one in item 5's Iq citation and item 8's `content_hash`; no item
changed status, so the headline stays 9/11, `tier: null`. PSRR and Stability
are untouched. No spec row, DR or sim record changed.

*Reproducing this rollup:* regenerated on the declared toolchain as the #945
note above describes (xschem 3.4.4, the four store-held snapshots staged from
the store), with a plain `--check` passing; the Iq snapshot stays unstaged, so
that Freshness cell still reads `netlist snapshot not found`. *Superseded by
issue #984:* the generator now fetches that snapshot from the store, so the
Iq cell reads `fresh`; see the #984 note below.

Issue #1067 re-points the pin to `20270102-005859-9e952efb`, the full 45-corner
Iq record on the current schematic (PASS, 45/45). The ruling is unchanged: the
row cites a full-matrix record, and the pin is kept so that a later subset run
cannot take the row.

## Note from #984 (store-held snapshots read from the store, rollup regenerated, item 8 re-pinned)

`measurements/build_characterization_report.py` read a cited record's netlist
snapshot from the working tree only. Since #436 a new record's snapshot is
store-held -- named by its artifact manifest, committed nowhere -- so a
per-`sim/` Freshness cell was evaluated only on the host that had minted the
record and still held the untracked copy, and read
`netlist snapshot not found` on every clean checkout, where a plain `--check`
failed on those cells alone. The generator now reads a store-held snapshot
through `klt artifact get`, sha256-verified against the record's artifact
manifest (the same read its JSON twin gets); a copy still present in the tree
is used directly. A fetch that fails is a diagnosed `unverified` naming the
record, never a `fresh`, and a snapshot that is neither in the tree nor in a
manifest still reads `netlist snapshot not found`.

The rollup was regenerated on a clean checkout (xschem 3.4.7, sky130A
`f6eeac7d`, `klt` with store access) with nothing staged. The five cells the
#945 note and the #805 instructions above staged snapshots for reproduce
unchanged from the store's bytes -- Load transient `STALE`; PSRR, Current
limit, Enable / shutdown and Stability `fresh`. The Output, Iq and
Startup / soft-start cells, which read `netlist snapshot not found` whenever
the rollup was regenerated without their snapshots staged, now read `fresh`:
their snapshots are store-held too. No verdict, cited record or count moves
(still 10 FAIL / 2 PASS / 1 PARTIAL / 3 N/A).

Only item 8's pin moved (`artifact-pins.json`, `block-manifest.json`,
`evidence/characterization.generic.json`); the re-graded
`records/t1-tier-report.json` differs from the previous one in that
`content_hash` alone, so no item changed status or reason and no per-item
reading above needed to change. No ratified bound, spec row, DR or sim record
changed.

## Note from #461 (compact core with every capacitor drawn: items 2, 3, 4 and 11 re-pinned, Area PASS, item 8 re-pinned)

Issue #461 replaced the single-row floorplan with the compact one the #459 area
study budgeted: the MOS row keeps its placement, the feedback and compensation
resistors move into a folded bank column at its left, `R_BIAS` (one straight
body, DR-013) is laid across the core above the rails, and the schematic's four
MiM capacitors are drawn as a stacked-MiM overlay whose plates connect to the
routed nets. The routed core measures 443.360 µm × 189.770 µm = **0.084136 mm²**
against the ratified `< 0.1 mm²` (strict), cross-checked against `klt stats`
(area record `20261215-204251-e1483423`). Every earlier layout record stays in place as
append-only history.

What moved, and what each move rests on:

- **Layout/DRC** (`20261215-204213-e1483423`, PASS): clean under the curated `klt drc` deck and
  the PDK's own `sky130A_mr.drc`. Twenty-three layers are checked now (was
  eighteen): the overlay puts met4, met5, via3, via4, capm and capm2 in scope,
  and `rpm` left with the schematic (every resistor is `res_xhigh_po`).
- **LVS** (`20261215-204244-e1483423`, MATCH): 27/27 nets, 59/59 devices, 4/4 pins. The compare
  reads the record's pre-extracted netlist (`layout.netlist`), because the
  pinned klt's GDS-direct path mis-combines the two stacked MiM classes
  (klayout-tools#3019). The envelope's input hash is therefore the extracted
  netlist's, and the manifest's item-4 and item-11-LVS pins follow it; the GDS
  is pinned on disk against the layout record's copy. A 0.1 %
  `parameter_tolerance` covers the grid-sized plate values only (the record
  fails on a tolerated parameter anywhere else), and a perturbed-C_COMP
  negative control mismatches.
- **ERC** (`20261215-211016-593dd3e0`, item 11 MET, antenna `clean_partial` as before): the supply
  spec declares met4/met5 with via3/via4, the compact floorplan's substrate box
  (`[105.5, 0.0, 211.0, 80.5]`, re-derived from the GDS on every run), and the
  MiM top plates as device bodies — without the carve-out, a via3 on the capm
  plate reads as a met3–met4 connection through the dielectric and shorts
  every capacitor. All four falsification controls fire.
- **Item 2** is re-attested on the same GDS, so items 2, 3, 4 and 11 are
  aligned again (the #553 divergence is closed).
- **Item 8 / the rollup**: Area moves FAIL → PASS; the rollup is now
  9 FAIL / 3 PASS / 1 PARTIAL / 3 N/A. Regenerated on the declared toolchain
  (xschem 3.4.7, sky130A `f6eeac7d`) with a plain `--check --offline` passing.
  The same new hash is carried by `artifact-pins.json`, `block-manifest.json`
  and `evidence/characterization.generic.json`.
- **Item 5**: the `area` row stays a declared gap (no grader envelope kind
  exists for a layout-area verdict) but its text now records the PASS. No other
  row, and no `sim/` record, changed.

The verdict of record is unchanged at T1 9/11 (`tier: null`); items 5 and 7
stay `unmet` for the reasons above. Not done here, and not claimed: the
post-layout (item 7) leg has not been re-cut on the compact core, and no record
measures the overlay's coupling or the loop's behaviour with the real
parasitics — that electrical requalification is separate work. No ratified
bound, spec row, DR or sim record changed.

## Note from #629 (single-point-MC qualifier on the Output row, item 8 re-pinned)

The rollup now reads `**PASS** (single-point MC)` on the Output row, and its
evidence detail names the record's single `mc_corner` point. No cited record,
row verdict or item-5 citation moved. Only item 8's pin moved
(`artifact-pins.json`, `block-manifest.json`,
`evidence/characterization.generic.json`), and
`records/t1-tier-report.json` was regenerated to match.

## Note from #1067 (Output row refreshed; four corner benches still stale)

`sim/mc-output-accuracy` was re-run on the current schematic (record
`20261229-121406-a7cd4462`, N=200, seed 20260817, supersedes
`20261112-110113-820ba8b3`). The Output row stays **PASS** and its Freshness
moves STALE -> fresh. Old -> new: mean 1.80218 -> 1.80043 V, stddev 8.32 ->
8.12 mV, min 1.77889 -> 1.77142 V, max 1.82778 -> 1.82278 V. Only item 8 is
re-pinned. Item 5 grades Output from the current-limit envelope and item 6
cites its own yield chain, so neither moves.

Dropout, line regulation, load regulation and Iq were **not** refreshed: the
shared batch fleet refused or timed out their launches. No record was written
for them, and their citations, envelopes and the Iq `RECORD_OVERRIDES` pin are
unchanged. They remain open under #1067.

Issue #1069 re-cites PSRR and Current limit on `20261229-164230-eb246de5` (current schematic, open_pdks `f6eeac7d`). PSRR stays FAIL. Current limit goes PARTIAL to FAIL, which also leaves the item-5 `output` mapping `unmet`. See [the comparison](../sim/docs/issue-1069-psrr-current-limit-refresh.md).

Issue #1069 then re-cites Load transient on `20261230-065849-bbc009b2` and Stability on `20261230-053118-671ea42b` (same schematic and PDK). Both stay FAIL over all 45 corners, so no item status or row count moves. Startup was not refreshed in that increment. See [the comparison](../sim/docs/issue-1069-loop-gain-load-transient-refresh.md).

Issue #1069 last re-cites Startup on `20261231-033720-abf339a4` (same schematic and PDK). It stays FAIL, 0/45 corners, so no item status or row count moves, and the row reads `fresh`. See [the comparison](../sim/docs/issue-1069-startup-refresh.md).

Issue #1067 then re-cites Dropout and Load regulation, each on its bench's record `20270101-225147-6c1bb17b`, and Iq on `20270102-005859-9e952efb` (same schematic and PDK), all full 45-corner runs. Dropout stays FAIL, 0/45 corners (0.343 to 0.786 V against 0.3 V). Load regulation stays FAIL, 44/45: `fs_125c_3.63v` is at 19.40 mV against 18 mV. **Iq moves FAIL → PASS**, 45/45: full-load Iq is 21.6 to 29.3 µA against 30 µA, so the report now grades 8 FAIL, 5 PASS and 3 N/A. The Iq `RECORD_OVERRIDES` pin is re-pointed to the new record and kept. All three rows read `fresh`. T1 stays 9/11: item 5 is still `unmet`, with its `iq` row now `met` and its `dropout` and `load-regulation` rows still `unmet`. Line regulation was not refreshed: it still cites its November record. See [the comparison](../sim/docs/issue-1067-corner-refresh.md).

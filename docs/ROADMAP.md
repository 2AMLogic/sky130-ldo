# sky130-ldo roadmap

A 3.3 V-in / 1.8 V-out / 0-50 mA low-dropout regulator on the sky130 open PDK,
designed forward from a ratified spec through the open flow (xschem, ngspice, `klt`).
It is a port of gf180-ldo, kept at parity so that the same block on two PDKs is
the portability proof ([`README.md`](../README.md#port-parity-with-gf180-ldo)).
The deliverable it is driving toward is evidence tier T1: all 11 `klt signoff`
items met. The two still unmet are full corner verification against the
ratified [`spec/target-spec.md`](../spec/target-spec.md) and post-layout
verification.

Status as of 2026-12-21, `main` @ `f1bcb7dc`. This file orders the work; it is
not evidence.

Verdicts of record: [`measurements/characterization.md`](../measurements/characterization.md)
per row, [`signoff/records/t1-tier-report.json`](../signoff/records/t1-tier-report.json)
per T1 item. Where this file disagrees with them, it is stale.

## Where it stands

**Evidence ladder: `tier: null`, T1 9 of 11 items met.** Met: 1 design sources,
2 layout, 3 DRC clean, 4 LVS clean, 6 Monte Carlo evidence, 8 characterization
report, 9 testbenches, 10 repo hygiene, 11 power delivery. Unmet, both
`check_failed`: **5** (full corner verification against the ratified spec) and
**7** (post-layout verification).
[`signoff/README.md`](../signoff/README.md#why-each-item-reads-the-way-it-does)
has the per-item reading.

**Spec rows.** The [characterization report](../measurements/characterization.md#per-spec-row-characterization)
reads 9 FAIL, 3 PASS, 1 PARTIAL, 3 N/A. PASS: Output, Line regulation, Area.
PARTIAL: Current limit (the electrical clamp passes; continuous-short survival
is unqualified). FAIL: Dropout, Load regulation, Load transient, PSRR, Iq,
Startup, Enable/shutdown, Thermal (DR-005 nominal) and Stability.

**Every electrical row reads `STALE`.** The schematic last changed on
2026-12-13, when the DR-013 bias was adopted in the schematic of record (#1001),
and the newest simulation record is dated 2026-12-04. So no row, passing or
failing, is qualified on the current schematic.

**Layout is current.** The compact core landed on 2026-12-15 (#461): DRC clean
on both decks, LVS match, and Area passes at 0.0841 mm² against < 0.1 mm² with
all four capacitors drawn (record
[`20261215-204251-e1483423`](../layout/ldo-core/reports/20261215-204251-e1483423/record.md)).
Items 2, 3, 4 and 11 are pinned to that one GDS.

**Item 7** still cites an errored `klt pex` run on an older GDS, and the
post-layout leg has not been re-cut on the compact core. The last diagnostic
found 1 of 28 nets graph-derived and names two tool gaps,
klayout-tools#6964 and klayout-tools#6899
([`signoff/README.md`](../signoff/README.md#what-would-move-the-needle)).
No open issue here tracks item 7.

**Decision records** ([index](../spec/decision-records/README.md)): DR-001 to
DR-006 are ratified, and DR-013 is ratified by its 2026-11-04 status amendment.
DR-007 to DR-012, DR-014 and DR-015 read `proposed`; DR-008 to DR-012 need
fresh ratification under the #301 ruling.

## Now

- **Stability: screen a compensation candidate** that closes the 10-300 µA band
  at both C_out endpoints and the 0.33 µF / 50 mA shortfall. Issue #691, released
  to the build queue on 2026-12-21 and in progress. It is the one failing row
  with design work under way.
- **Qualify the Output row's verdict.** It reads PASS on a single-point Monte
  Carlo record while a full-load record fails the same window at 3 of 45
  corners. Issue #629; its fix, PR #633, is red in CI and held for a ruling
  (see Blocked).

## Next

- **Fresh records for the signoff-graded benches.** #548 and #550 track the
  re-runs made necessary by the integrated thermal comparator (#230). The six
  benches that had no batch route now have graded fleet records (#554, closed
  2026-12-21), and reconciling the report stays with #548 and #550. Those
  records predate the 2026-12-13 schematic change; see the first open question.
- **Finish the 15-corner staircase of the re-centred thermal comparator**
  (ratio 1.85, `M_TSPR` 11 µm). Provisional bounds exist at all 15 corners.
  Issue #919; needs an enrolled batch submitter.
- **Load-transient window grid** (C_out/ESR x 45 PVT). Issue #345; see Blocked.

## Later

- **Close the failing electrical rows.** Item 5 is "a design program, not a
  manifest problem" ([`signoff/README.md`](../signoff/README.md#what-would-move-the-needle)).
  The original design issues (#115 to #121) are all closed, and only Stability
  (#691) and Thermal (#919) have an open issue today. #114 suggests stability
  first; that coupling is unconfirmed.
- **PSRR and Stability topology** (DR-007, proposed 2026-09-14), pending its own
  ratification through the two-key market-comparison mechanism.
- **Re-cut the post-layout leg on the compact core** once a `klt` build derives
  `VIN` and `VOUT` from the graph. The re-mint condition is recorded in
  `sim/pex-post-layout/diagnostics/20261120-223209-542c11e1-rgraph-recheck/`.

## Blocked and waiting

On an operator decision:

- #301: fresh ratification of DR-008 to DR-012 (labelled important).
- PR #561 (closes #550): held since 2026-11-12 because the item-5 envelopes
  could not wrap its records. #565, the issue written for that, closed on
  2026-11-23, and the PR has not moved since.
- PR #633 (#629): the regenerated report moves three item-5 rows to records the
  envelope generator cannot wrap; needs a ruling before it can go green.
- #345: its named blocker, klayout-tools#2948, closed without a fix. The issue
  carries the decision block (check the fleet runner, file a new tool issue, or
  close).
- #416: the n=4000 folded-resistor Monte Carlo job failed at startup and its
  log is not readable by an agent.

On another repository:

- Item 7: klayout-tools#6964 and klayout-tools#6899.
- #986: the store-backed `characterization --check` cannot reach the artifact
  broker from a hosted runner or a batch job; parked on 2am#9626.

Living tracker, never promoted: #114 (gap to T1). Its body was last re-verified
on 2026-09-27 and still reads "6 of 12 rows FAIL".

## Not planned

- Relaxing a ratified row to make a result pass ([`CLAUDE.md`](../CLAUDE.md)).
- An output-noise measurement (the spec waives the row) or a yield target (the
  spec ratifies none; item 6 reads `reported`).
- Folding `R_BIAS` to meet the Area row: DR-013 keeps it one straight body.
- A programmable output: the spec table marks that stretch "deferred".
- Evidence tiers above T1: nothing here has been fabricated.

## Open direction questions

1. No open issue re-runs the electrical benches on the schematic as changed on
   2026-12-13. Should #548 and #550 be re-scoped to the current schematic, and
   should PR #561, whose records predate that change, be closed or rebuilt?
2. Seven failing rows have no open design issue (Dropout, Load regulation, Load
   transient, PSRR, Iq, Startup, Enable/shutdown). In what order should they be
   taken up, and does any wait on #691's stability result?
3. Should item 7 get a tracking issue in this repository, parked on
   klayout-tools#6964 and klayout-tools#6899, or stay recorded only in
   `signoff/README.md`?
4. Is DR-007's recommendation still the one to ratify after DR-013 and DR-014?
5. `README.md` and `CLAUDE.md` both carry a "Private, for now" section, and the
   repository is publicly visible. Should those sections be rewritten, and by
   whom?

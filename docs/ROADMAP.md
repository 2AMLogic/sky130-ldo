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
2026-12-13, when the DR-013 bias was adopted in the schematic of record (#1001).
Every record a row cites predates that: the newest is Thermal's, dated
2026-12-03, and the newest record under any `sim/<bench>/records/` is dated
2026-12-04. So no row, passing or failing, is qualified on the current
schematic.

**One newer campaign exists, and the report does not count it.** On 2026-12-07,
[`sim/bias-retopo/20261207-highvin-iq-968`](../sim/bias-retopo/20261207-highvin-iq-968/record.md)
measured the bias that #1001 later adopted, as a candidate patch on the
schematic of that date: 0 of 63 full-load Iq points above 30 µA, worst case
29.4 µA. It was run with `--no-write`, so it minted no `sim/iq/records/` entry.
It is candidate evidence, and the Iq row stays FAIL and `STALE` on its
2026-11-05 record. The campaign's PSRR and loop-gain legs still fail their
bounds.

**Layout is current.** The compact core landed on 2026-12-15 (#461): DRC clean
on both decks, LVS match, and Area passes at 0.0841 mm² against < 0.1 mm² with
all four capacitors drawn (record
[`20261215-204251-e1483423`](../layout/ldo-core/reports/20261215-204251-e1483423/record.md)).
Items 2, 3, 4 and 11 are pinned to that one GDS.

**Item 7** still cites an errored `klt pex` run on an older GDS, and the
post-layout leg has not been re-cut on the compact core. The last diagnostic,
on 2026-11-20, found 1 of 28 nets graph-derived and named two tool gaps,
klayout-tools#6964 and klayout-tools#6899
([`signoff/README.md`](../signoff/README.md#what-would-move-the-needle), which
predates what follows). Both have since closed as completed: the graph-cap
controls merged on 2026-11-23 and multi-terminal extraction on 2026-11-24.
Nothing has been re-run on a build that carries both, so the 1-of-28 figure is
the November one and item 7 stays unmet until there is local evidence. No open
issue here tracks item 7.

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
  corners. Issue #629; its fix, PR #633, is red in CI and held for an operator
  ruling on which evidence the item-5 rows cite (see Blocked).

## Next

- **Fresh records on the current schematic.** #550 already owns five of them:
  its acceptance criteria require new Dropout, Line regulation, Load
  regulation, Load transient and Iq records whose netlist matches a live
  netlist of the current DUT. The runs it has are in PR #561, dated 2026-11-12,
  so they predate the 2026-12-13 schematic change (see Blocked and the first
  open question). The other six signoff-graded benches got graded fleet records
  under #554 (closed 2026-12-21). Those also predate the change, and with #554
  closed only the parent tracker #548 still names those benches. Reconciling
  the report stays with #548 and #550.
- **Finish the 15-corner staircase of the re-centred thermal comparator**
  (ratio 1.85, `M_TSPR` 11 µm). Provisional bounds exist at all 15 corners.
  Issue #919; needs an enrolled batch submitter.
- **Reconcile the load-transient window grid** (C_out/ESR x 45 PVT). The grid
  has run; what is left of issue #345 is landing its record and pins, which
  waits on PR #561 (see Blocked).
- **Recheck item 7 on the compact core.** The two upstream changes it waited on
  have merged (see Item 7 above), so the next step is local: run the
  resistance-graph recheck on a `klt` build that carries both, against the
  compact GDS. The re-mint condition is unchanged: `VIN` and `VOUT`
  graph-derived, and a physical extracted `VOUT` on the 45 full-load rows. It is
  recorded in
  `sim/pex-post-layout/diagnostics/20261120-223209-542c11e1-rgraph-recheck/`.
  No issue tracks this yet (third open question).

## Later

- **Close the failing electrical rows.** Item 5 is "a design program, not a
  manifest problem" ([`signoff/README.md`](../signoff/README.md#what-would-move-the-needle)).
  The original design issues (#115 to #121) are all closed. Open issues aimed
  at a circuit change exist for two rows only: Stability (#691, a compensation
  candidate) and Thermal (#919, the re-centred comparator). Open issues that
  track measurements cover four more failing rows: #550 owns fresh Dropout,
  Load regulation, Load transient and Iq records, and #345 owns the
  load-transient C_out/ESR window grid. Both are parked on PR #561. PSRR,
  Startup and Enable/shutdown have no open issue of their own; only the parent
  tracker #548 still names their benches. #114 suggests stability first; that
  coupling is unconfirmed.
- **PSRR and Stability topology** (DR-007, proposed 2026-09-14), pending its own
  ratification through the two-key market-comparison mechanism.

## Blocked and waiting

On an operator decision:

- #301: fresh ratification of DR-008 to DR-012 (labelled important).
- PR #561 (closes #550): has carried an operator hold since 2026-11-12, placed
  when the item-5 envelope generator could not wrap its store-held records.
  That limitation is historical. The operator chose the store-backed record
  format in #565 (closed 2026-11-23), and #652 delivered the generator. The
  hold label is still on the PR. What remains is integration, recorded on #550
  and in #565's closing note: bring the PR up to current `main`, generate the
  five envelopes on a broker-connected host, and verify the pins. Its records
  now also predate the schematic change (first open question).
- PR #633 (#629): held since 2026-11-16 for a ruling on which evidence the
  item-5 rows should cite. Its regenerated report moves PSRR, Iq and Stability
  from 45-corner campaigns to newer subset records. The hold also named the
  generator limitation above, which #652 removed; the evidence question is
  separate, and no ruling on it is recorded on the PR.
- #416: the n=4000 folded-resistor Monte Carlo job failed at startup and its
  log is not readable by an agent.

On PR #561:

- #550: the five reruns under Next.
- #345: the load-transient window grid. The fleet-runner decision block still
  in its body was resolved by the operator on 2026-10-16. The grid then ran:
  the 2026-11-12 record in PR #561 has 18 fleet jobs covering all 45 corners
  and six C_out/ESR legs, and grades FAIL. The issue is parked on the PR so
  that record and its signoff pins can be reconciled there.

On another repository:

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

1. #550 already requires fresh Dropout, Line regulation, Load regulation, Load
   transient and Iq records that match the current DUT, but the runs it has, in
   PR #561, are dated 2026-11-12 and predate the 2026-12-13 schematic change.
   Should PR #561 be rebuilt on fresh runs, or landed as it stands with the
   reruns to follow? And who takes the other six benches (PSRR, Stability,
   Startup, Enable/shutdown, Current limit, Output), whose #554 records also
   predate the change?
2. Seven failing rows have no open issue aimed at a circuit change (Dropout,
   Load regulation, Load transient, PSRR, Iq, Startup, Enable/shutdown). Four
   of them do have open measurement issues: #550 for Dropout, Load regulation,
   Load transient and Iq, and #345 for the load-transient window grid. Iq also
   differs in kind: the report's row is FAIL and `STALE` on a 2026-11-05 record
   that predates the adopted bias, while the 2026-12-07 candidate campaign
   measured that bias at 0 of 63 full-load points above 30 µA. That is
   candidate evidence and not a graded record, so whether Iq needs more than
   #550's fresh record is open. In what order should the other six be taken up,
   and does any wait on #691's stability result?
3. Should item 7's recheck get a tracking issue in this repository, now that
   klayout-tools#6964 and klayout-tools#6899 have closed, or stay recorded only
   in `signoff/README.md`?
4. Is DR-007's recommendation still the one to ratify after DR-013 and DR-014?
5. `README.md` and `CLAUDE.md` both carry a "Private, for now" section, and the
   repository is publicly visible. Should those sections be rewritten, and by
   whom?

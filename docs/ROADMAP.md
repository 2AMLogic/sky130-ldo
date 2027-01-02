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
reads 9 FAIL, 4 PASS, 3 N/A. PASS: Output, Line regulation,
Enable/shutdown, Area. FAIL: Dropout, Load regulation, Load transient, PSRR, Iq,
Current limit (39/45 corners; continuous-short survival is also unqualified),
Startup, Thermal (DR-005 nominal) and Stability.

**Two electrical rows still read `STALE`:** Iq and Thermal. The schematic last
changed on 2026-12-13, when the DR-013 bias was adopted in the schematic of
record (#1001). The other ten electrical rows have since been re-run on it:
Enable/shutdown (2026-12-26, #1050), Output (2026-12-29, #1067), PSRR, Current
limit, Load transient, Stability and Startup (2026-12-29 to -31, #1069), and
Dropout, Load regulation and Line regulation (2027-01-01 to -02, #1067). Dropout
still fails at all 45 corners (0.343 to 0.786 V against 0.3 V), Load regulation
fails at one, `fs_125c_3.63v` (19.40 mV against 18 mV), and Line regulation
still passes at all 45 (at most 0.59 mV/V against 5 mV/V)
([comparison](../sim/docs/issue-1067-corner-refresh.md)). The two stale rows,
passing or failing, are not yet qualified on the current schematic.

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
post-layout leg has not been re-cut on the compact core. The 2026-12-25
[resistance-graph recheck](../sim/pex-post-layout/diagnostics/20261225-100407-a892db98-rgraph-recheck/README.md)
(#1033, `klt` 0.10.10) found 19 of 31 nets graph-derived at default caps, with
`VIN` and `VOUT` both `graph_too_large`. With the caps raised the extraction did
not finish in 6000 s
([klayout-tools#11173](https://github.com/2AMLogic/klayout-tools/issues/11173)).
Item 7 stays unmet (see also
[`signoff/README.md`](../signoff/README.md#what-would-move-the-needle)).

**Decision records** ([index](../spec/decision-records/README.md)): DR-001 to
DR-006 are ratified, and DR-013 is ratified by its 2026-11-04 status amendment.
DR-007 to DR-012, DR-014 and DR-015 read `proposed`; DR-008 to DR-012 need
fresh ratification under the #301 ruling.

## Now

- **Stability: a next compensation candidate.** The #691 screen closed on
  2026-12-25 with verdict REVISE and the row still fails. The next candidate
  needs its own issue.

## Next

- **Fresh records for the two stale rows.** Dropout, Load regulation and Line
  regulation were re-run on 2027-01-01 and -02 (#1067). Iq still cites a record
  dated 2026-11-05, and Thermal's is dated 2026-12-03. Both predate the
  2026-12-13 schematic change or no longer match its hashes. #1067 stays open
  for Iq: its full 45-corner run on the current schematic is complete (45/45
  corners inside 30 µA) but cannot be cited yet. Its stored request netlists are
  byte-identical to files committed under
  `sim/bias-retopo/20261207-highvin-iq-968/requests/iqk2h63/`, and
  `scripts/check_artifact_manifests.py` allows bytes in the store or in git, not
  both. Thermal's rerun needs an owner (first open question).

## Later

- **Close the failing electrical rows.** Item 5 is "a design program, not a
  manifest problem" ([`signoff/README.md`](../signoff/README.md#what-would-move-the-needle)).
  The original design issues (#115 to #121) are all closed, as are #691
  (Stability compensation screen) and #919 (re-centred thermal comparator).
  PSRR, Current limit, Startup and Stability have current records and still
  fail; closing them is design work, not another rerun. #114 suggests stability
  first; that coupling is unconfirmed.
- **PSRR and Stability topology** (DR-007, proposed 2026-09-14), pending its own
  ratification through the two-key market-comparison mechanism.

## Blocked and waiting

On the tool:

- Item 7 waits on klayout-tools#11173: the power rails' resistance graphs do not
  finish once the build caps admit them. The re-mint condition is unchanged:
  `VIN` and `VOUT` graph-derived, and a physical extracted `VOUT` on the 45
  full-load rows.

On an operator decision:

- #301: fresh ratification of DR-008 to DR-012 (labelled important).
- #416: the n=4000 folded-resistor Monte Carlo job failed at startup and its
  log is not readable by an agent.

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

1. Who takes the fresh Thermal record, now that #550 is closed? The other row
   that still reads `STALE`, Iq, is open under #1067.
2. Which of the failing rows gets circuit-change work first (Dropout, Load
   regulation, Load transient, PSRR, Iq, Current limit, Startup, Thermal,
   Stability)? For the stale ones among them, the fresh record should come
   first: Iq's row is FAIL on a 2026-11-05 record that predates the adopted
   bias, while the 2026-12-07 candidate campaign measured that bias at 0 of 63
   full-load points above 30 µA. That is candidate evidence and not a graded
   record.
3. Should item 7's wait on klayout-tools#11173 get a tracking issue in this
   repository, or stay recorded only here and in `signoff/README.md`?
4. Is DR-007's recommendation still the one to ratify after DR-013 and DR-014?
5. `README.md` and `CLAUDE.md` both carry a "Private, for now" section, and the
   repository is publicly visible. Should those sections be rewritten, and by
   whom?

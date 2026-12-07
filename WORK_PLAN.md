# Work Plan

The Loom Guide maintains this backlog snapshot from GitHub lifecycle labels.

<!-- guide:plan-body:start -->
_Generated: 2026-12-07T02:53:00Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#810**: docs(spec): append DR-008 restart-evidence reconciliation for the fresh ratification review *(held: champion ratification hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#467**: Bias re-topology so R_BIAS is not one long resistor: new DR, to meet the < 0.1 mm² Area row without a fold waiver (#461) *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge *(held)*
- **#786**: Verify the graded PSRR batch adapter and publish its 45-corner fleet record *(held)*
- **#945**: characterization.md publishes Enable/shutdown PASS from a superseded August record; four rows need regeneration before item 8 can be current *(held)*
- **#950**: Correct three item 5 pin notes that call stale netlist snapshots fresh *(held)*
- **#958**: Remove the per-file `json.tool` spawn from `npm run lint`: 263 s of every CI run (87% of `check:ci`), and it grows with the evidence

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#964**: Replace the 14 per-campaign `*.log` re-include rules in .gitignore with two directory rules (sim/*/diagnostics/, sim/tests/fixtures/)

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#629**: characterization.md Output row reads PASS on light-load-only evidence; record 20261115-133911-1caff9b9 is full-load evidence against that same window — open PR #633 (held)
- **#639**: xschem pin migration: migrate sky130-ldo to the fleet 3.4.7 — open PR #641 (held)
- **#805**: DR-008 ratification: reconcile the thermal-restart market escalation with integrated-comparator evidence — open PR #810 (held)

## In Progress

Issues currently being built (`loom:building`).

- **#235**: Auditor guard review: worktree-write-confinement-unresolved-var
- **#958**: Remove the per-file `json.tool` spawn from `npm run lint`: 263 s of every CI run (87% of `check:ci`), and it grows with the evidence
- **#962**: Use characterization citations to select item 5 envelope sources

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#960**: perf(ci): batch the JSON lint and source compile into one process
- **#965**: refactor(signoff): select item 5 envelope sources from the rollup's citations

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#810**: docs(spec): append DR-008 restart-evidence reconciliation for the fresh ratification review — closes #805 *(held: champion ratification hold)*
- **#956**: test: add hook-only guard fixture check for variable-derived writes — closes #235

## Proposed

Issues carrying `loom:curated`.

- **#114**: Gap to T1: 6 of 12 ratified rows FAIL — replacement tracker (#58 closed on child-completion, not on verdict) *(curated)* *(held)*
- **#235**: Auditor guard review: worktree-write-confinement-unresolved-var *(curated)*
- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge *(curated)* *(held)*
- **#345**: Load transient: mint the COUT/ESR window-grid x 45 PVT campaign via --backend batch (blocked on fleet runner update) *(curated)* *(held)*
- **#416**: Re-run folded-resistor MC at n>=1000 to firm up M2 sigma-ratio gate *(curated)* *(held)*
- **#461**: T1 item 5 area: compact routed ldo_core under 0.1 mm² with capacitors drawn, re-mint records (part of #458) *(curated)* *(held)*
- **#503**: measurements: characterization generator cannot see artifact-store-only sim records (iq 20261105-052332-05df7a01) *(curated)* *(held)*
- **#550**: Re-run signoff-graded benches made stale by the integrated comparator (split from #548) *(curated)* *(held)*
- **#629**: characterization.md Output row reads PASS on light-load-only evidence; record 20261115-133911-1caff9b9 is full-load evidence against that same window *(curated)*
- **#639**: xschem pin migration: migrate sky130-ldo to the fleet 3.4.7 *(curated)*
- **#645**: CI: nightly pdk-smoke red for 6+ nights — declared ngspice pin 42 vs resolved 45.2 (CI) / 47 (workers) *(curated)* *(held)*
- **#691**: Stability: screen a compensation candidate that closes the 10-300 uA band at both C_out endpoints and the 0.33 uF / 50 mA shortfall (follow-on to #370) *(curated)* *(held)*
- **#786**: Verify the graded PSRR batch adapter and publish its 45-corner fleet record *(curated)* *(held)*
- **#805**: DR-008 ratification: reconcile the thermal-restart market escalation with integrated-comparator evidence *(curated)*
- **#919**: Finish the 15-corner staircase of the re-centred thermal comparator (ratio 1.85, M_TSPR 11 um) *(curated)* *(held)*
- **#945**: characterization.md publishes Enable/shutdown PASS from a superseded August record; four rows need regeneration before item 8 can be current *(curated)* *(held)*
- **#950**: Correct three item 5 pin notes that call stale netlist snapshots fresh *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#963**: Remove the hand-copied item-5 verdict table from docs/ROADMAP.md: it contradicts measurements/characterization.md *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 1 |
| Important | 5 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 3 |
| Held, no other bucket | 8 |
| PRs awaiting review | 2 |
| Approved PRs awaiting merge | 2 |
| Curated | 17 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->

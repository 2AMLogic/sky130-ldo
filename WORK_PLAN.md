# Work Plan

The Loom Guide maintains this backlog snapshot from GitHub lifecycle labels.

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T15:46:29Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#1044**: docs(spec): fresh ratification of DR-008 (thermal θJA constraint) *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge
- **#550**: Re-run signoff-graded benches made stale by the integrated comparator (split from #548) *(held)*
- **#629**: characterization.md Output row reads PASS on light-load-only evidence; record 20261115-133911-1caff9b9 is full-load evidence against that same window
- **#1034**: Enable/shutdown: clear the solver diagnostics that fail 9 of 45 corners while every measurement is in bounds *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#629**: characterization.md Output row reads PASS on light-load-only evidence; record 20261115-133911-1caff9b9 is full-load evidence against that same window — open PR #633 (in review)

## In Progress

Issues currently being built (`loom:building`).

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge
- **#416**: Re-run folded-resistor MC at n>=1000 to firm up M2 sigma-ratio gate

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#633**: fix: qualify single-point-MC verdicts in the characterization rollup

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#1044**: docs(spec): fresh ratification of DR-008 (thermal θJA constraint) *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#114**: Gap to T1: 6 of 12 ratified rows FAIL — replacement tracker (#58 closed on child-completion, not on verdict) *(curated)* *(held)*
- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge *(curated)*
- **#345**: Load transient: mint the COUT/ESR window-grid x 45 PVT campaign via --backend batch (blocked on fleet runner update) *(curated)* *(held)*
- **#416**: Re-run folded-resistor MC at n>=1000 to firm up M2 sigma-ratio gate *(curated)*
- **#550**: Re-run signoff-graded benches made stale by the integrated comparator (split from #548) *(curated)* *(held)*
- **#629**: characterization.md Output row reads PASS on light-load-only evidence; record 20261115-133911-1caff9b9 is full-load evidence against that same window *(curated)*
- **#919**: Finish the 15-corner staircase of the re-centred thermal comparator (ratio 1.85, M_TSPR 11 um) *(curated)* *(held)*
- **#986**: ci(pdk-smoke): characterization --check cannot run on a GitHub-hosted runner: the artifact broker admits tailnet peers only *(curated)* *(held)*
- **#1034**: Enable/shutdown: clear the solver diagnostics that fail 9 of 45 corners while every measurement is in bounds *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#1043**: Remove the one-off guard fixture check scripts/check-guard-unresolved-var.sh (#235 deliverable) *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 0 |
| Important | 4 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 2 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 1 |
| Curated | 9 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->

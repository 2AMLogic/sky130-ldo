# Work Plan

The Loom Guide maintains this backlog snapshot from GitHub lifecycle labels.

<!-- guide:plan-body:start -->
_Generated: 2026-12-31T10:15:14Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#1091**: Refresh the Startup / soft-start baseline on the schematic of record (#1069) *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge
- **#1069**: Refresh the AC, transient, startup and current-limit records on the current schematic

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge
- **#1069**: Refresh the AC, transient, startup and current-limit records on the current schematic

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

- **#1091**: Refresh the Startup / soft-start baseline on the schematic of record (#1069) — closes #1069 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#114**: Gap to T1: 6 of 12 ratified rows FAIL — replacement tracker (#58 closed on child-completion, not on verdict) *(curated)* *(held)*
- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge *(curated)*
- **#416**: Re-run folded-resistor MC at n>=1000 to firm up M2 sigma-ratio gate *(curated)* *(held)*
- **#986**: ci(pdk-smoke): characterization --check cannot run on a GitHub-hosted runner: the artifact broker admits tailnet peers only *(curated)* *(held)*
- **#1069**: Refresh the AC, transient, startup and current-limit records on the current schematic *(curated)*

## Proposed (Architect / Hermit)

- **#1089**: Use loop-gain request cards to validate batch responses *(hermit)*
- **#1090**: Share the batch preflight reader between the two R_CZ stability screens *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 0 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 1 |
| Curated | 5 |
| Architect / Hermit proposals | 2 |
| Active epics | 0 |
<!-- guide:plan-body:end -->

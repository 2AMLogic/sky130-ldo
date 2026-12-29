# Work Plan

The Loom Guide maintains this backlog snapshot from GitHub lifecycle labels.

<!-- guide:plan-body:start -->
_Generated: 2026-12-29T14:41:05Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#1047**: fix(layout): let the folded-res driver run the n=4000 matrix; BLOCKED record (fleet capacity) *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge
- **#1067**: Refresh the DC, Iq and output-accuracy records on the current schematic
- **#1068**: Screen the next loop-compensation candidate after the resistor-shelf trial
- **#1069**: Refresh the AC, transient, startup and current-limit records on the current schematic

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#1067**: Refresh the DC, Iq and output-accuracy records on the current schematic — open PR #1072 (approved)
- **#1068**: Screen the next loop-compensation candidate after the resistor-shelf trial — open PR #1071 (in review)

## In Progress

Issues currently being built (`loom:building`).

- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge
- **#1069**: Refresh the AC, transient, startup and current-limit records on the current schematic

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#1071**: sim: follow-on R_CZ screen driver and candidate selection model (#1068)

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

- **#1047**: fix(layout): let the folded-res driver run the n=4000 matrix; BLOCKED record (fleet capacity) *(held: champion merge-risk hold)*
- **#1072**: sim: refresh the Output (mismatch MC) record on the current schematic (partial #1067)

## Proposed

Issues carrying `loom:curated`.

- **#114**: Gap to T1: 6 of 12 ratified rows FAIL — replacement tracker (#58 closed on child-completion, not on verdict) *(curated)* *(held)*
- **#301**: spec: decide whether DR-008 through DR-012 ratified on merge *(curated)*
- **#416**: Re-run folded-resistor MC at n>=1000 to firm up M2 sigma-ratio gate *(curated)*
- **#986**: ci(pdk-smoke): characterization --check cannot run on a GitHub-hosted runner: the artifact broker admits tailnet peers only *(curated)* *(held)*
- **#1067**: Refresh the DC, Iq and output-accuracy records on the current schematic *(curated)*
- **#1068**: Screen the next loop-compensation candidate after the resistor-shelf trial *(curated)*
- **#1069**: Refresh the AC, transient, startup and current-limit records on the current schematic *(curated)*

## Proposed (Architect / Hermit)

- **#1070**: Share the saved worker metadata projection in the two thermal point writers *(hermit)*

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
| Held, no other bucket | 1 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 2 |
| Curated | 7 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->

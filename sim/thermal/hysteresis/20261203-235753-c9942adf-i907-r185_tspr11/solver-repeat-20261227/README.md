# Solver-build repeatability probe for the 2026-12-27 resume (issue #919)

**Result: 20 of 20 points reproduce exactly.** Every 2026-12-03 point that is an
edge of a final bracket, or the 130 °C floor point behind a floor-limited
reset, was re-run on today's fleet worker: the `held` predicate is identical at
all 20 and the three analog cards (`ts_cmp_19/39/90`) agree to the records'
full stored precision (max |Δ| = 0.0 V, `comparison.json`).

## Why this was run

`worker-jobs.jsonl` shows the fleet worker's ngspice changed between the two
halves of this run. The 117 jobs of 2026-12-03 report `engine_build_comparison`
`match` (worker banner equal to the local binary, `Creation Date: Fri Nov 13
2026`); the 110 jobs of the 2026-12-27 resume report `mismatch`, and the
worker banner they ran under reads `Creation Date: Mon Dec 7 11:16:27 UTC 2026`
(`binary_sha256 b53a1e335ff2…`, `preflight-20261227/klt-out/`). The runner image
also stopped reporting its `ami_id` under runner klt 0.10.0. The comparison
record therefore reads the executed environment as `different`, and every
final 0.3125 °C bracket pairs a 2026-12-03 edge with a 2026-12-27 edge.

Both builds are `ngspice-47`, compiled with the KLU direct solver, and ran
the pinned PDK (`open_pdks f6eeac7d…`, stamp comparison `match` on every
job). This probe checks that the rebuild is numerically transparent for this
deck rather than assuming it.

## What was run

`repeat_points.py` (kept here) selects, with the bench's own planner
(`batch_thermal_staircase.plan`, tolerance 0.3125 °C, grid top ff: 185 °C), the
2026-12-03 points (`resume_invocation` absent) that are an edge of a final
`done` bracket, plus the coldest recorded point of each floor-limited `hot`
search: 20 points in 20 single-unit requests (15 trip edges, 10 reset edges
and floor points share requests). Each request is built exactly as
`run_hysteresis.run_batch` builds it from this directory's saved
`netlist.spice` (`requests/`), and submitted with
`klt sim --batch-set --max-in-flight 12 --capacity-retries 2`, capacity wait
1800 s, from the same enrolled submitter as the resume (client klt
`0.10.14.dev1239+ga53d10ccab03`, runner klt `0.10.0`, compatibility `match`).

`comparison.json` holds one row per point: the 2026-12-03 record values
against the repeat, the per-point worker job id, the worker ngspice banner
and sha256, and the runner / engine-build / PDK-stamp comparisons. `out/`
keeps each request's `report.json` and `batch-receipt.json`;
`batch-set.stdout` / `.stderr` is the aggregate envelope.

## Scope

A probe, not a measurement record: it writes nothing under `points/`, changes
no bracket, and re-measures only 2026-12-03 points (the 2026-12-27 points
were produced by the build under test). It shows the two builds agree on this
deck at these 20 operating points; it does not show they agree everywhere.

# Submitter preflight for the 2026-12-27 resume (issue #919)

Before resuming this run from an enrolled batch submitter, two checks were
made against the current fleet runner, as the issue's resume command was
written against a klt 0.9.0 client and this host carries a newer one.

1. **Request validation (`--dry-run`, no fleet touch).** The 25 round-1
   requests (one bisection point per open bracket: 15 `cold_exc` trip, 10
   `hot` reset) were built exactly as `run_hysteresis.run_batch` builds them
   from this directory's saved `netlist.spice` and point records, then
   validated with `klt sim --batch-set ... --dry-run`: 25 valid, 0 refused,
   no per-request error (`round1-batch-set-dry-run.json`; its `max_in_flight`
   is the dry run's own default, not the resume's).
2. **Runner compatibility (`sim/bin/batch-preflight.py --keep --json`).** One
   single-unit `pdk-smoke` request (tt / 27 C / 1.8 V) submitted through
   `klt sim --backend batch`: ACCEPTED, job `klt-sim-ea46a1ecca93`, state
   `done`, runner klt `0.10.0` / client klt `0.10.14.dev1239+ga53d10ccab03`,
   compatibility `match` (`probe.txt`; request, report, receipt and klt
   stdout/stderr under `klt-requests/` and `klt-out/`).

The probe waited through four `batch_no_capacity` refusals before its launch
was admitted (`klt-out/.../klt.stderr`): the shared fleet vCPU budget was
oversubscribed at the time. The resume therefore passes
`--capacity-wait-s 1800` (a submission-side setting; the measurement settings
are unchanged and checked against `sizing.json` by the driver).

The probe is a compatibility check, not evidence: it is a different deck from
this run's and writes nothing under `points/`.

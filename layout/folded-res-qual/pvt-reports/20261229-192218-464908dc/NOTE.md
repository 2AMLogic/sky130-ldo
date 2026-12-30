# Note on this record (2026-12-29)

`record.md` shows `mc-tt_mm ... failed (rc -15)`. That is the SIGTERM the
Builder sent to stop the run, not a fleet or simulation error. The record is
left as the driver wrote it.

## What ran

Command (driver at 464908dc):

    python3 -u layout/bin/run-folded-res-pvt.py \
      --matrix layout/folded-res-qual/pvt/matrix-n4000.json \
      --compare-to layout/folded-res-qual/pvt-reports/20261017-031511-76e0ba72 \
      --parallel-mc --max-concurrent-jobs 20 --max-units-per-job 1500 \
      --resume-retries 2 --wait-for-capacity 900

* `det` (63 units, job klt-sim-a299eb99c332): **pass** (`det.report.json`),
  39 s on the instance. Launch: submitted 19:22:28Z, launched 19:37:34Z.
  The known nonequivalent control failed as required (the driver would have
  stopped as INVALID otherwise).
* MC: 40 jobs of 1500 units (`mc-job-ids.txt`), 4 in flight per process.
  The first 20 launches began about 19:39:40Z and the other 20 about 19:57:30Z.
  None of the 40 had an instance or a status when the run was stopped at about
  20:15Z. **No Monte Carlo sample was simulated; no M1 or M2 verdict exists.**

## What was observed about the launches

* One `batch-fleet-provision.sh launch` was still running after 764 s. The
  client's default per-launch limit is 900 s; the start of the second wave
  about 18 min after the first is consistent with the first wave hitting it
  (inferred: the per-launch errors were not captured).
* Individual `aws s3` / `s3api` calls made by the launcher (admission ledger
  listings, `status.json` reads) had been running 30-40 s when sampled.
* Host load average was 58-88 on 16 CPUs. How much of the slowness is host
  load, how much the admission ledger, and how much this run's own 20
  concurrent launches was not separated.

## Cleanup

The 40 staged jobs were cancelled with `klt sim --cancel` so that a later
reconcile pass cannot launch them. Whether the stopped launches left admission
reservations behind was not checked.

## Not covered

No local fallback was run. The full study is 60000 units, about 27
instance-hours at the 13 s per unit seen at n=200 on 8 workers.

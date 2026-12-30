# Folded-resistor PVT / mismatch qualification -- record 20261229-192218-464908dc

Issue #263. Isolated passive devices only (PDK resistor model chains plus the measured li1 joint resistance). **Not** a full-core compliance claim and not a layout record. The matrix, the equivalence criterion (unchanged from #253) and the mismatch gates M1/M2 were committed in `layout/folded-res-qual/pvt/matrix-n4000.json` before any run.

## Status: BLOCKED

```
mc-tt_mm: klt sim --backend batch failed (rc -15): klt sim: notice: splitting 12000 units into 8 batch jobs of at most 1500 units each (request.batch.job_ceiling_check / max_units_per_job)
klt: batch job klt-sim-8065bb67d208 submitting to s3://<bucket>/jobs/klt-sim-8065bb67d208
klt: batch job klt-sim-4cb5a87d081b submitting to s3://<bucket>/jobs/klt-sim-4cb5a87d081b
klt: batch job klt-sim-b79b8d545a03 submitting to s3://<bucket>/jobs/klt-sim-b79b8d545a03
klt: batch job klt-sim-2f927a318895 submitting to s3://<bucket>/jobs/klt-sim-2f927a318895
klt sim: batch job klt-sim-4cb5a87d081b: submitted
klt sim: shards 0/8 launched, 1 launching, 7 pending, 0 collected; launch rate unknown, ETA unknown
klt sim: batch job klt-sim-b79b8d545a03: submitted
klt sim: batch job klt-sim-8065bb67d208: submitted
klt sim: batch job klt-sim-2f927a318895: submitted
klt: batch job klt-sim-fde52d040dbf submitting to s3://<bucket>/jobs/klt-sim-fde52d040dbf
klt: batch job klt-sim-6ac8a9fa59ae submitting to s3://<bucket>/jobs/klt-sim-6ac8a9fa59ae
klt: batch job klt-sim-4ccf90fae034 submitting to s3://<bucket>/jobs/klt-sim-4ccf90fae034
klt: batch job klt-sim-b9e48aa0f735 submitting to s3://<bucket>/jobs/klt-sim-b9e48aa0f735
klt sim: shards 0/8 launched, 4 launching, 4 pending, 0 collected; launch rate unknown, ETA unknown
klt sim: batch job klt-sim-fde52d040dbf: submitted
klt sim: batch job klt-sim-4ccf90fae034: submitted
klt sim: batch job klt-sim-6ac8a9fa59ae: submitted
klt sim: batch job klt-sim-b9e48aa0f735: submitted
```

No local fallback was run (host rule: grids go to the batch fleet). The matrix and request files in this directory are the supportable deliverable; **no segment-count recommendation is made from this record.**

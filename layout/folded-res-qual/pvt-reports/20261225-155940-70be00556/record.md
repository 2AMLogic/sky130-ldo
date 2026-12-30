# Folded-resistor PVT / mismatch qualification -- record 20261225-155940-70be00556

Issue #263. Isolated passive devices only (PDK resistor model chains plus the measured li1 joint resistance). **Not** a full-core compliance claim and not a layout record. The matrix, the equivalence criterion (unchanged from #253) and the mismatch gates M1/M2 were committed in `layout/folded-res-qual/pvt/matrix.json` before any run.

## Status: BLOCKED

```
det: klt sim --backend batch failed (rc 1): klt: batch job klt-sim-41945be4514f submitting to s3://<bucket>/jobs/klt-sim-41945be4514f
klt sim: batch job klt-sim-41945be4514f: submitted
klt sim: waiting for capacity: job klt-sim-41945be4514f: launch refused [batch_concurrency_cap] -- batch-fleet-provision.sh launch failed (exit 75): error: 0 instance(s) already running + 51 instance(s) in flight from 51 reservation(s) (admitted, not yet in the inventory, 2am#9936) + 28 instance(s) held by 28 other waiting launch(es), not counted here (2am#10172) + 1 requested exceeds BATCH_MAX_CONCURRENT_INSTANCES=50 (image profile sim: fleet instance cap reached); attempt 1, 737s of 900s capacity wait left
klt sim: waiting for capacity: job klt-sim-41945be4514f: launch refused [batch_concurrency_cap] -- batch-fleet-provision.sh launch failed (exit 75): error: 0 instance(s) already running + 73 instance(s) in flight from 73 reservation(s) (admitted, not yet in the inventory, 2am#9936) + 1 requested exceeds BATCH_MAX_CONCURRENT_INSTANCES=50 (image profile sim: fleet instance cap reached); attempt 2, 665s of 900s capacity wait left
klt sim: waiting for capacity: job klt-sim-41945be4514f: launch refused [batch_concurrency_cap] -- batch-fleet-provision.sh launch failed (exit 75): error: 0 instance(s) already running + 51 instance(s) in flight from 51 reservation(s) (admitted, not yet in the inventory, 2am#9936) + 1 requested exceeds BATCH_MAX_CONCURRENT_INSTANCES=50 (image profile sim: fleet instance cap reached); attempt 3, 553s of 900s capacity wait left
klt sim: waiting for capacity: job klt-sim-41945be4514f: launch refused [batch_no_capacity] -- batch-fleet-provision.sh launch failed (exit 75): error: 0 vCPU already running + 1536 vCPU in flight (launches admitted but not yet in the inventory, 2am#9936) + 32 vCPU of it under 1 durable request(s) of finished job(s) — diagnostic only, still counted (2am#10251) + 1 instance(s) of up to 32 vCPU exceeds BATCH_MAX_VCPU=224, and only 0 type(s) fit the -1312 vCPU left (floor 2) — the spot quota is shared with ci-spot (batch-fleet.md §vCPU budget) (image profile sim: shared vCPU budget exceeded); attempt 4, 419s of 900s capacity wait left
{
  "schema_version": 1,
  "error": {
    "command": "sim",
    "message": "batch backend failed: batch-fleet-provision.sh launch failed (exit 75): error: 0 vCPU already running + 576 vCPU in flight (launches admitted but not yet in the inventory, 2am#9936) + 32 vCPU of it under 1 durable request(s) of finished job(s) \u2014 diagnostic only, still counted (2am#10251) + 1184 vCPU held by 37 other waiting launch(es), not counted here (2am#10172) + 1 instance(s) of up to 32 vCPU exceeds BATCH_MAX_VCPU=224, and only 0 type(s) fit the -352 vCPU left (floor 2) \u2014 the spot quota is shared with ci-spot (batch-fleet.md \u00a7vCPU budget) (image profile sim: shared vCPU budget exceeded) (capacity wait budget of 900s exhausted after 5 launch attempt(s))",
    "code": "batch_no_capacity",
    "image_profile": "sim",
    "limit": "shared_vcpu_budget",
    "pool_error_counts": {}
  }
}
```

No local fallback was run (host rule: grids go to the batch fleet). The matrix and request files in this directory are the supportable deliverable; **no segment-count recommendation is made from this record.**

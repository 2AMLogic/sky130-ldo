#!/usr/bin/env python3
"""Issue #907: keep the executed worker environment of a sizing run's batch jobs.

The staircase point records (`run_hysteresis.ingest_report`) keep a point's job
id, runner-compatibility state and worker PDK stamp, but not the solver the
worker ran, the runner image's klt version or the engine-build comparison --
and `run_batch` deletes klt's raw reports when the driver exits. This watcher
reads each `report.json` klt wrote under the driver's work directory while the
driver is still running and appends ONE line per job to the run's
`worker-jobs.jsonl` (append-only like failures.jsonl; a job id is never written
twice). The batch driver links its private work directory to the specific run
and collects reports after each round. This optional watcher can capture jobs
earlier, while other jobs in the same round are still running.

Usage:  python3 sim/thermal/watch_worker_jobs.py [--interval 5] [--once]
Nothing here measures or grades; it copies what the worker reported.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def job_line(report_path: Path, round_name: str) -> dict | None:
    d = json.loads(report_path.read_text())
    env = d.get("environment") or {}
    remote = env.get("remote") or {}
    we = remote.get("worker_environment") or {}
    sim = we.get("simulator") or {}
    banner = [ln.strip("* ") for ln in str(sim.get("version_banner") or "").splitlines() if "ngspice" in ln]
    pdk = we.get("pdk") or {}
    if not remote.get("job_id"):
        return None
    if remote.get("runner_compatibility") != "match" or remote.get("state") != "done":
        return None  # a refused / mismatched / unfinished job is the driver's failure record, not executed evidence
    return {
        "round": round_name, "request": report_path.parent.name, "job_id": remote["job_id"],
        "provider": remote.get("provider"), "state": remote.get("state"), "exit_code": remote.get("exit_code"),
        "runner_klt_version": remote.get("runner_klt_version"), "client_klt_version": remote.get("client_klt_version"),
        "runner_compatibility": remote.get("runner_compatibility"),
        "worker_simulator": banner[0] if banner else None,
        "engine_build_comparison": (we.get("engine_build_comparison") or {}).get("status"),
        "worker_pdk": {"variant": pdk.get("variant"), "stamp_scheme": pdk.get("stamp_scheme"), "stamp_sha256": pdk.get("stamp_sha256")},
        "pdk_stamp_comparison": (we.get("pdk_stamp_comparison") or {}).get("status"),
        "instance_type": remote.get("instance_type"), "ami_id": remote.get("ami_id"), "region": remote.get("region"),
        "lifecycle": remote.get("lifecycle"), "physical_cores": remote.get("physical_cores"),
        "elapsed_seconds": remote.get("elapsed_seconds"), "n_corners": len(d.get("corners") or []),
        "netlist_sha256": env.get("netlist_sha256"), "status": d.get("status"),
    }


def record_reports(rec: Path, reports) -> int:
    lines = []
    for rp in reports:
        try:
            line = job_line(rp, rp.parents[2].name)
        except (OSError, json.JSONDecodeError):
            continue  # the watcher can see a report before the worker closes it
        if line:
            lines.append(line)
    if not lines:
        return 0
    count = 0
    with (rec / "worker-jobs.jsonl").open("a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.seek(0)
        seen = {json.loads(ln)["job_id"] for ln in fh if ln.strip()}
        for line in lines:
            if line["job_id"] not in seen:
                fh.write(json.dumps(line, sort_keys=True) + "\n")
                seen.add(line["job_id"])
                count += 1
    return count


def scan() -> int:
    n = 0
    for marker in Path(tempfile.gettempdir()).glob("thermal-batch-*/sizing-record"):
        try:
            if marker.parent.lstat().st_uid != os.getuid():
                continue
            rec = marker.resolve(strict=True)
        except FileNotFoundError:
            continue
        if rec.parent == HERE / "hysteresis":
            n += record_reports(rec, sorted(marker.parent.glob("round*/out/*/report.json")))
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    while True:
        n = scan()
        if n:
            print(f"{time.strftime('%H:%M:%S')} +{n} job line(s)", flush=True)
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())

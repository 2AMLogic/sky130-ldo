#!/usr/bin/env python3
"""Issue #907: keep the executed worker environment of a sizing run's batch jobs.

The staircase point records (`run_hysteresis.ingest_report`) keep a point's job
id, runner-compatibility state and worker PDK stamp, but not the solver the
worker ran, the runner image's klt version or the engine-build comparison --
and `run_batch` deletes klt's raw reports when the driver exits. This watcher
reads each `report.json` klt wrote under the driver's work directory while the
driver is still running and appends ONE line per job to the run's
`worker-jobs.jsonl` (append-only like failures.jsonl; a job id is never written
twice). The work directory is matched to its run by the DUT widths in the
round-1 request netlist (M_RCC1 / M_TSPR), so no state is shared with the driver.

Usage:  python3 sim/thermal/watch_worker_jobs.py [--interval 5] [--once]
Nothing here measures or grades; it copies what the worker reported.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sizing_variants as sv  # noqa: E402

W_RE = {"XM_RCC1": re.compile(r"^XM_RCC1 .*? W=([\d.]+)", re.M), "XM_TSPR": re.compile(r"^XM_TSPR .*? W=([\d.]+)", re.M)}


def variant_of(work: Path) -> str | None:
    """The sizing variant a work directory belongs to, from its round-1 request netlist."""
    nl = next(iter(sorted((work / "round01").glob("*.spice"))) if (work / "round01").is_dir() else [], None)
    if nl is None:
        return None
    text = nl.read_text(errors="replace")
    try:
        got = {"rcc_w": float(W_RE["XM_RCC1"].search(text).group(1)), "tspr_w": float(W_RE["XM_TSPR"].search(text).group(1))}
    except (AttributeError, ValueError):
        return None
    return next((name for name, sizing in sv.VARIANTS.items() if sv.sizing_of(name) == got), None)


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


def known(rec: Path) -> set[str]:
    f = rec / "worker-jobs.jsonl"
    return {json.loads(ln)["job_id"] for ln in f.read_text().splitlines() if ln.strip()} if f.exists() else set()


def scan() -> int:
    n = 0
    for work in sorted(Path(tempfile.gettempdir()).glob("thermal-batch-*")):
        v = variant_of(work)
        recs = sorted((HERE / "hysteresis").glob(f"*-i907-{v}")) if v else []
        rec = recs[-1] if recs else None  # the variant's latest record directory
        if rec is None:
            continue
        seen = known(rec)
        fresh = []
        for rp in sorted(work.glob("round*/out/*/report.json")):
            try:
                line = job_line(rp, rp.parents[2].name)
            except (OSError, json.JSONDecodeError):
                continue  # still being written; seen on the next pass
            if line and line["job_id"] not in seen:
                seen.add(line["job_id"])
                fresh.append(line)
        if fresh:
            with (rec / "worker-jobs.jsonl").open("a") as fh:
                for line in fresh:
                    fh.write(json.dumps(line, sort_keys=True) + "\n")
            n += len(fresh)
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

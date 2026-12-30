"""Pairing audit for the two #1069 records (PR #1079). Read-only.

Usage: python3 -I issue-1069-pairing-audit.py REPO EVIDENCE_DIR JOBS_DIR
  EVIDENCE_DIR/<bench>/  `klt artifact get <manifest> --all -o` output
  JOBS_DIR/<job_id>/     copy of s3://<BATCH_JOB_BUCKET>/jobs/<job_id>/
"""

import hashlib
import json
import re
import sys
from pathlib import Path

repo, evidence, jobs = map(Path, sys.argv[1:4])
RID = "20261229-164230-eb246de5"
BENCHES = {
    "psrr-dc": f"item5-psrr-dc-{RID}.sim.json",
    "current-limit": f"item5-current-limit-{RID}-electrical.sim.json",
}


def load(p):
    return json.loads(p.read_text())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def values(corner):
    return {m["name"]: m.get("value") for m in corner["measurements"]}


def temp(t):
    return f"n{-int(t)}C" if t < 0 else f"{int(t)}C"


failures, seen_jobs = [], set()


def check(ok, what):
    if not ok:
        failures.append(what)


for bench, envelope_name in BENCHES.items():
    base = evidence / bench / "sim" / bench
    envelope = load(repo / "signoff/evidence" / envelope_name)
    graded = {c["corner_id"]: c for c in envelope["corners"]}
    check(len(graded) == 45, f"{bench}: {len(graded)} envelope corners")
    covered = set()
    for supply in ("2.97", "3.30", "3.63"):
        tag = f"{bench} v{supply}"
        response = load(base / "klt-responses" / f"{RID}.v{supply}.json")
        netlist = base / "klt-request-netlists" / f"{RID}.v{supply}.spice"
        request = load(base / "klt-requests" / f"{RID}.v{supply}.json")
        job = response["environment"]["remote"]["job_id"]
        check(job not in seen_jobs, f"{tag}: job {job} used twice")
        seen_jobs.add(job)
        root = jobs / job
        sent = load(root / "inputs/request.json")
        check(sha(root / "inputs/netlist.cir") == sha(netlist), f"{tag}: netlist differs")
        check(
            re.findall(r"^\.param vsup=(\S+)", netlist.read_text(), re.M) == [f"{float(supply):g}"]
            or re.findall(r"^\.param vsup=(\S+)", netlist.read_text(), re.M) == [supply],
            f"{tag}: netlist supply",
        )
        for key in ("analysis", "analysis_steps", "measurements", "corners"):
            check(sent.get(key) == request.get(key), f"{tag}: request {key} differs")
        report = load(root / "outputs/artifacts/report.json")
        worker = {c["corner_id"]: c for c in report["corners"]}
        check(len(response["corners"]) == 15, f"{tag}: corner count")
        for corner in response["corners"]:
            process, _, t = corner["corner_id"].split("/")
            t = float(t.rstrip("C"))
            cid = f"{process}_{int(t)}c_{supply}v"
            covered.add(cid)
            where = f"{tag} {cid}"
            check(corner["job_id"] == job, f"{where}: job id")
            check(values(corner) == values(worker[corner["corner_id"]]), f"{where}: response != worker report")
            art = root / "outputs/artifacts" / f"{process}_novdd_{temp(t)}"
            deck = (art / "corner.cir").read_text()
            check(f"eda-job-{job}/inputs/netlist.cir" in deck, f"{where}: deck include")
            check(re.search(rf"^\.temp {t}$", deck, re.M) is not None, f"{where}: deck temp")
            check(re.search(rf"^\.lib \S+ {process}$", deck, re.M) is not None, f"{where}: deck process")
            log = base / "corners" / RID / f"{cid}.log"
            worker_log = (art / "ngspice.log").read_text()
            check(worker_log.strip() in log.read_text(), f"{where}: stored log != worker log")
            row = graded[cid]
            check(row["supply_v"] == {"vvin": float(supply)}, f"{where}: envelope supply")
            have = values(corner)
            for name, value in values(row).items():
                raw = have.get(f"meas_{name}", have.get(name))
                if raw is not None:
                    check(value == raw, f"{where}: envelope {name}={value} != {raw}")
            # Grades: recompute each bounded verdict from the worker reading, and
            # tie each non-passing corner to a bound or a worker-log diagnostic.
            broke = False
            for m in row["measurements"]:
                lim = m.get("limits")
                if lim:
                    ok = lim.get("min", m["value"]) <= m["value"] <= lim.get("max", m["value"])
                    broke |= not ok
                    check((m["status"] == "pass") == ok, f"{where}: verdict {m['name']}")
            solver = re.search(r"gmin stepping failed|out of range for", worker_log) is not None
            check((row["status"] == "pass") == (not broke and not solver), f"{where}: corner verdict")
            compared = sum(have.get(f"meas_{n}", have.get(n)) is not None for n in values(row))
            check(compared > 0, f"{where}: nothing compared")
            # Every bounded reading must have come from the worker.
            for m in row["measurements"]:
                if m.get("limits"):
                    n = m["name"]
                    check(have.get(f"meas_{n}", have.get(n)) is not None, f"{where}: {n} not from worker")
        print(f"{tag}: job {job}, netlist sha256 {sha(netlist)[:12]}")
    check(covered == set(graded), f"{bench}: envelope corner set differs")

print(f"{len(seen_jobs)} jobs; {len(failures)} failure(s)")
print("\n".join(failures[:30]))
sys.exit(1 if failures else 0)

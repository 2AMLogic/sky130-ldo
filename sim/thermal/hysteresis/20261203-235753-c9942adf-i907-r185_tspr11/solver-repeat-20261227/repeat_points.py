#!/usr/bin/env python3
"""Issue #919: re-measure recorded staircase points on today's fleet worker and
compare, one for one, against their 2026-12-03 point records.

Why: the fleet worker's ngspice binary changed between the original run
(2026-12-03, worker banner equal to the local Nov-13 build, `engine_build_comparison`
`match`) and the 2026-12-27 resume (worker banner `Creation Date: Mon Dec 7
2026`, `mismatch` against the same local binary).  Every final 0.3125 C bracket
pairs a 2026-12-03 edge with a 2026-12-27 edge, and each floor-limited reset
bound rests on a 2026-12-03 point.  This probe re-runs each such 2026-12-03
point on today's worker with the bench's own request builder and compares the
analog card values (ts_cmp_v) and the held predicate.  It writes NOTHING under
`points/` and does not touch the staircase: a probe, not a measurement record.

Usage (from the repository root):
  python3 sim/thermal/hysteresis/<run>/solver-repeat-20261227/repeat_points.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent
RUN = EVIDENCE.parent
REPO = RUN.parents[3]
sys.path.insert(0, str(REPO / "sim" / "bin"))
sys.path.insert(0, str(REPO / "sim" / "thermal"))

import run_hysteresis as rh  # noqa: E402
import batch_thermal_staircase as bts  # noqa: E402
from _batch_backend import spiceinit_lines  # noqa: E402
from _klt_sim import klt_binary  # noqa: E402
from _pdk_env import load_pin, resolve_pdk, tool_versions  # noqa: E402

GRID_TOP = {"ff": 185}
CAPACITY_WAIT_S, MAX_IN_FLIGHT, CAPACITY_RETRIES = 1800, 12, 2


def original_edges(points: dict) -> dict:
    """{(proc, vsup, scen): [T...]} -- the 2026-12-03 points that are an edge of a
    final bracket, or the 130 C floor point behind a floor-limited reset."""
    out: dict = {}
    for proc, vsup in rh.parse_corners(""):
        for scen in bts.SCENARIOS:
            res = {k[3]: v for k, v in points.items() if k[:3] == (proc, vsup, scen)}
            p = bts.plan({t: v["held"] for t, v in res.items()}, scen, 0.3125, bts.grid_for(proc, GRID_TOP))
            edges = p["bracket"] if "done" in p else ([res and min(res)] if "error" in p else [])
            for T in edges:
                if not res[T].get("resume_invocation"):
                    out.setdefault((proc, vsup, scen), []).append(T)
    return out


def main() -> int:
    points = rh.load_points(RUN)
    edges = original_edges(points)
    pin = load_pin()
    pdk = resolve_pdk(pin)
    body = (RUN / "netlist.spice").read_text().splitlines()
    model = {"pdk": pdk.variant, "lib": str(pdk.lib_file.relative_to(pdk.dir))}
    init = spiceinit_lines()
    klt = klt_binary("re-measure staircase points")
    work = EVIDENCE / "requests"
    outdir = EVIDENCE / "out"
    work.mkdir(exist_ok=True)
    reqs = []
    for (proc, vsup, scen), temps in sorted(edges.items()):
        name = f"{proc}_{vsup:.2f}V_{scen}"
        prm = bts.scenario_params(scen)
        nl = work / f"{name}.spice"
        nl.write_text("\n".join(bts.request_netlist(body, vsup, prm["ix_amp"], prm["en_dip"])) + "\n")
        rp = work / f"{name}.json"
        rp.write_text(json.dumps(bts.build_request(nl, proc, temps, model, init, 900, CAPACITY_WAIT_S, prm["cards"]),
                                 indent=2) + "\n")
        reqs.append((name, rp, proc, vsup, scen, temps))
    print(f"{len(reqs)} request(s), {sum(len(r[5]) for r in reqs)} point(s)", flush=True)
    cmd = [klt, "sim", "--batch-set", *[str(r[1]) for r in reqs], "--max-in-flight", str(MAX_IN_FLIGHT),
           "--capacity-retries", str(CAPACITY_RETRIES), "-o", str(outdir), "--format", "json"]
    proc_ = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, PDK_ROOT=str(pdk.root)),
                           stdin=subprocess.DEVNULL)
    (EVIDENCE / "batch-set.stdout").write_text(proc_.stdout)
    (EVIDENCE / "batch-set.stderr").write_text(proc_.stderr)
    env = json.loads(proc_.stdout)
    by_req = {Path(e["request"]).stem: e for e in env.get("requests", [])}
    rows, disagreements = [], []
    for name, rp, proc, vsup, scen, temps in reqs:
        e = by_req.get(name) or {}
        if e.get("error") or not e.get("report"):
            disagreements.append({"request": name, "error": e.get("error")})
            continue
        report = json.loads(Path(e["report"]).read_text())
        remote = (report.get("environment") or {}).get("remote") or {}
        sim = ((remote.get("worker_environment") or {}).get("simulator") or {})
        by_pt = {(c.get("process"), float(c["temperature_c"])): c for c in report.get("corners", [])
                 if "temperature_c" in c}
        for T in temps:
            rc = by_pt.get((proc, float(T)))
            vals, reasons = bts.extract_values((rc or {}).get("measurements") or [], bts.scenario_params(scen)["cards"])
            orig = points[(proc, vsup, scen, T)]
            held_now = (bts.held(scen, vals[f"ts_cmp_{bts.T_FORCED}"], vals[f"ts_cmp_{bts.T_HOLD}"], vsup)
                        if not reasons else None)
            row = {
                "point": f"{name}_{T:g}C", "process": proc, "supply_v": vsup, "scenario": scen, "temp_c": T,
                "held_20261203": orig["held"], "held_repeat": held_now,
                "ts_cmp_v_20261203": orig["ts_cmp_v"], "ts_cmp_v_repeat": vals,
                "max_abs_ts_cmp_delta_v": (max(abs(vals[k] - orig["ts_cmp_v"][k]) for k in vals)
                                          if not reasons and isinstance(orig.get("ts_cmp_v"), dict) else None),
                "extract_problems": reasons, "job_id": remote.get("job_id"),
                "runner_klt_version": remote.get("runner_klt_version"), "client_klt_version": remote.get("client_klt_version"),
                "runner_compatibility": remote.get("runner_compatibility"),
                "engine_build_comparison": ((remote.get("worker_environment") or {}).get("engine_build_comparison") or {}).get("status"),
                "pdk_stamp_comparison": ((remote.get("worker_environment") or {}).get("pdk_stamp_comparison") or {}).get("status"),
                "worker_ngspice_banner": sim.get("version_banner"), "worker_ngspice_sha256": sim.get("binary_sha256"),
                "corner_status": (rc or {}).get("status"),
            }
            rows.append(row)
            if reasons or held_now != orig["held"]:
                disagreements.append(row)
    deltas = [r["max_abs_ts_cmp_delta_v"] for r in rows if r["max_abs_ts_cmp_delta_v"] is not None]
    summary = {
        "run": RUN.name, "n_points": len(rows), "n_requests": len(reqs),
        "held_agreements": sum(1 for r in rows if r["held_repeat"] == r["held_20261203"]),
        "disagreements": len(disagreements),
        "max_abs_ts_cmp_delta_v": max(deltas) if deltas else None,
        "worker_ngspice_sha256": sorted({r["worker_ngspice_sha256"] for r in rows if r.get("worker_ngspice_sha256")}),
        "worker_ngspice_creation_date": sorted({ln.split("Creation Date:")[-1].strip() for r in rows
                                                for ln in str(r.get("worker_ngspice_banner") or "").splitlines()
                                                if "Creation Date" in ln}),
        "local_ngspice": tool_versions().get("ngspice"),
        "submitter_klt": subprocess.run([klt, "--version"], capture_output=True, text=True).stdout.strip(),
        "pdk_pin": pin["open_pdks_commit"],
        "capacity_wait_s": CAPACITY_WAIT_S,
        "note": "Probe, not a measurement record: re-runs 2026-12-03 staircase points on today's worker and compares "
                "them with their point records; writes nothing under points/.",
        "rows": rows, "failures": disagreements,
    }
    (EVIDENCE / "comparison.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("rows", "failures")}, indent=1))
    print("disagreements:", len(disagreements))
    return 0 if not disagreements else 1


if __name__ == "__main__":
    sys.exit(main())

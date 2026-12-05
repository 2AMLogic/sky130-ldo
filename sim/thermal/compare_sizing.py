#!/usr/bin/env python3
"""Issue #907: compare the thermal-comparator sizing variants against DR-005.

Reads the append-only staircase records `sim/thermal/run_sizing.py` wrote under
`sim/thermal/hysteresis/*-i907-<variant>/` (the bench's own result.json per
variant, point records under points/) and writes ONE comparison record under
`sim/thermal/records/` (json + md):

  * the historical reference recomputed from the graded 2026-11-05 record;
  * the tt/3.30 V nominal screen: each load width ratio (sense/reference bias
    fixed) and each sense/reference centreing (the selected ratio fixed) with
    its rising trip, falling reset, interval and the error against DR-005's
    150 / 135 / 15 C nominals;
  * the 15-corner comparison of the candidate with the production control:
    both crossing brackets and the interval per corner, the corners setting
    the smallest trip margin above the 125 C rated ceiling, the highest trip,
    the reset range and the smallest cooling interval, the observed guard band,
    and the pairing evidence (same bench, load, base revision, executed PDK,
    solver and bisection tolerance for both);
  * the disclosed limits: missing crossings, solver failures, capacity
    refusals, brackets touching the search ceiling, and mismatch margin --
    unmeasured, because the staircase is a deterministic-corner procedure.

Numbers are read, never graded: no spec row, target or bound is applied here.
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
import re
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "sim" / "bin"))
sys.path.insert(0, str(HERE))

import _probe_common as pc  # noqa: E402
import batch_thermal_staircase as bts  # noqa: E402
import run_hysteresis as rh  # noqa: E402
from run_sizing import recorded_settings  # noqa: E402
from _record_common import reserve_record_id, write_new_text  # noqa: E402
import sizing_variants as sv  # noqa: E402

ISSUE = 907
GRADED = HERE / "hysteresis" / "20261105-202028-97cd9a9e-qual-15corner"
TARGETS = {"trip_c": 150.0, "reset_c": 135.0, "interval_c": 15.0, "rated_ceiling_c": 125.0}
NOMINAL = "tt_3.30V"
CORNERS = [f"{p}_{v:.2f}V" for v in rh.SUPPLIES for p in rh.PROCESSES]


def rec_dir(variant: str, latest: bool = False, pvt: bool = False) -> Path | None:
    """Select within the requested measurement scope before considering completion."""
    found = []
    nominal_only = []
    for rec in sorted((HERE / "hysteresis").glob(f"*-i907-{variant}")):
        result = load(rec)
        if result:
            scope = set(result["corners"])
        else:
            settings = recorded_settings(json.loads((rec / "sizing.json").read_text()))
            scope = {f"{p}_{v:.2f}V" for p, v in settings["corners"]}
        if (pvt and scope == set(CORNERS)) or (not pvt and NOMINAL in scope):
            found.append(rec)
            if scope == {NOMINAL}:
                nominal_only.append(rec)
    if nominal_only:
        found = nominal_only
    if not found:
        return None
    done = [d for d in found if (d / "result.json").exists()]
    return found[-1] if latest else (done[-1] if done else found[-1])


def incomplete_snapshots(rec: Path) -> list[Path]:
    # The bench names these files with only the time of day. A resume can
    # cross midnight; the UTC timestamp inside each snapshot retains its date.
    return sorted(rec.glob("result-incomplete-*.json"),
                  key=lambda p: (json.loads(p.read_text()).get("timestamp", ""), p.name))


def load(rec: Path, complete_only: bool = False) -> dict | None:
    """The record's result.json; with `complete_only` nothing else counts (the
    15-corner pairing gate), otherwise its latest result-incomplete-*.json, so a
    screen variant with one inherently unresolvable crossing still shows the
    crossing that did resolve and the bound on the one that did not."""
    f = rec / "result.json"
    if f.exists():
        return json.loads(f.read_text())
    if complete_only:
        return None
    part = incomplete_snapshots(rec)
    return json.loads(part[-1].read_text()) if part else None


def tightest_bracket(results: dict, scenario: str, tol: float, grid: list) -> list | None:
    """The narrowest bracket the recorded results imply today, found the way bts.plan
    searches (coarse grid, then bisection of the recorded midpoints) but stopping at
    the first missing point instead of asking for it; None when the planner would
    error or its coarse grid is not finished."""
    want_lowest = bts.SCENARIOS[scenario][1]
    if any(T not in results for T in grid):
        return None
    flags = [results[T] for T in grid]
    if want_lowest:
        ok = [i for i in range(len(grid)) if not any(flags[: i + 1])]
        if not ok:
            return None
        hi = next((grid[i] for i in range(ok[-1] + 1, len(grid)) if flags[i]), None)
    else:
        ok = [i for i in range(len(grid)) if all(flags[: i + 1])]
        if not ok:
            return None
        hi = next((grid[i] for i in range(ok[-1] + 1, len(grid)) if not flags[i]), None)
    if hi is None:
        return None
    lo = grid[ok[-1]]
    while hi - lo > tol:
        mid = round((lo + hi) / 2, 4)
        if mid not in results:
            break
        lo, hi = ((lo, mid) if results[mid] else (mid, hi)) if want_lowest else ((mid, hi) if results[mid] else (lo, mid))
    return [lo, hi]


def pending_corners(corners: dict) -> list[str]:
    return sorted(k for k, c in corners.items() if any(isinstance(v, dict) and v.get("status") == "pending" for v in c.values()))


def points_view(rec: Path, now: dt.datetime | None = None) -> dict | None:
    """A result.json-shaped view rebuilt from a record's point records with the
    bench's own planner (bts.plan, same tolerance and grid bounds as the run),
    for a run that has not finished: a crossing is its bracket when the planner
    is done, else the planner's error, else `pending` with any partial bracket. The run
    is reported as unfinished with the latest local point-file mtime: whether it is
    still running or was stopped is not something the directory can say."""
    pts = rh.load_points(rec)
    if not pts:
        return None
    newest = newest_point(rec, now)
    sizing = json.loads((rec / "sizing.json").read_text())
    settings = recorded_settings(sizing)
    tol, top = settings["bisection_tol_c"], settings["grid_top_c"]
    corners = {}
    for proc, vsup in settings["corners"]:
        c = {}
        for scen, key in (("hot", "t_reset_falling_c"), ("cold_exc", "t_trip_rising_c")):
            res = {k[3]: v["held"] for k, v in pts.items() if k[:3] == (proc, vsup, scen)}
            p = bts.plan(res, scen, tol, bts.grid_for(proc, top))
            if p.get("done"):
                c[key] = {"bracket": p["bracket"], "midpoint": sum(p["bracket"]) / 2}
            elif "pending" in p:
                bracket = tightest_bracket(res, scen, tol, bts.grid_for(proc, top))
                c[key] = {"error": "pending: partial bisection" if bracket else "pending: no bracket yet",
                          "status": "pending", "bracket_now": bracket}
            else:
                c[key] = {"error": p["error"]}
        if "midpoint" in c["t_trip_rising_c"] and "midpoint" in c["t_reset_falling_c"]:
            t, r = c["t_trip_rising_c"], c["t_reset_falling_c"]
            c["hysteresis_c"] = {"midpoint": t["midpoint"] - r["midpoint"], "min": t["bracket"][0] - r["bracket"][1],
                                 "max": t["bracket"][1] - r["bracket"][0]}
        corners[f"{proc}_{vsup:.2f}V"] = c
    return {"record_id": rec.name, "corners": corners, "bisection_tol_c": tol, "grid_top_c": top, "n_points": len(pts),
            "complete": False, "unfinished": True, "latest_local_point_mtime": newest[0] if newest else None,
            "point_mtime_age_s": newest[1] if newest else None,
            "pairing": sizing.get("pairing"),
            "note": "run not finished (no result file): brackets rebuilt from the point records with the bench's "
                    "planner; pending crossings have not reached the bisection tolerance"}


def newest_point(rec: Path, now: dt.datetime | None = None) -> tuple[str, int] | None:
    """Latest local point-file mtime and its age. Checkout can change both."""
    files = list((rec / "points").glob("*.json"))
    if not files:
        return None
    t = dt.datetime.fromtimestamp(max(f.stat().st_mtime for f in files), dt.timezone.utc)
    age = ((now or dt.datetime.now(dt.timezone.utc)) - t).total_seconds()
    return t.isoformat(timespec="seconds"), max(0, int(age))


def quiet_for(seconds: int | None) -> str:
    """An age in whole minutes, as `3 h 5 min` / `12 min` / `0 min`."""
    m = int(seconds or 0) // 60
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def unfinished_note(sp: dict) -> str:
    """Describe the local files available for an unfinished run."""
    return (f"no result file: the run has not finished; latest local point-file modification {sp['latest_local_point_mtime']}, "
            f"{quiet_for(sp['point_mtime_age_s'])} before this record was read — still running or stopped, the directory "
            "alone cannot say")


def jsonl(rec: Path, name: str) -> list[dict]:
    f = rec / name
    if not f.exists():
        return []
    return [json.loads(ln) for ln in f.read_text().splitlines() if ln.strip()]


def recorded_bracket(crossing: dict) -> list | None:
    return crossing.get("bracket") or crossing.get("bracket_now")


def corner_view(c: dict, proc: str, top: float | None) -> dict:
    """One corner's two crossings, the interval from the midpoints, the conservative
    bracket bounds, the errors against the DR-005 nominals and its ceiling status."""
    out = {}
    for key, tgt in (("t_reset_falling_c", "reset_c"), ("t_trip_rising_c", "trip_c")):
        v = c.get(key, {})
        if "midpoint" in v:
            lo, hi = v["bracket"]
            edge = hi if key == "t_trip_rising_c" else lo
            status = "resolved"
            if top is not None and edge == top and key == "t_trip_rising_c":
                status = "resolved; upper bracket edge is the search ceiling (the predicate flipped AT the ceiling)"
            out[key] = {"bracket": [lo, hi], "midpoint": v["midpoint"], "error_c": v["midpoint"] - TARGETS[tgt],
                        "status": status}
        else:
            out[key] = {"error": v.get("error", "missing"), "status": "pending" if str(v.get("error", "")).startswith("pending")
                        else "unresolved"}
            if bracket := v.get("bracket_now"):
                out[key]["bracket_now"] = bracket
    trip, reset = out["t_trip_rising_c"], out["t_reset_falling_c"]
    floor = re.match(r"hot: held already at the coldest grid point ([\d.]+) C\b", reset.get("error", ""))
    if floor:
        reset["upper_bound_c"] = float(floor[1])
    if "midpoint" in trip and "midpoint" in reset:
        out["hysteresis_c"] = {
            "midpoint": trip["midpoint"] - reset["midpoint"],
            "min": trip["bracket"][0] - reset["bracket"][1],  # conservative lower bound: lower trip edge - upper reset edge
            "max": trip["bracket"][1] - reset["bracket"][0],
            "error_c": trip["midpoint"] - reset["midpoint"] - TARGETS["interval_c"],
            "margin_above_rated_c": {"min": trip["bracket"][0] - TARGETS["rated_ceiling_c"],
                                     "midpoint": trip["midpoint"] - TARGETS["rated_ceiling_c"]},
        }
    elif (trip_bracket := recorded_bracket(trip)):
        reset_bracket = recorded_bracket(reset)
        upper = reset_bracket[1] if reset_bracket else reset.get("upper_bound_c")
        if upper is not None:
            out["interval_lower_bound_c"] = trip_bracket[0] - upper
    return out


def crossing_measurements(rec: Path, res: dict) -> dict:
    # An incomplete snapshot describes one attempt. A resume can add points
    # before it writes another snapshot, so plan every crossing from those points.
    if res.get("complete") is False and not res.get("unfinished"):
        return points_view(rec) or res
    return res


def variant_view(rec: Path, res: dict) -> dict:
    measurements = crossing_measurements(rec, res)
    top_by_proc = measurements.get("grid_top_c") or bts.GRID_TOP_C
    failures, refusals = jsonl(rec, "failures.jsonl"), jsonl(rec, "refusals.jsonl")
    refused_requests = {row.get("request") for row in refusals}
    corners = {}
    for k, c in measurements.get("corners", {}).items():
        proc = k.split("_")[0]
        corners[k] = corner_view(c, proc, top_by_proc.get(proc))
        for key, scenario in (("t_trip_rising_c", "cold_exc"), ("t_reset_falling_c", "hot")):
            crossing = corners[k][key]
            if (crossing.get("error") == "a point failed (see failures.jsonl)" and not failures
                    and f"{k}_{scenario}" in refused_requests):
                crossing["error"] = "batch submission failed (see refusals.jsonl)"
        snapshot_corner = res["corners"].get(k, {})
        for field in ("dependent_points", "en_reenable_by_temp", "cold_start_by_temp"):
            corners[k][field] = snapshot_corner.get(field)
    sizing = json.loads((rec / "sizing.json").read_text()) if (rec / "sizing.json").exists() else {}
    return {
        "record": rec.name, "path": str(rec.relative_to(REPO)) if rec.is_relative_to(REPO) else str(rec),
        "complete": res.get("complete"), "unfinished": bool(res.get("unfinished")),
        "latest_local_point_mtime": res.get("latest_local_point_mtime"), "point_mtime_age_s": res.get("point_mtime_age_s"),
        "crossings_from_points": bool(measurements.get("unfinished")),
        "n_points": measurements.get("n_points"), "bisection_tol_c": measurements.get("bisection_tol_c"),
        "grid_top_c": measurements.get("grid_top_c"), "sizing": sizing.get("sizing"),
        "load_width_ratio": sizing.get("load_width_ratio"), "corners": corners,
        "failures": failures, "refusals": refusals,
        "incomplete_results": [p.name for p in incomplete_snapshots(rec)],
    }


def point_refs(rec: Path | None, corner: str, *keys: str, corners: dict = {}) -> list[str]:
    """Repo-relative point records of the bracket edges of `keys` at `corner` --
    the stored evidence behind a reported crossing."""
    if rec is None:
        return []
    proc, _, vsup = corner.partition("_")
    base = rec.relative_to(REPO) if rec.is_relative_to(REPO) else rec
    out = []
    for key in keys:
        crossing = corners.get(corner, {}).get(key, {})
        edges = recorded_bracket(crossing) or []
        if "upper_bound_c" in crossing:
            edges = [crossing["upper_bound_c"]]
        for T in edges:
            scen = "cold_exc" if key == "t_trip_rising_c" else "hot"
            out.append(str(base / rh.point_path(rec, proc, float(vsup.rstrip("V")), scen, T).relative_to(rec)))
    return out


def extrema(corners: dict, rec: Path | None = None) -> dict:
    """The corners setting each DR-005-relevant extremum, from the conservative
    bracket edges, each with the point records of the edges it was taken from."""
    done = {k: c for k, c in corners.items() if "hysteresis_c" in c}
    unresolved = sorted(k for k, c in corners.items() if "hysteresis_c" not in c)
    pending = pending_corners(corners)

    def pick(sel, eligible, key, *evidence_keys):
        items = [(key(c), k) for k, c in eligible.items()]
        if not items:
            return None
        best = (min if sel == "min" else max)(items)
        ties = sorted(k for v, k in items if v == best[0])
        return {"value": best[0], "corner": best[1], "corners": ties, "n_corners": len(items),
                "evidence": [e for k in ties for e in point_refs(rec, k, *evidence_keys, corners=corners)]}

    trips = {k: c for k, c in corners.items() if recorded_bracket(c.get("t_trip_rising_c", {}))}
    intervals = {k: c for k, c in corners.items() if "hysteresis_c" in c or "interval_lower_bound_c" in c}
    lo = lambda c: recorded_bracket(c["t_trip_rising_c"])[0]  # noqa: E731
    hi = lambda c: recorded_bracket(c["t_trip_rising_c"])[1]  # noqa: E731
    rlo = lambda c: c["t_reset_falling_c"]["bracket"][0]  # noqa: E731
    rhi = lambda c: c["t_reset_falling_c"]["bracket"][1]  # noqa: E731
    hmin = lambda c: c["hysteresis_c"]["min"] if "hysteresis_c" in c else c["interval_lower_bound_c"]  # noqa: E731
    out = {
        "n_corners_resolved": len(done), "unresolved_corners": unresolved, "pending_corners": pending,
        "reset_range_c": {"min": pick("min", done, rlo, "t_reset_falling_c"),
                          "max": pick("max", done, rhi, "t_reset_falling_c")},
        "nominal_guard_band_c": {k: corners[k]["t_trip_rising_c"]["midpoint"] - TARGETS["rated_ceiling_c"]
                                 for k in (NOMINAL,) if k in trips and "midpoint" in trips[k]["t_trip_rising_c"]},
    }
    for key, got, note in (  # None (not a crash) when no corner resolved
            ("min_trip_margin_above_rated_c", pick("min", trips, lambda c: lo(c) - TARGETS["rated_ceiling_c"], "t_trip_rising_c"),
             "lower trip bracket edge minus the 125 C rated ceiling"),
            ("highest_trip_c", pick("max", trips, hi, "t_trip_rising_c"), "upper trip bracket edge"),
            ("smallest_cooling_interval_c", pick("min", intervals, hmin, "t_trip_rising_c", "t_reset_falling_c"),
             "lower trip bracket edge minus upper reset bound (search floor for a floor-limited reset)")):
        out[key] = {**got, "note": note} if got else None
    return out


def worker_pdk(rec: Path) -> dict:
    """Executed worker PDK stamps over every recorded point (issue #795 fields)."""
    stamps, comparisons, jobs, providers, states = {}, {}, set(), set(), set()
    for f in sorted((rec / "points").glob("*.json")):
        d = json.loads(f.read_text())
        remote = d.get("remote") or {}
        we = remote.get("worker_environment") or {}
        stamp = we.get("pdk") or {}
        key = json.dumps([stamp.get("stamp_scope"), (stamp.get("stamp_text") or "").strip()])
        stamps[key] = stamps.get(key, 0) + 1
        st = (we.get("pdk_stamp_comparison") or {}).get("status")
        comparisons[str(st)] = comparisons.get(str(st), 0) + 1
        if remote.get("job_id"):
            jobs.add(remote["job_id"])
        providers.add(str(remote.get("provider")))
        states.add(str(remote.get("state")))
    return {
        "n_points": sum(stamps.values()),
        "stamps": [{"stamp_scope": json.loads(k)[0], "stamp_text": json.loads(k)[1], "n_points": n}
                   for k, n in sorted(stamps.items(), key=lambda kv: -kv[1])],
        "pdk_stamp_comparison_status": comparisons, "n_jobs": len(jobs),
        "providers": sorted(providers), "job_states": sorted(states),
    }


def worker_jobs(rec: Path) -> dict:
    """Join executed solver reports to recorded points using their fleet job IDs."""
    counts = Counter((json.loads(f.read_text()).get("remote") or {}).get("job_id")
                     for f in (rec / "points").glob("*.json"))
    unidentified = counts.pop(None, 0) + counts.pop("", 0)
    by_id = {row["job_id"]: row for row in jsonl(rec, "worker-jobs.jsonl")
             if row.get("state") == "done" and row.get("runner_compatibility") == "match"}
    rows = [by_id[job] for job in counts if job in by_id]
    missing = {job: counts[job] for job in sorted(counts.keys() - by_id.keys())}
    total = unidentified + sum(counts.values())
    coverage = {
        "n_jobs": len(rows), "n_point_jobs": len(counts), "n_points": total,
        "n_points_covered": sum(counts[row["job_id"]] for row in rows),
        "uncovered_jobs": missing, "points_without_job_id": unidentified,
        "coverage_complete": bool(total) and not (missing or unidentified),
    }
    if not rows:
        return coverage
    uniq = lambda k: sorted({str(r.get(k) or "unknown") for r in rows})  # noqa: E731
    return {
        **coverage,
        "rounds": uniq("round"), "runner_klt_version": uniq("runner_klt_version"), "client_klt_version": uniq("client_klt_version"),
        "runner_compatibility": uniq("runner_compatibility"), "worker_simulator": uniq("worker_simulator"),
        "engine_build_comparison": uniq("engine_build_comparison"), "pdk_stamp_comparison": uniq("pdk_stamp_comparison"),
        "worker_pdk_stamp": sorted({f"{s['stamp_scheme']}:{s['stamp_sha256']}"
                                    if s.get("stamp_scheme") and s.get("stamp_sha256") else "unknown"
                                    for s in (r.get("worker_pdk") or {} for r in rows)}),
        "ami_id": uniq("ami_id"), "instance_types": uniq("instance_type"), "lifecycle": uniq("lifecycle"), "region": uniq("region"),
        "job_states": uniq("state"), "report_status": uniq("status"),
        "max_job_elapsed_seconds": max(int(r.get("elapsed_seconds") or 0) for r in rows),
    }


def pairing(control: Path, cand: Path, a: dict, b: dict) -> dict:
    """What must be identical for both DUTs, checked rather than asserted."""
    pa, pb = a.get("pairing") or {}, b.get("pairing") or {}
    bench = ("driver_sha256", "sizing_variants_py_sha256", "run_hysteresis_py_sha256", "batch_thermal_staircase_py_sha256",
             "testbench_sha256", "dut_sch_sha256")
    jobs = {"control": worker_jobs(control), "candidate": worker_jobs(cand)}
    agreement = None
    if all(w["n_jobs"] for w in jobs.values()):
        fields = ("worker_simulator", "runner_klt_version", "client_klt_version", "ami_id",
                  "engine_build_comparison", "pdk_stamp_comparison", "worker_pdk_stamp")
        values = [set(jobs["control"][k] + jobs["candidate"][k]) for k in fields]
        if any(len(group - {"unknown"}) > 1 for group in values):
            agreement = False
        elif all("unknown" not in group for group in values):
            agreement = True
    complete = all(w["coverage_complete"] for w in jobs.values())
    resumes = {name: [json.loads(f.read_text()) for f in sorted(rec.glob("resume-*.json"))]
               for name, rec in (("control", control), ("candidate", cand))}
    pairings = [pa, pb] + [entry["pairing"] for entries in resumes.values() for entry in entries]
    def same(key):
        return pa.get(key) is not None and all(p.get(key) == pa[key] for p in pairings)

    return {
        "same_source_commit": same("source_commit"),
        "source_commit": pa.get("source_commit"),
        "candidate_source_commit": pb.get("source_commit"),
        "bench_digests_identical": all(same(k) for k in bench),
        "bench_digests_compared": list(bench),
        "same_testbench_sha256": same("testbench_sha256"), "testbench_sha256": pa.get("testbench_sha256"),
        "same_dut_schematic_sha256": same("dut_sch_sha256"), "dut_sch_sha256": pa.get("dut_sch_sha256"),
        "same_bisection_tol_c": a.get("bisection_tol_c") == b.get("bisection_tol_c"),
        "bisection_tol_c": a.get("bisection_tol_c"),
        "same_grid_top_c": a.get("grid_top_c") == b.get("grid_top_c"),
        "grid_top_c": {"control": a.get("grid_top_c"), "candidate": b.get("grid_top_c")},
        "same_submitter_pdk": (a.get("pdk") or {}) == (b.get("pdk") or {}), "pdk": a.get("pdk"),
        "same_tools": (a.get("tools") or {}).get("ngspice") == (b.get("tools") or {}).get("ngspice"),
        "solver": (a.get("tools") or {}).get("ngspice"), "netlister": (a.get("tools") or {}).get("xschem"),
        "worker_pdk": {"control": worker_pdk(control), "candidate": worker_pdk(cand)},
        "worker_jobs": jobs, "resume_invocations": resumes,
        "same_environment_for_covered_jobs": agreement,
        "same_executed_environment": agreement if complete or agreement is False else None,
        "netlist_diffs": {"control": (control / "netlist.diff").exists(), "candidate": (cand / "netlist.diff").exists()},
    }


def deltas(ca: dict, cb: dict) -> list[dict]:
    out = []
    for k in CORNERS:
        a, b = ca.get(k, {}), cb.get(k, {})
        row = {"corner": k}
        for key in ("t_trip_rising_c", "t_reset_falling_c"):
            if "midpoint" in a.get(key, {}) and "midpoint" in b.get(key, {}):
                row[f"delta_{key}_c"] = b[key]["midpoint"] - a[key]["midpoint"]
        if "hysteresis_c" in a and "hysteresis_c" in b:
            row["delta_interval_midpoint_c"] = b["hysteresis_c"]["midpoint"] - a["hysteresis_c"]["midpoint"]
            row["delta_interval_min_c"] = b["hysteresis_c"]["min"] - a["hysteresis_c"]["min"]
        out.append(row)
    return out


def historical_reference() -> dict:
    """Recomputed from the graded record (issue #511); the test plan's bracket checks."""
    res = json.loads((GRADED / "result.json").read_text())
    view = variant_view_legacy(res)
    ex = extrema(view)
    nom = view[NOMINAL]
    checks = {
        "complete_15_corners": res.get("complete") is True and len(res.get("corners", {})) == 15,
        "tt_3.30V_trip_midpoint_172.34375": nom["t_trip_rising_c"]["midpoint"] == 172.34375,
        "tt_3.30V_reset_midpoint_159.21875": nom["t_reset_falling_c"]["midpoint"] == 159.21875,
        "min_lower_bound_trip_margin_36.875": ex["min_trip_margin_above_rated_c"]["value"] == 36.875,
        "min_lower_bound_interval_12.1875": ex["smallest_cooling_interval_c"]["value"] == 12.1875,
    }
    return {"record": GRADED.name, "checks": checks, "all_checks_pass": all(checks.values()),
            "bisection_tol_c": res.get("bisection_tol_c"), "extrema": ex, "nominal": nom}


def reproduces_graded(control_corners: dict) -> dict:
    """Does the current-pin control bracket every crossing where the graded
    2026-11-05 record did?  Corner-for-corner equality of the two brackets."""
    graded = variant_view_legacy(json.loads((GRADED / "result.json").read_text()))
    same, differ, missing = [], [], []
    for k in CORNERS:
        a, b = graded.get(k, {}), control_corners.get(k, {})
        if not all("bracket" in c.get(key, {}) for c, key in ((a, "t_trip_rising_c"), (a, "t_reset_falling_c"),
                                                             (b, "t_trip_rising_c"), (b, "t_reset_falling_c"))):
            missing.append(k)
            continue
        (same if all(a[key]["bracket"] == b[key]["bracket"] for key in ("t_trip_rising_c", "t_reset_falling_c")) else differ).append(k)
    return {"n_corners_identical": len(same), "differing_corners": differ, "unbracketed_corners": missing,
            "all_identical": not differ and not missing and len(same) == len(CORNERS),
            "graded_record": GRADED.name}


def variant_view_legacy(res: dict) -> dict:
    top_by_proc = {p: (res.get("grid_top_c") or bts.GRID_TOP_C).get(p) for p in rh.PROCESSES}
    return {k: corner_view(c, k.split("_")[0], top_by_proc[k.split("_")[0]]) for k, c in res["corners"].items()}


def screen_rows(names: list[str]) -> list[dict]:
    rows = []
    for v in names:
        rec = rec_dir(v)
        if rec is None:
            rows.append({"variant": v, "record": None, "status": "not run"})
            continue
        res = load(rec) or points_view(rec)
        row = {"variant": v, "record": rec.name, "sizing": sv.sizing_of(v),
               "load_width_ratio": sv.sizing_of(v)["rcc_w"] / sv.RCD_W,
               "complete": (res or {}).get("complete")}
        if res and NOMINAL in res.get("corners", {}):
            measurements = crossing_measurements(rec, res)
            row.update(corner_view(measurements["corners"][NOMINAL], "tt", (measurements.get("grid_top_c") or bts.GRID_TOP_C).get("tt")))
            row["en_reenable_by_temp"] = res["corners"][NOMINAL].get("en_reenable_by_temp")
            row["cold_start_by_temp"] = res["corners"][NOMINAL].get("cold_start_by_temp")
            row["failures"] = jsonl(rec, "failures.jsonl")
            row["refusals"] = jsonl(rec, "refusals.jsonl")
        else:
            row["status"] = "incomplete"
        rows.append(row)
    return rows


def fmt(x, nd=4):
    return "unresolved" if x is None else f"{x:.{nd}f}".rstrip("0").rstrip(".") if isinstance(x, float) else str(x)


def bound_of(key: str, error: str) -> str | None:
    """The bound a planner error puts on an unresolved crossing, decoded from the
    planner's own words.  `hot` searches the falling reset (lowest T holding the
    tripped state), `cold_exc` the rising trip (highest T holding the untripped
    state); `key` names the crossing when the error text is not the planner's."""
    if error.startswith("pending"):
        return None
    hot = error.startswith("hot")
    scen = "reset" if key == "t_reset_falling_c" or hot else "trip"
    m = re.search(r"coldest grid point ([\d.]+) C", error)
    if m:
        if error.startswith(("hot: held already", "cold_exc: not held")):
            return f"{scen} at or below {float(m.group(1)):g} C (below the search floor)"
        return f"{scen} above the search ceiling"  # hot: not held / cold_exc: held already
    m = re.search(r"never flips above ([\d.]+) C", error)
    if m:
        return f"{scen} above {float(m.group(1)):g} C (beyond the search ceiling)"
    return None


def cross(v: dict | None, key: str = "") -> str:
    """One crossing as `midpoint [lo, hi]`, or why it is unresolved (the planner's own
    words) and the bound that puts on it."""
    if v and "midpoint" in v:
        return f"{fmt(v['midpoint'])} [{fmt(v['bracket'][0])}, {fmt(v['bracket'][1])}]"
    err = ((v or {}).get("error") or "not run").split("(")[0].strip()
    b = bound_of(key, err) if key else None
    return "unresolved" + (f": {b}" if b else "") + (f" ({err})" if err != "not run" else "")


def screen_table(rows: list[dict], knob: str) -> list[str]:
    """A tt/3.30 V screen table; a row with one unresolved crossing keeps the resolved one."""
    ratio = knob == "rcc_w"
    head = "W_RCC1/2 (µm) | ratio | " if ratio else "W_TSPR (µm) | "
    out = ["| variant | " + head + "trip (°C) | reset (°C) | interval (°C) | Δtrip vs 150 | Δreset vs 135 | Δinterval vs 15 | record |",
           "|---|" + "---|" * (11 if ratio else 10)]
    for r in rows:
        tr, rs, h = r.get("t_trip_rising_c"), r.get("t_reset_falling_c"), r.get("hysteresis_c")
        sizing = r.get("sizing") or sv.sizing_of(r["variant"])
        lead = f"{sizing['rcc_w']:g} | {sizing['rcc_w'] / sv.RCD_W:.2f} | " if ratio else f"{sizing['tspr_w']:g} | "
        d = lambda v: f"{v['error_c']:+.4g}" if v and "error_c" in v else "—"  # noqa: E731
        hc = f"{fmt(h['midpoint'])} (min {fmt(h['min'])}, max {fmt(h['max'])})" if h else "unresolved (one crossing unresolved)"
        out.append(f"| {r['variant']} | {lead}{cross(tr, 't_trip_rising_c')} | {cross(rs, 't_reset_falling_c')} | "
                   f"{hc} | {d(tr)} | {d(rs)} | "
                   f"{d(h) if h else '—'} | `{r.get('record') or '—'}` |")
    return out


def trends(sc: dict) -> dict:
    """What each knob moved, from the fully resolved screen rows: the least-squares
    slope of trip / reset / interval / window centre against the knob, and the
    per-row values it was taken over (a knob whose rows are not collinear is read
    from those)."""
    def fit(rows, x_of):
        res = [r for r in rows if "hysteresis_c" in r]
        out = {"n_resolved": len(res), "unresolved_variants": [r["variant"] for r in rows if "hysteresis_c" not in r]}
        if len(res) < 2:
            return out
        res = sorted(res, key=x_of)
        xs = [x_of(r) for r in res]
        xm = sum(xs) / len(xs)
        out["x_range"] = [min(xs), max(xs)]
        out["rows"] = [{"variant": r["variant"], "x": x_of(r), "trip_c": r["t_trip_rising_c"]["midpoint"],
                        "reset_c": r["t_reset_falling_c"]["midpoint"], "interval_c": r["hysteresis_c"]["midpoint"],
                        "centre_c": (r["t_trip_rising_c"]["midpoint"] + r["t_reset_falling_c"]["midpoint"]) / 2} for r in res]
        ys = {"trip_c": [r["t_trip_rising_c"]["midpoint"] for r in res],
              "reset_c": [r["t_reset_falling_c"]["midpoint"] for r in res],
              "interval_c": [r["hysteresis_c"]["midpoint"] for r in res],
              "centre_c": [(r["t_trip_rising_c"]["midpoint"] + r["t_reset_falling_c"]["midpoint"]) / 2 for r in res]}
        for key, y in ys.items():
            ym = sum(y) / len(y)
            out[key] = {"slope_per_unit_x": sum((x - xm) * (v - ym) for x, v in zip(xs, y)) / sum((x - xm) ** 2 for x in xs)}
        return out
    return {"load_width_ratio": fit(sc["ratio"], lambda r: r["sizing"]["rcc_w"] / sv.RCD_W),
            "tspr_width_um": fit(sc["centering"], lambda r: r["sizing"]["tspr_w"]),
            "units": "degC per unit of load width ratio (W_RCC / 10 um); degC per um of M_TSPR",
            "target_centre_c": (TARGETS["trip_c"] + TARGETS["reset_c"]) / 2}


def trends_md(tr: dict) -> list[str]:
    a, b = tr["load_width_ratio"], tr["tspr_width_um"]
    L = ["#### What each knob moved (least-squares slopes over the resolved rows)", ""]
    for name, f, per in (("Load width ratio", a, "per +1.0 of ratio"), ("`M_TSPR` width at the held ratio", b, "per +1 µm")):
        if f.get("n_resolved", 0) >= 2:
            L.append(f"- **{name}** ({f['x_range'][0]:g} → {f['x_range'][1]:g}, `{f['rows'][0]['variant']}` → "
                     f"`{f['rows'][-1]['variant']}`, {f['n_resolved']} resolved rows), {per}: trip "
                     f"{f['trip_c']['slope_per_unit_x']:+.2f} °C, reset {f['reset_c']['slope_per_unit_x']:+.2f} °C, "
                     f"interval {f['interval_c']['slope_per_unit_x']:+.2f} °C, window centre "
                     f"{f['centre_c']['slope_per_unit_x']:+.2f} °C.")
        else:
            L.append(f"- **{name}**: fewer than two resolved rows; no slope.")
    un = (a.get("unresolved_variants") or []) + (b.get("unresolved_variants") or [])
    if un:
        L.append("- Rows excluded from both slopes (a crossing unresolved): " + ", ".join(f"`{v}`" for v in un) + ".")
    L.append(f"- DR-005 nominal window centre (150 / 135 °C): {tr['target_centre_c']:g} °C.")
    return L


def unresolved_bounds(corners: dict) -> dict:
    """Per corner, the planner's own words for each crossing that did not resolve: the only bound on it."""
    is_unresolved = lambda v: isinstance(v, dict) and "error" in v and v.get("status") != "pending"  # noqa: E731
    return {k: {key: c[key]["error"] for key in ("t_trip_rising_c", "t_reset_falling_c") if is_unresolved(c.get(key))}
            for k, c in corners.items() if any(is_unresolved(c.get(key)) for key in ("t_trip_rising_c", "t_reset_falling_c"))}


def derived_limits(pv: dict) -> list[str]:
    """Limits read off the two 15-corner records rather than typed: crossings that
    did not resolve and their bounds, resolved brackets that end on the search
    ceiling, point failures, capacity refusals, and the model-extrapolation scope."""
    L = []
    for name in ("control", "candidate"):
        v = pv[name]
        tag = f"{name} `{v['record']}`"
        if v["failures"]:
            L.append(f"{tag}: {len(v['failures'])} point failure(s) (failures.jsonl): " + "; ".join(
                sorted({str(f.get("failure", f))[:200] for f in v["failures"]})))
        if v["refusals"]:
            reasons = Counter()
            for row in v["refusals"]:
                err = row.get("error")
                message = err.get("message") if isinstance(err, dict) else err
                reasons[row.get("code") or message or "unknown"] += 1
            for reason, count in reasons.items():
                kind = "capacity refusal(s)" if reason in ("batch_no_capacity", "batch_concurrency_cap") else "submission failure(s)"
                L.append(f"{tag}: {count} {kind} (refusals.jsonl). {reason}")
        if v["incomplete_results"]:
            L.append(f"{tag}: incomplete result snapshots {v['incomplete_results']} precede the complete result.json."
                     if v.get("complete") else f"{tag}: latest incomplete snapshot `{v['incomplete_results'][-1]}`. "
                     "The table retains crossing bounds supported by the recorded points.")
        beyond = sorted(f"{k} {x}" for k, c in v["corners"].items()
                        for x in ((c.get("dependent_points") or {}).get("beyond_grid_top_not_run") or []))
        if beyond:
            L.append(f"{tag}: dependent-round points not submitted because they lie above the process's search ceiling "
                     f"(issue #231 rule): {', '.join(beyond)}.")
        for k, e in sorted(unresolved_bounds(v["corners"]).items()):
            for key, err in e.items():
                b = bound_of(key, err)
                L.append(f"{tag} {k}: {key} unresolved — {err}" + (f" ⇒ {b}" if b else "") + ".")
        pend = pending_corners(v["corners"])
        if pend:
            L.append(f"{tag}: {len(pend)} corner(s) with crossings still pending at record time ({', '.join(pend)}); "
                     "their current brackets are in the table and are not results.")
        top = v.get("grid_top_c") or bts.GRID_TOP_C
        for k, c in sorted(v["corners"].items()):
            tr = c.get("t_trip_rising_c", {})
            if "bracket" in tr and tr.get("status", "").startswith("resolved;"):
                L.append(f"{tag} {k}: trip bracket {tr['bracket']} ends on the {top.get(k.split('_')[0]):g} C search "
                         f"ceiling; the predicate flipped AT the ceiling, so this crossing is bracketed below it.")
    L.append("Model extrapolation: resolved crossing brackets above DR-004's 125 °C characterized ceiling rely on "
             "extrapolated models. A reset held at the 130 °C search floor has only an upper bound of 130 °C. "
             "Its position relative to 125 °C is unknown.")
    return L


def _worker_jobs_md(wj: dict) -> list[str]:
    L = []
    for name, lab in (("control", "control"), ("candidate", "candidate")):
        w = wj.get(name) or {}
        L.append(f"- Solver report coverage ({lab}), joined by job ID: {w['n_jobs']}/{w['n_point_jobs']} jobs and "
                 f"{w['n_points_covered']}/{w['n_points']} recorded points.")
        if w["uncovered_jobs"]:
            L.append("  Missing solver reports: " + ", ".join(f"`{job}` ({n} points)"
                                                              for job, n in w["uncovered_jobs"].items()) + ".")
        if w["points_without_job_id"]:
            L.append(f"  {w['points_without_job_id']} points lack a job ID.")
        if not w["n_jobs"]:
            continue
        L.append(f"- Executed fleet environment ({lab}, from `worker-jobs.jsonl`, {w['n_jobs']} runner-matched jobs covering "
                 f"{w['n_points_covered']} recorded points over {len(w['rounds'])} round(s)): worker simulator "
                 + "; ".join(f"`{x}`" for x in w["worker_simulator"]) + "; runner klt "
                 + "; ".join(f"`{x}`" for x in w["runner_klt_version"]) + " / client klt "
                 + "; ".join(f"`{x}`" for x in w["client_klt_version"]) + f" (compatibility {', '.join(w['runner_compatibility'])}); "
                 f"engine build {', '.join(w['engine_build_comparison'])}, PDK stamp {', '.join(w['pdk_stamp_comparison'])} "
                 f"({'; '.join(w['worker_pdk_stamp'])}); image {', '.join(w['ami_id'])} on "
                 f"{', '.join(w['instance_types'])} ({', '.join(w['lifecycle'])}, {', '.join(w['region'])}); longest job "
                 f"{w['max_job_elapsed_seconds']} s.")
    return L


def supplementary(names: list[str], control: Path, rc: dict, vc: dict) -> dict:
    """Each named variant's newest record, finished or not, compared with the control."""
    out = {}
    for v in names:
        rec = rec_dir(v, latest=True, pvt=True)
        if rec is None:
            out[v] = {"status": "not run"}
            continue
        res = load(rec) or points_view(rec)
        if res is None:
            out[v] = {"status": "no points", "record": rec.name}
            continue
        view = variant_view(rec, res)
        out[v] = view | {"per_corner": deltas(vc["corners"], view["corners"]),
                         "extrema": extrema(view["corners"], rec), "pairing": pairing(control, rec, rc, res)}
    return out


def gt(top: dict | None) -> str:
    """A grid_top_c mapping as `ff: 185`."""
    return ", ".join(f"{k}: {v:g}" for k, v in sorted((top or {}).items())) or "bench default"


def _corner_table(per_corner: list[dict], ca: dict, cb: dict, ca_label: str, cb_label: str) -> list[str]:
    def cell(c, key):
        v = c.get(key, {})
        if "midpoint" in v:
            return f"{fmt(v['midpoint'])} [{fmt(v['bracket'][0])}, {fmt(v['bracket'][1])}]"
        if v.get("status") == "pending":
            bn = v.get("bracket_now")
            return f"pending, now [{fmt(bn[0])}, {fmt(bn[1])}]" if bn else "pending"
        if "upper_bound_c" in v:
            return f"≤ {fmt(v['upper_bound_c'])} (search floor)"
        if v.get("bracket_now"):
            lo, hi = v["bracket_now"]
            return f"[{fmt(lo)}, {fmt(hi)}] (partial bisection)"
        return f"UNRESOLVED ({v.get('error', 'missing')})"

    def hcell(c):
        if "interval_lower_bound_c" in c:
            return f"≥ {fmt(c['interval_lower_bound_c'])} (from bounds)"
        h = c.get("hysteresis_c")
        return f"{fmt(h['midpoint'])} ({fmt(h['min'])}–{fmt(h['max'])})" if h else "UNRESOLVED"

    L = [f"| corner | {ca_label} trip | {ca_label} reset | {ca_label} interval | {cb_label} trip | {cb_label} reset | "
         f"{cb_label} interval | Δtrip | Δreset | Δinterval |", "|---|---|---|---|---|---|---|---|---|---|"]
    for row in per_corner:
        a, b = ca["corners"].get(row["corner"], {}), cb["corners"].get(row["corner"], {})
        d = lambda key: f"{row[key]:+.4g}" if key in row else "—"  # noqa: E731
        L.append(f"| {row['corner']} | {cell(a, 't_trip_rising_c')} | {cell(a, 't_reset_falling_c')} | {hcell(a)} | "
                 f"{cell(b, 't_trip_rising_c')} | {cell(b, 't_reset_falling_c')} | {hcell(b)} | "
                 f"{d('delta_t_trip_rising_c_c')} | {d('delta_t_reset_falling_c_c')} | {d('delta_interval_min_c')} |")
    return L


def _at(e: dict) -> str:
    """The corner setting an extremum, or every corner tied at its value."""
    return e["corner"] if len(e["corners"]) == 1 else " and ".join(e["corners"]) + " (tied)"


def _extrema_bullets(ex: dict, name: str, pv: dict, t: dict) -> list[str]:
    mm, ht, rr, sm = (ex["min_trip_margin_above_rated_c"], ex["highest_trip_c"], ex["reset_range_c"], ex["smallest_cooling_interval_c"])
    # Earlier comparisons computed every extremum over the fully resolved corners.
    resolved = ex["n_corners_resolved"]
    if ex["unresolved_corners"]:
        def bound_line(title, metric):
            if metric is None:
                return f"- {title}: unresolved"
            return (f"- {title} across {metric.get('n_corners', resolved)}/{len(pv['corners'])} corners with bounds "
                    f"is ≥ **{fmt(metric['value'])} °C** (bound set at {_at(metric)}).")
        trip_line = bound_line(f"Smallest trip margin above {t['rated_ceiling_c']:g} °C", mm)
        interval_line = bound_line("Smallest cooling interval", sm)
    else:
        trip_line = (f"- Smallest trip margin above the {t['rated_ceiling_c']:g} °C rated ceiling: "
                     f"**{fmt(mm['value'])} °C** at {_at(mm)} (lower trip bracket edge) — the observed guard band."
                     if mm else "- Smallest trip margin: no resolved corner")
        interval_line = (f"- Smallest cooling interval (conservative lower bound): **{fmt(sm['value'])} °C** at {_at(sm)}"
                         if sm else "- Smallest interval: unresolved")
    L = [trip_line,
         f"- Highest trip across {ht.get('n_corners', resolved)} bracketed corners is ≤ {fmt(ht['value'])} °C "
         f"(upper edge at {_at(ht)})." if ht else "- Highest trip: unresolved",
         f"- Reset range at corners with both crossings resolved: {fmt(rr['min']['value'])}–{fmt(rr['max']['value'])} °C "
         f"(lower edge at {_at(rr['min'])}, upper edge at {_at(rr['max'])})" if rr and rr["min"] and rr["max"] else "- Reset range: unresolved",
         interval_line,
         (f"- Nominal (tt/3.30 V) trip margin above {t['rated_ceiling_c']:g} °C: "
          f"{fmt(ex['nominal_guard_band_c'][NOMINAL])} °C (midpoint)" if NOMINAL in ex["nominal_guard_band_c"]
          else "- Nominal (tt/3.30 V) trip midpoint unresolved in this run.")]
    ev = sorted({e for x in (mm, ht, sm, rr["min"], rr["max"]) if x for e in x.get("evidence", [])})
    if ev:
        L.append(f"- Point records of the bracket edges behind these extrema ({len(ev)} files under `{pv['path']}/points/`): "
                 + ", ".join(f"`{Path(e).name}`" for e in ev))
    if ex.get("pending_corners"):
        L.append(f"- Corners awaiting further measurements: {', '.join(ex['pending_corners'])}.")
    if ex.get("unresolved_corners"):
        L.append(f"- Corners without both crossings resolved: {', '.join(ex['unresolved_corners'])}; bounds under Disclosed limits.")
    return L


def supplementary_md(doc: dict) -> list[str]:
    L = []
    for v, sp in (doc.get("supplementary") or {}).items():
        if sp.get("status"):
            L += ["", f"## Supplementary: `{v}` — {sp['status']}", ""]
            continue
        ex, pr, ctrl = sp["extrema"], sp["pairing"], doc["pvt_comparison"]["control"]
        grid_top = ",".join(f"{k}:{v:g}" for k, v in sorted((sp.get("grid_top_c") or {}).items()))
        how = (f"python3 sim/thermal/run_sizing.py --variant {v}" + (f" --grid-top {grid_top}" if grid_top else "")
               + f" --resume {sp['path']}")
        if sp.get("unfinished") or sp.get("crossings_from_points"):
            source = ("- The bench planner rebuilt the crossings from the recorded points. "
                      f"`pending, now [lo, hi]` gives the current partial bracket. Resume with `{how}`.")
            if sp["incomplete_results"]:
                source += f" The last incomplete attempt is recorded in `{sp['incomplete_results'][-1]}`."
        else:
            source = f"- Brackets below are from `{'result.json' if sp['complete'] else sp['incomplete_results'][-1]}`."
        state = "finished run" if sp["complete"] else "incomplete run"
        if sp.get("unfinished"):
            state = "unfinished run"
        L += ["", f"## Supplementary candidate ({state}): `{v}`", "",
              f"- Record `{sp['record']}` (`{sp['path']}`): {sp['n_points']} points recorded, complete: {sp['complete']}"
              + (f" ({unfinished_note(sp)})" if sp.get("unfinished") else "") + f"; sizing `M_RCC1/2` W = "
              f"{sp['sizing']['rcc_w']:g} µm (ratio {sp['load_width_ratio']:.2f}), `M_TSPR` W = {sp['sizing']['tspr_w']:g} µm.",
              source,
              f"- Base revision `{pr['candidate_source_commit']}` against the control's `{pr['source_commit']}` (same: "
              f"{pr['same_source_commit']}); bench digests (driver, sizing variants, staircase, planner, testbench, "
              f"production schematic) identical: **{pr['bench_digests_identical']}**"
              + ("" if pr["bench_digests_identical"] else " — NOT a paired comparison") + "; bisection tolerance identical: "
              f"{pr['same_bisection_tol_c']}; ff search ceiling {gt(pr['grid_top_c']['candidate'])} (same as control: "
              f"{pr['same_grid_top_c']}).",
              ""] + _corner_table(sp["per_corner"], ctrl, sp, "control", v)
        L += ["", f"### Extrema for `{v}` from the available crossing bounds", ""]
        L += _extrema_bullets(ex, v, sp, doc["targets"]) + [""]
    return L


def supplementary_limits(supp: dict) -> list[str]:
    L = []
    for v, sp in (supp or {}).items():
        if sp.get("status"):
            continue
        ex = sp["extrema"]
        for k, e in sorted(unresolved_bounds(sp["corners"]).items()):
            for key, err in e.items():
                b = bound_of(key, err)
                L.append(f"supplementary `{v}` `{sp['record']}` {k}: {key} unresolved — {err}" + (f" ⇒ {b}" if b else "") + ".")
        if ex.get("pending_corners"):
            L.append(f"supplementary `{v}` `{sp['record']}`: {len(ex['pending_corners'])} corner(s) with crossings "
                     f"pending at record time ({', '.join(ex['pending_corners'])}).")
        if sp.get("unfinished"):
            L.append(f"supplementary `{v}` `{sp['record']}`: run NOT FINISHED at record time — no result file; "
                     f"{sp['n_points']} points, latest local point-file modification {sp['latest_local_point_mtime']} "
                     f"({quiet_for(sp['point_mtime_age_s'])} before this record was read); {ex['n_corners_resolved']}/15 corners "
                     "with both crossings resolved. Every figure for it in this record is provisional; finish the run "
                     "(resume command above) before quoting an extremum from it.")
        else:
            state = "finished run" if sp["complete"] else "incomplete run"
            L.append(f"supplementary `{v}` `{sp['record']}`: {state} ({sp['n_points']} points, complete: "
                     f"{sp['complete']}); {ex['n_corners_resolved']}/15 corners with both crossings resolved.")
    return L


def conclusion_md(doc: dict) -> list[str]:
    """What the measured screens say for #805 / #301, derived from the tables above."""
    tr, t = doc["trends"], doc["targets"]
    sc = doc["nominal_screen"][NOMINAL]
    pv = doc["pvt_comparison"]
    ca, cb = pv["control"], pv["candidate"]
    a, b = tr["load_width_ratio"], tr["tspr_width_um"]
    L = ["### Reading for #805 / #301 (derived from the tables above; targets unchanged)", ""]
    nom = ca["corners"].get(NOMINAL, {})
    if a.get("n_resolved", 0) >= 2 and "hysteresis_c" in nom:
        centre = (nom["t_trip_rising_c"]["midpoint"] + nom["t_reset_falling_c"]["midpoint"]) / 2
        L.append(f"- **A load-width-ratio resize sets the interval and nothing else.** Across {a['n_resolved']} ratios "
                 f"({a['x_range'][0]:.2f} → {a['x_range'][1]:.2f}) at tt/3.30 V the interval moves "
                 f"{a['interval_c']['slope_per_unit_x']:+.2f} °C per unit of ratio while the window centre moves "
                 f"{a['centre_c']['slope_per_unit_x']:+.2f} °C per unit; trip rises {a['trip_c']['slope_per_unit_x']:+.2f} "
                 f"and reset falls {a['reset_c']['slope_per_unit_x']:+.2f} °C per unit about the production centre of "
                 f"{fmt(centre)} °C.")
        r15 = 1.7 + (t["interval_c"] - nom["hysteresis_c"]["midpoint"]) / a["interval_c"]["slope_per_unit_x"]
        L.append(f"- At the production sense/reference bias, the ratio for the {t['interval_c']:g} °C nominal interval "
                 f"at tt/3.30 V interpolates to **{r15:.2f}** (`M_RCC1/2` W ≈ {r15 * sv.RCD_W:.1f} µm).")
    if b.get("n_resolved", 0) >= 2:
        L.append(f"- **The `M_TSPR` sense/reference bias moves the window.** Widening it from {b['x_range'][0]:g} to "
                 f"{b['x_range'][1]:g} µm at the held ratio shifts the centre {b['centre_c']['slope_per_unit_x']:+.2f} °C "
                 f"per µm (trip {b['trip_c']['slope_per_unit_x']:+.2f}, reset {b['reset_c']['slope_per_unit_x']:+.2f}) and "
                 f"costs {b['interval_c']['slope_per_unit_x']:+.2f} °C of interval per µm.")
    rows = [r for r in sc["ratio"] + sc["centering"] if "hysteresis_c" in r]
    if rows and "hysteresis_c" in nom:
        best = min(rows, key=lambda r: abs(r["t_trip_rising_c"]["error_c"]) + abs(r["t_reset_falling_c"]["error_c"])
                   + abs(r["hysteresis_c"]["error_c"]))
        L.append(f"- **Closest measured point to the DR-005 nominals at tt/3.30 V: `{best['variant']}`** (ratio "
                 f"{best['sizing']['rcc_w'] / sv.RCD_W:.2f}, `M_TSPR` {best['sizing']['tspr_w']:g} µm) — "
                 + ", ".join(f"{lab} {fmt(best[k]['midpoint'])} °C ({best[k]['error_c']:+.2f} vs {tgt:g})"
                             for lab, k, tgt in (("trip", "t_trip_rising_c", t["trip_c"]), ("reset", "t_reset_falling_c", t["reset_c"]),
                                                 ("interval", "hysteresis_c", t["interval_c"])))
                 + "; production — "
                 + ", ".join(f"{lab} {fmt(nom[k]['midpoint'])} °C ({nom[k]['error_c']:+.2f})"
                             for lab, k in (("trip", "t_trip_rising_c"), ("reset", "t_reset_falling_c"), ("interval", "hysteresis_c")))
                 + ".")
    ea, eb = pv["control_extrema"], pv["candidate_extrema"]
    L.append(f"- The candidate uses a load ratio of {cb['load_width_ratio']:.2f} and an `M_TSPR` width of "
             f"{cb['sizing']['tspr_w']:g} µm. Both crossings resolved at {eb['n_corners_resolved']} of "
             f"{len(CORNERS)} requested corners for the candidate and {ea['n_corners_resolved']} for the control.")
    if all(e.get(key) for e in (ea, eb) for key in ("min_trip_margin_above_rated_c", "smallest_cooling_interval_c")):
        cn = cb["corners"].get(NOMINAL, {})
        L.append(f"- Across the corners with bounds in each run, the candidate's minimum cooling interval is "
                 f"≥ {fmt(eb['smallest_cooling_interval_c']['value'])} °C (lower bound set at "
                 f"{_at(eb['smallest_cooling_interval_c'])}, control ≥ {fmt(ea['smallest_cooling_interval_c']['value'])} °C "
                 f"at {_at(ea['smallest_cooling_interval_c'])}). Its minimum trip margin above {t['rated_ceiling_c']:g} °C "
                 f"is ≥ {fmt(eb['min_trip_margin_above_rated_c']['value'])} °C (lower bound set at "
                 f"{_at(eb['min_trip_margin_above_rated_c'])}, control ≥ {fmt(ea['min_trip_margin_above_rated_c']['value'])} °C "
                 f"at {_at(ea['min_trip_margin_above_rated_c'])}).")
        if all("error_c" in c.get("t_trip_rising_c", {}) for c in (cn, nom)):
            L.append(f"- At tt/3.30 V the trip error relative to {t['trip_c']:g} °C is "
                     f"{cn['t_trip_rising_c']['error_c']:+.2f} °C (control {nom['t_trip_rising_c']['error_c']:+.2f} °C).")
    for v, sp in (doc.get("supplementary") or {}).items():
        if sp.get("status"):
            continue
        now = {k: c["t_trip_rising_c"].get("bracket_now") or c["t_trip_rising_c"].get("bracket")
               for k, c in sp["corners"].items() if c.get("t_trip_rising_c", {}).get("bracket_now") or "midpoint" in c.get("t_trip_rising_c", {})}
        floor = [k for k, c in sp["corners"].items() if "held already at the coldest grid point" in str(c.get("t_reset_falling_c", {}).get("error", ""))]
        if now:
            low = min(now, key=lambda k: now[k][0])
            near = sorted(k for k, br in now.items() if br[1] - t["rated_ceiling_c"] <= 25.0)
            L.append(f"- From the supplementary {'unfinished ' if sp['unfinished'] else ''}run (`{v}`, {len(now)} corners), the lowest "
                     f"trip bracket is {fmt(now[low][0])}–{fmt(now[low][1])} °C at {low}, i.e. at most "
                     f"{fmt(now[low][1] - t['rated_ceiling_c'])} °C above the {t['rated_ceiling_c']:g} °C rated ceiling. The trip lies within the 25 °C "
                     f"guard band of the ceiling at {len(near)} corner(s){': ' + ', '.join(near) if near else ''}"
                     + (f"; the reset is held already at the {floor and '130'} C coldest grid point at {len(floor)} corner(s) "
                        f"({', '.join(sorted(floor))}), i.e. at or below the search floor." if floor else "."))
    L += ["- The nominal screen identifies the load ratio as the interval adjustment and the sense/reference bias "
          "as the placement adjustment. Issue #301 tracks the interpretation of the 25 °C guard band.",
          "- **Absolute temperatures above 125 °C** are model extrapolation (Disclosed limits); mismatch margin is "
          "unmeasured (deterministic corners only).", ""]
    return L


def md(doc: dict) -> str:
    t = doc["targets"]
    hr = doc["historical_reference"]
    sc = doc["nominal_screen"][NOMINAL]
    pv = doc["pvt_comparison"]
    ca, cb = pv["control"], pv["candidate"]

    def run_summary(view: dict, resolved: int) -> str:
        source = ""
        if view.get("unfinished"):
            source = ", UNFINISHED: no result file, read from its point records"
        elif view.get("crossings_from_points"):
            source = ", crossings rebuilt from recorded points (see incomplete attempts under Disclosed limits)"
        elif not view["complete"]:
            source = ", incomplete result snapshot (see Disclosed limits)"
        return (f"`{view['record']}` ({view['n_points']} points, complete: {view['complete']}{source}; "
                f"both crossings resolved to tolerance at {resolved}/{len(CORNERS)} corners)")

    L = [f"# Comparator sizing record {doc['record_id']} (issue #907)", "",
         f"- **Record ID**: {doc['record_id']}",
         *([f"- **Supersedes**: `{doc['supersedes']}`"] if doc.get("supersedes") else []),
         "- **Experiment**: `thermal` — comparator sizing study against the DR-005 trip / reset / interval "
         "nominals: cross-coupled/diode load width ratio (`M_RCC1/2` against `M_RCD1/2`, production 17/10 = 1.7) "
         "and `M_TSPR` sense/reference centreing (production 7 µm), measured with the bench's own DR-005 staircase "
         "(`sim/thermal/run_sizing.py` driving `run_hysteresis.py` / `batch_thermal_staircase.py`, issues #511/#541) "
         "on the real LDO bench. Measurement only: states are recorded, no spec row, target or bound is applied or relaxed.",
         "- **Row under test**: spec/target-spec.md Thermal row per DR-005 — "
         f"{t['trip_c']:g} °C nominal trip / {t['reset_c']:g} °C nominal reset / {t['interval_c']:g} °C nominal interval, "
         f"above the {t['rated_ceiling_c']:g} °C rated-operation ceiling (untrimmed, PVT-loose by the DR's own wording). "
         "Every crossing above 125 °C runs the pinned BSIM models in extrapolation past DR-004's characterized axis.",
         f"- **Historical reference** (`{hr['record']}`, recomputed): tt/3.30 V trip/reset midpoints "
         f"{fmt(hr['nominal']['t_trip_rising_c']['midpoint'])} / {fmt(hr['nominal']['t_reset_falling_c']['midpoint'])} °C; "
         f"minimum lower-bound trip margin {fmt(hr['extrema']['min_trip_margin_above_rated_c']['value'])} °C above "
         f"{t['rated_ceiling_c']:g} °C at {_at(hr['extrema']['min_trip_margin_above_rated_c'])}; minimum lower-bound "
         f"interval {fmt(hr['extrema']['smallest_cooling_interval_c']['value'])} °C at "
         f"{_at(hr['extrema']['smallest_cooling_interval_c'])}; test-plan checks "
         f"{'all pass' if hr['all_checks_pass'] else 'FAIL: ' + str([k for k, v in hr['checks'].items() if not v])}.",
         "", "## Nominal screen at tt / 3.30 V", ""]
    L += ["### Load width ratio (sense/reference bias fixed at production)", ""] + \
         screen_table(sc["ratio"], "rcc_w")
    c0 = sc["centering"][0]
    L += ["", f"### Sense/reference centreing (ratio {sv.sizing_of(c0['variant'])['rcc_w'] / sv.RCD_W:.2f} = `{c0['variant']}` "
          "held fixed; `M_TSPR` widened)", ""] + screen_table(sc["centering"], "tspr_w")
    L += ["", "A crossing is `midpoint [bracket lo, bracket hi]`; the interval's conservative bound is the lower trip "
          "edge minus the upper reset edge. Δ columns are midpoint errors against the DR-005 nominals.", ""]
    L += trends_md(doc["trends"])
    rg = doc["control_reproduces_graded"]
    L += ["", "## 15-corner comparison: production control vs candidate", "",
          f"- **Control reproduces the graded record**: {rg['n_corners_identical']}/{len(CORNERS)} corners bracket-for-bracket "
          f"identical to `{rg['graded_record']}`"
          + (" (all identical)" if rg["all_identical"] else f"; differing: {rg['differing_corners']}, unbracketed: {rg['unbracketed_corners']}")
          + ".",
          f"- **Control**: {run_summary(ca, pv['control_bracketed_corners'])}; "
          f"**Candidate**: {run_summary(cb, pv['candidate_bracketed_corners'])}, "
          f"`M_RCC1/2` W = {cb['sizing']['rcc_w']:g} µm (ratio {cb['load_width_ratio']:.2f}), `M_TSPR` W = {cb['sizing']['tspr_w']:g} µm.",
          ""] + _corner_table(pv["per_corner"], ca, cb, "control", "cand")
    L += ["", "Δinterval is on the conservative lower bound (lower trip bracket edge − upper reset bracket edge); "
          "Δtrip / Δreset are on the midpoints. One bisection step = "
          f"{ca['bisection_tol_c']:g} °C.", "", "### Extrema (conservative bracket edges)", ""]
    for name, lab in (("control", "Production control"), ("candidate", "Candidate")):
        ex = pv[f"{name}_extrema"]
        L += [f"**{lab}** (`{pv[name]['record']}`; {ex['n_corners_resolved']}/15 corners with both crossings resolved"
              + (f"; unresolved: {', '.join(ex['unresolved_corners'])}" if ex["unresolved_corners"] else "") + "):", ""]
        L += _extrema_bullets(ex, name, pv[name], t) + [""]
        if ex["unresolved_corners"]:
            L += ["  Partial bisection brackets use the available point records. At each floor-limited corner, the "
                  "interval lower bound is the lower trip bracket edge minus the search floor. The actual minimum "
                  "interval and the corner where it occurs can differ from the smallest lower bound.", ""]
    L += supplementary_md(doc)
    L += conclusion_md(doc)
    pr = doc["pairing"]
    L += ["### Pairing and provenance", "",
          f"- Base revision `{pr['source_commit']}` (same for both: {pr['same_source_commit']}; bench digests identical: "
          f"{pr['bench_digests_identical']}); staircase testbench "
          f"sha256 `{str(pr['testbench_sha256'])[:16]}…` (same: {pr['same_testbench_sha256']}); production schematic "
          f"sha256 `{str(pr['dut_sch_sha256'])[:16]}…` (same: {pr['same_dut_schematic_sha256']}).",
          f"- Control bisection tolerance {pr['bisection_tol_c']:g} °C (same for candidate: "
          f"{pr['same_bisection_tol_c']}); search ceiling: control {gt(pr['grid_top_c']['control'])}, "
          f"candidate {gt(pr['grid_top_c']['candidate'])} (same: {pr['same_grid_top_c']}; the bench's default is "
          f"{gt(bts.GRID_TOP_C)}, issue #231).",
          f"- Submitter pin: sky130A @ open_pdks `{str((pr.get('pdk') or {}).get('pinned_commit'))[:12]}…` (same for both: "
          f"{pr['same_submitter_pdk']}). Executed worker PDK — control: "
          + "; ".join(f"{s['stamp_scope']} `{s['stamp_text']}` on {s['n_points']} points" for s in pr['worker_pdk']['control']['stamps'])
          + f", stamp comparison {pr['worker_pdk']['control']['pdk_stamp_comparison_status']}; candidate: "
          + "; ".join(f"{s['stamp_scope']} `{s['stamp_text']}` on {s['n_points']} points" for s in pr['worker_pdk']['candidate']['stamps'])
          + f", stamp comparison {pr['worker_pdk']['candidate']['pdk_stamp_comparison_status']}.",
          f"- Submitter-side `ngspice -v` `{pr['solver']}` (identical for both: {pr['same_tools']}); local netlister "
          f"`{pr['netlister']}`; declared baseline {json.dumps(pr.get('declared'))}. The simulator that actually ran "
          "is the worker's, below.",
          *_worker_jobs_md(pr["worker_jobs"]),
          f"- Executed environment agreement for jobs with solver reports: "
          f"**{agreement_text(pr['same_environment_for_covered_jobs'])}**. Across all recorded points: "
          f"**{agreement_text(pr['same_executed_environment'])}**.",
          f"- Geometry and netlist diffs: `netlist.diff` + `sizing.json` in each run directory "
          f"(control {pr['netlist_diffs']['control']}, candidate {pr['netlist_diffs']['candidate']}); every point "
          f"record under `<run>/points/`.", ""]
    L += ["### Disclosed limits", ""]
    for line in doc["limits"]:
        L.append(f"- {line}")
    L.append(f"- Mismatch margin: {doc['mismatch_margin']}.")
    L += ["", "### Cross-links", "",
          "- Fed to #805 (DR-008 restart-evidence reconciliation) and #301 (fresh ratification) for the #810 review.",
          "- Raw evidence: " + "; ".join(f"`{v['path']}`" for v in doc["variants"].values()) + ".",
          "- Historical graded record: `sim/thermal/hysteresis/" + hr["record"] + "/`.",
          ""]
    return "\n".join(L)


def agreement_text(value):
    return {True: "match", False: "different", None: "unknown"}[value]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--control", default="prod")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--ratio-screen", default="prod,r15,r185,r20,r235")
    ap.add_argument("--centering-screen", default="r185,r185_tspr9,r185_tspr11,r185_tspr13")
    ap.add_argument("--supplementary", action="append", default=[],
                    help="include the variant's newest 15-corner run, reading its result, incomplete snapshot "
                         "or available points (repeatable)")
    ap.add_argument("--allow-in-progress", action="store_true",
                    help="allow a run without a complete result.json, using the bench planner on its saved points "
                         "and retaining incomplete snapshots as run history")
    ap.add_argument("--limit", action="append", default=[], help="disclosed limit line (repeatable)")
    ap.add_argument("--supersedes", help="previous comparison record corrected by this publication")
    ap.add_argument("--dry-run", action="store_true", help="print to stdout, write nothing")
    args = ap.parse_args()

    control, cand = (rec_dir(v, latest=args.allow_in_progress, pvt=True) for v in (args.control, args.candidate))

    def read(rec: Path | None) -> dict | None:
        if rec is None:
            return None
        if not args.allow_in_progress:
            return load(rec, True)
        return load(rec, True) or load(rec) or points_view(rec)
    rc, rn = read(control), read(cand)
    if rc is None or rn is None:
        raise SystemExit("control and candidate must both have a 15-corner run with a complete result.json "
                         "(or pass --allow-in-progress to read an unfinished run from its points)")
    vc, vn = variant_view(control, rc), variant_view(cand, rn)
    variants = {}
    for v in sorted(set(args.ratio_screen.split(",")) | set(args.centering_screen.split(",")) | {args.control, args.candidate}):
        rec = rec_dir(v)
        if rec is not None:
            res = load(rec)
            if res:
                variants[v] = variant_view(rec, res)
    screen = {NOMINAL: {"ratio": screen_rows(args.ratio_screen.split(",")),
                        "centering": screen_rows(args.centering_screen.split(","))}}
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    doc = {
        "record_id": f"{stamp}-{pc.git_provenance(REPO)[:8]}-i907-sizing-compare",
        "issue": ISSUE, "evidence_kind": "sizing-comparison",
        "generated_by": shlex.join(["python3", "sim/thermal/compare_sizing.py", *sys.argv[1:]]),
        "supersedes": args.supersedes,
        "driver_sha256": pc.sha(Path(__file__).read_bytes()),
        "targets": TARGETS,
        "historical_reference": historical_reference(),
        "nominal_screen": screen,
        "trends": trends(screen[NOMINAL]),
        "pvt_comparison": {
            "control": vc, "candidate": vn, "per_corner": deltas(vc["corners"], vn["corners"]),
            "control_extrema": extrema(vc["corners"], control), "candidate_extrema": extrema(vn["corners"], cand),
            "control_bracketed_corners": sum(1 for c in vc["corners"].values() if "hysteresis_c" in c),
            "candidate_bracketed_corners": sum(1 for c in vn["corners"].values() if "hysteresis_c" in c),
        },
        "supplementary": supplementary(args.supplementary, control, rc, vc),
        "control_reproduces_graded": reproduces_graded(vc["corners"]),
        "pairing": pairing(control, cand, rc, rn) | {
            "declared": (rn.get("tools") or {}).get("declared"),
            "on_declared_baseline": (rn.get("tools") or {}).get("on_baseline")},
        "mismatch_margin": "unmeasured: deterministic process/supply corners only; no Monte Carlo draw was run "
                           "through the staircase, so no paired rising/falling crossings per mismatch sample exist",
        "limits": list(args.limit),
        "variants": variants,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    doc["limits"] = derived_limits(doc["pvt_comparison"]) + supplementary_limits(doc["supplementary"]) + doc["limits"]
    text_json = json.dumps(doc, indent=2) + "\n"
    text_md = md(doc)
    if args.dry_run:
        print(text_md)
        return 0
    out = HERE / "records" / doc["record_id"]
    reserve_record_id(HERE.parent / "build", "thermal", doc["record_id"], SystemExit)
    if any(out.with_suffix(suffix).exists() for suffix in (".json", ".md")):
        raise SystemExit(f"comparison {out.name} already exists")
    write_new_text(out.with_suffix(".json"), text_json)
    write_new_text(out.with_suffix(".md"), text_md)
    print(out.with_suffix(".md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

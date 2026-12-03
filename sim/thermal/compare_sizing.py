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
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "sim" / "bin"))
sys.path.insert(0, str(HERE))

import _probe_common as pc  # noqa: E402
import batch_thermal_staircase as bts  # noqa: E402
import run_hysteresis as rh  # noqa: E402
import sizing_variants as sv  # noqa: E402

ISSUE = 907
GRADED = HERE / "hysteresis" / "20261105-202028-97cd9a9e-qual-15corner"
TARGETS = {"trip_c": 150.0, "reset_c": 135.0, "interval_c": 15.0, "rated_ceiling_c": 125.0}
NOMINAL = "tt_3.30V"
CORNERS = [f"{p}_{v:.2f}V" for v in rh.SUPPLIES for p in rh.PROCESSES]


def rec_dir(variant: str) -> Path | None:
    """The variant's staircase record: a complete one if any, else the latest."""
    found = sorted((HERE / "hysteresis").glob(f"*-i907-{variant}"))
    if not found:
        return None
    done = [d for d in found if (d / "result.json").exists()]
    return done[-1] if done else found[-1]


def load(rec: Path) -> dict | None:
    f = rec / "result.json"
    return json.loads(f.read_text()) if f.exists() else None


def jsonl(rec: Path, name: str) -> list[dict]:
    f = rec / name
    if not f.exists():
        return []
    return [json.loads(ln) for ln in f.read_text().splitlines() if ln.strip()]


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
                status = "resolved; upper bracket edge is the ff search ceiling (no margin above it)"
            out[key] = {"bracket": [lo, hi], "midpoint": v["midpoint"], "error_c": v["midpoint"] - TARGETS[tgt],
                        "status": status}
        else:
            out[key] = {"error": v.get("error", "missing"), "status": "unresolved"}
    trip, reset = out["t_trip_rising_c"], out["t_reset_falling_c"]
    if "midpoint" in trip and "midpoint" in reset:
        out["hysteresis_c"] = {
            "midpoint": trip["midpoint"] - reset["midpoint"],
            "min": trip["bracket"][0] - reset["bracket"][1],  # conservative lower bound: lower trip edge - upper reset edge
            "max": trip["bracket"][1] - reset["bracket"][0],
            "error_c": trip["midpoint"] - reset["midpoint"] - TARGETS["interval_c"],
            "margin_above_rated_c": {"min": trip["bracket"][0] - TARGETS["rated_ceiling_c"],
                                     "midpoint": trip["midpoint"] - TARGETS["rated_ceiling_c"]},
        }
    return out


def variant_view(rec: Path, res: dict) -> dict:
    top_by_proc = {p: (res.get("grid_top_c") or bts.GRID_TOP_C).get(p) for p in rh.PROCESSES}
    corners = {}
    for k, c in res.get("corners", {}).items():
        proc = k.split("_")[0]
        corners[k] = corner_view(c, proc, top_by_proc[proc])
        corners[k]["dependent_points"] = c.get("dependent_points")
        corners[k]["en_reenable_by_temp"] = c.get("en_reenable_by_temp")
        corners[k]["cold_start_by_temp"] = c.get("cold_start_by_temp")
    sizing = json.loads((rec / "sizing.json").read_text()) if (rec / "sizing.json").exists() else {}
    return {
        "record": rec.name, "path": str(rec.relative_to(REPO)), "complete": res.get("complete"),
        "n_points": res.get("n_points"), "bisection_tol_c": res.get("bisection_tol_c"),
        "grid_top_c": res.get("grid_top_c"), "sizing": sizing.get("sizing"),
        "load_width_ratio": sizing.get("load_width_ratio"), "corners": corners,
        "failures": jsonl(rec, "failures.jsonl"), "refusals": jsonl(rec, "refusals.jsonl"),
        "incomplete_results": sorted(p.name for p in rec.glob("result-incomplete-*.json")),
    }


def extrema(corners: dict) -> dict:
    """The corners setting each DR-005-relevant extremum, from the conservative edges."""
    done = {k: c for k, c in corners.items() if "hysteresis_c" in c}
    unresolved = sorted(k for k, c in corners.items() if "hysteresis_c" not in c)

    def pick(sel, key):
        items = [(key(c), k) for k, c in done.items()]
        if not items:
            return None
        best = (min if sel == "min" else max)(items)
        ties = sorted(k for v, k in items if v == best[0])
        return {"value": best[0], "corner": best[1], "corners": ties}

    lo = lambda c: c["t_trip_rising_c"]["bracket"][0]  # noqa: E731
    hi = lambda c: c["t_trip_rising_c"]["bracket"][1]  # noqa: E731
    rlo = lambda c: c["t_reset_falling_c"]["bracket"][0]  # noqa: E731
    rhi = lambda c: c["t_reset_falling_c"]["bracket"][1]  # noqa: E731
    hmin = lambda c: c["hysteresis_c"]["min"]  # noqa: E731
    return {
        "n_corners_resolved": len(done), "unresolved_corners": unresolved,
        "min_trip_margin_above_rated_c": {**pick("min", lambda c: lo(c) - TARGETS["rated_ceiling_c"]),
                                          "note": "lower trip bracket edge minus the 125 C rated ceiling"},
        "highest_trip_c": {**pick("max", hi), "note": "upper trip bracket edge"},
        "reset_range_c": {"min": pick("min", rlo), "max": pick("max", rhi)},
        "smallest_cooling_interval_c": {**pick("min", hmin),
                                        "note": "lower trip bracket edge minus upper reset bracket edge"},
        "nominal_guard_band_c": {k: corners[k]["t_trip_rising_c"]["midpoint"] - TARGETS["rated_ceiling_c"]
                                 for k in (NOMINAL,) if k in done},
    }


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


def pairing(control: Path, cand: Path, a: dict, b: dict) -> dict:
    """What must be identical for both DUTs, checked rather than asserted."""
    pa, pb = a.get("pairing", {}), b.get("pairing", {})
    same = lambda k: pa.get(k) == pb.get(k) and pa.get(k) is not None  # noqa: E731
    return {
        "same_source_commit": same("source_commit"), "source_commit": pa.get("source_commit"),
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
        res = load(rec)
        row = {"variant": v, "record": rec.name, "sizing": sv.sizing_of(v),
               "load_width_ratio": sv.sizing_of(v)["rcc_w"] / sv.RCD_W,
               "complete": (res or {}).get("complete")}
        if res and NOMINAL in res.get("corners", {}):
            row.update(corner_view(res["corners"][NOMINAL], "tt", (res.get("grid_top_c") or bts.GRID_TOP_C).get("tt")))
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


def md(doc: dict) -> str:
    t = doc["targets"]
    hr = doc["historical_reference"]
    sc = doc["nominal_screen"][NOMINAL]
    pv = doc["pvt_comparison"]
    ca, cb = pv["control"], pv["candidate"]
    L = [f"# Comparator sizing record {doc['record_id']} (issue #907)", "",
         f"- **Record ID**: {doc['record_id']}",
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
         f"{t['rated_ceiling_c']:g} °C at {hr['extrema']['min_trip_margin_above_rated_c']['corner']}; minimum lower-bound "
         f"interval {fmt(hr['extrema']['smallest_cooling_interval_c']['value'])} °C at "
         f"{hr['extrema']['smallest_cooling_interval_c']['corner']}; test-plan checks "
         f"{'all pass' if hr['all_checks_pass'] else 'FAIL: ' + str([k for k, v in hr['checks'].items() if not v])}.",
         "", "## Nominal screen at tt / 3.30 V", ""]
    L += ["### Load width ratio (sense/reference bias fixed at production)", "",
          "| variant | W_RCC1/2 (µm) | ratio | trip (°C) | reset (°C) | interval (°C) | Δtrip vs 150 | Δreset vs 135 | Δinterval vs 15 | record |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in sc["ratio"]:
        if "t_trip_rising_c" not in r or "midpoint" not in r["t_trip_rising_c"]:
            L.append(f"| {r['variant']} | {r['sizing']['rcc_w']:g} | {r['load_width_ratio']:.2f} | unresolved | | | | | | {r['record']} |")
            continue
        tr, rs, h = r["t_trip_rising_c"], r["t_reset_falling_c"], r["hysteresis_c"]
        L.append(f"| {r['variant']} | {r['sizing']['rcc_w']:g} | {r['load_width_ratio']:.2f} | "
                 f"{fmt(tr['midpoint'])} [{fmt(tr['bracket'][0])}, {fmt(tr['bracket'][1])}] | "
                 f"{fmt(rs['midpoint'])} [{fmt(rs['bracket'][0])}, {fmt(rs['bracket'][1])}] | "
                 f"{fmt(h['midpoint'])} (min {fmt(h['min'])}, max {fmt(h['max'])}) | "
                 f"{tr['error_c']:+.4g} | {rs['error_c']:+.4g} | {h['error_c']:+.4g} | `{r['record']}` |")
    L += ["", f"### Sense/reference centreing (ratio {sc['centering'][0]['load_width_ratio']:.2f} = `{sc['centering'][0]['variant']}` "
          "held fixed; `M_TSPR` widened)", "",
          "| variant | W_TSPR (µm) | trip (°C) | reset (°C) | interval (°C) | Δtrip vs 150 | Δreset vs 135 | Δinterval vs 15 | record |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in sc["centering"]:
        if "t_trip_rising_c" not in r or "midpoint" not in r["t_trip_rising_c"]:
            L.append(f"| {r['variant']} | {r['sizing']['tspr_w']:g} | unresolved | | | | | | {r['record']} |")
            continue
        tr, rs, h = r["t_trip_rising_c"], r["t_reset_falling_c"], r["hysteresis_c"]
        L.append(f"| {r['variant']} | {r['sizing']['tspr_w']:g} | {fmt(tr['midpoint'])} [{fmt(tr['bracket'][0])}, {fmt(tr['bracket'][1])}] | "
                 f"{fmt(rs['midpoint'])} [{fmt(rs['bracket'][0])}, {fmt(rs['bracket'][1])}] | "
                 f"{fmt(h['midpoint'])} (min {fmt(h['min'])}, max {fmt(h['max'])}) | "
                 f"{tr['error_c']:+.4g} | {rs['error_c']:+.4g} | {h['error_c']:+.4g} | `{r['record']}` |")
    L += ["", "## 15-corner comparison: production control vs candidate", "",
          f"- **Control**: `{ca['record']}` ({ca['n_points']} points, complete: {ca['complete']}); "
          f"**Candidate**: `{cb['record']}` ({cb['n_points']} points, complete: {cb['complete']}), "
          f"`M_RCC1/2` W = {cb['sizing']['rcc_w']:g} µm (ratio {cb['load_width_ratio']:.2f}), `M_TSPR` W = {cb['sizing']['tspr_w']:g} µm.",
          "", "| corner | control trip | control reset | control interval | cand trip | cand reset | cand interval | Δtrip | Δreset | Δinterval |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for row in pv["per_corner"]:
        k = row["corner"]
        a, b = ca["corners"].get(k, {}), cb["corners"].get(k, {})

        def cell(c, key):
            v = c.get(key, {})
            return f"{fmt(v['midpoint'])} [{fmt(v['bracket'][0])}, {fmt(v['bracket'][1])}]" if "midpoint" in v else f"UNRESOLVED ({v.get('error', 'missing')})"

        def hcell(c):
            h = c.get("hysteresis_c")
            return f"{fmt(h['midpoint'])} ({fmt(h['min'])}–{fmt(h['max'])})" if h else "UNRESOLVED"

        def d(key):
            return f"{row[key]:+.4g}" if key in row else "—"
        L.append(f"| {k} | {cell(a, 't_trip_rising_c')} | {cell(a, 't_reset_falling_c')} | {hcell(a)} | "
                 f"{cell(b, 't_trip_rising_c')} | {cell(b, 't_reset_falling_c')} | {hcell(b)} | "
                 f"{d('delta_t_trip_rising_c_c')} | {d('delta_t_reset_falling_c_c')} | {d('delta_interval_min_c')} |")
    L += ["", "Δinterval is on the conservative lower bound (lower trip bracket edge − upper reset bracket edge); "
          "Δtrip / Δreset are on the midpoints. One bisection step = "
          f"{ca['bisection_tol_c']:g} °C.", "", "### Extrema (conservative bracket edges)", ""]
    for name, lab in (("control", "Production control"), ("candidate", "Candidate")):
        ex = pv[f"{name}_extrema"]
        mm, ht, rr, sm = (ex["min_trip_margin_above_rated_c"], ex["highest_trip_c"], ex["reset_range_c"],
                          ex["smallest_cooling_interval_c"])
        L += [f"**{lab}** (`{pv[name]['record']}`; {ex['n_corners_resolved']}/15 corners with both crossings resolved"
              + (f"; unresolved: {', '.join(ex['unresolved_corners'])}" if ex['unresolved_corners'] else "") + "):",
              "",
              f"- Smallest trip margin above the {t['rated_ceiling_c']:g} °C rated ceiling: "
              f"**{fmt(mm['value'])} °C** at {mm['corner']} (lower trip bracket edge) — the observed guard band."
              if mm else "- Smallest trip margin: no resolved corner",
              f"- Highest trip: {fmt(ht['value'])} °C (upper bracket edge) at {ht['corner']}" if ht else "- Highest trip: unresolved",
              f"- Reset range: {fmt(rr['min']['value'])}–{fmt(rr['max']['value'])} °C "
              f"(lower edge at {rr['min']['corner']}, upper edge at {rr['max']['corner']})" if rr and rr["min"] and rr["max"] else "- Reset range: unresolved",
              f"- Smallest cooling interval (conservative lower bound): **{fmt(sm['value'])} °C** at {sm['corner']}" if sm else "- Smallest interval: unresolved",
              f"- Nominal (tt/3.30 V) trip margin above {t['rated_ceiling_c']:g} °C: "
              f"{fmt(pv[name]['corners'].get(NOMINAL, {}).get('hysteresis_c', {}).get('margin_above_rated_c', {}).get('midpoint'))} °C (midpoint)",
              ""]
    pr = doc["pairing"]
    L += ["### Pairing and provenance", "",
          f"- Base revision `{pr['source_commit']}` (same for both: {pr['same_source_commit']}); staircase testbench "
          f"sha256 `{str(pr['testbench_sha256'])[:16]}…` (same: {pr['same_testbench_sha256']}); production schematic "
          f"sha256 `{str(pr['dut_sch_sha256'])[:16]}…` (same: {pr['same_dut_schematic_sha256']}).",
          f"- Bench, load, disturbance, coarse grid and bisection tolerance {pr['bisection_tol_c']:g} °C identical "
          f"(tolerance same: {pr['same_bisection_tol_c']}); ff search ceiling: control {pr['grid_top_c']['control']}, "
          f"candidate {pr['grid_top_c']['candidate']} (same: {pr['same_grid_top_c']}).",
          f"- Submitter pin: sky130A @ open_pdks `{str(pr['pdk'].get('pinned_commit'))[:12]}…` (same for both: "
          f"{pr['same_submitter_pdk']}). Executed worker PDK — control: "
          + "; ".join(f"{s['stamp_scope']} `{s['stamp_text']}` on {s['n_points']} points" for s in pr['worker_pdk']['control']['stamps'])
          + f", stamp comparison {pr['worker_pdk']['control']['pdk_stamp_comparison_status']}; candidate: "
          + "; ".join(f"{s['stamp_scope']} `{s['stamp_text']}` on {s['n_points']} points" for s in pr['worker_pdk']['candidate']['stamps'])
          + f", stamp comparison {pr['worker_pdk']['candidate']['pdk_stamp_comparison_status']}.",
          f"- Solver: remote `{pr['solver']}` (same for both: {pr['same_tools']}); local netlister `{pr['netlister']}`; "
          f"declared baseline {json.dumps(pr.get('declared'))}.",
          f"- Geometry and netlist diffs: `netlist.diff` + `sizing.json` in each run directory "
          f"(control {pr['netlist_diffs']['control']}, candidate {pr['netlist_diffs']['candidate']}); every point "
          f"record under `<run>/points/`.", ""]
    L += ["### Disclosed limits", ""]
    for line in doc["limits"]:
        L.append(f"- {line}")
    L += ["", "### Cross-links", "",
          "- Fed to #805 (DR-008 restart-evidence reconciliation) and #301 (fresh ratification) for the #810 review.",
          "- Raw evidence: " + "; ".join(f"`{v['path']}`" for v in doc["variants"].values()) + ".",
          "- Historical graded record: `sim/thermal/hysteresis/" + hr["record"] + "/`.",
          ""]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--control", default="prod")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--ratio-screen", default="prod,r15,r185,r20,r235")
    ap.add_argument("--centering-screen", default="r185,r185_tspr9,r185_tspr11,r185_tspr13")
    ap.add_argument("--limit", action="append", default=[], help="disclosed limit line (repeatable)")
    ap.add_argument("--dry-run", action="store_true", help="print to stdout, write nothing")
    args = ap.parse_args()

    control, cand = rec_dir(args.control), rec_dir(args.candidate)
    if control is None or cand is None or load(control) is None or load(cand) is None:
        raise SystemExit("control and candidate records must both exist with a result.json")
    rc, rn = load(control), load(cand)
    vc, vn = variant_view(control, rc), variant_view(cand, rn)
    variants = {}
    for v in sorted(set(args.ratio_screen.split(",")) | set(args.centering_screen.split(",")) | {args.control, args.candidate}):
        rec = rec_dir(v)
        if rec is not None:
            res = load(rec)
            if res:
                variants[v] = variant_view(rec, res)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    doc = {
        "record_id": f"{stamp}-{pc.git_provenance(REPO)[:8]}-i907-sizing-compare",
        "issue": ISSUE, "evidence_kind": "sizing-comparison",
        "generated_by": "python3 sim/thermal/compare_sizing.py " + " ".join(sys.argv[1:]),
        "driver_sha256": pc.sha(Path(__file__).read_bytes()),
        "targets": TARGETS,
        "historical_reference": historical_reference(),
        "nominal_screen": {NOMINAL: {"ratio": screen_rows(args.ratio_screen.split(",")),
                                     "centering": screen_rows(args.centering_screen.split(","))}},
        "pvt_comparison": {
            "control": vc, "candidate": vn, "per_corner": deltas(vc["corners"], vn["corners"]),
            "control_extrema": extrema(vc["corners"]), "candidate_extrema": extrema(vn["corners"]),
        },
        "pairing": pairing(control, cand, rc, rn) | {
            "declared": (rn.get("tools") or {}).get("declared"),
            "on_declared_baseline": (rn.get("tools") or {}).get("on_baseline")},
        "mismatch_margin": "unmeasured: deterministic process/supply corners only; no Monte Carlo draw was run "
                           "through the staircase, so no paired rising/falling crossings per mismatch sample exist",
        "limits": list(args.limit),
        "variants": variants,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    text_json = json.dumps(doc, indent=2) + "\n"
    text_md = md(doc)
    if args.dry_run:
        print(text_md)
        return 0
    out = HERE / "records" / doc["record_id"]
    out.with_suffix(".json").write_text(text_json)
    out.with_suffix(".md").write_text(text_md)
    print(out.with_suffix(".md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

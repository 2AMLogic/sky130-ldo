#!/usr/bin/env python3
"""Issue #907: run the bench's own DR-005 trip/reset staircase on a SIZING VARIANT.

Drives `sim/thermal/run_hysteresis.py` + `sim/bin/batch_thermal_staircase.py`
(issues #511/#541) -- the same bench (tb_thermal_trip.sch: the real LDO, C_OUT,
R_LOAD), load, disturbance, coarse grid, bisection planner, dependent-point round
and append-only point records as every thermal record -- over the committed
production DUT (`--variant prod`, the control) or a sizing variant of its
regenerative thermal comparator (`sizing_variants.py`: cross-coupled/diode load
width ratio, M_TSPR sense/reference centreing). Only the DUT body differs.

`run_hysteresis.run_batch` is called as is (its `provenance` argument adds this
study's issue, variant, sizing, netlist digests and command line to the result);
the netlist diff and the sizing inputs are stored next to it, so each reported
threshold links back to its geometry, its netlist and its base revision.

Evidence is append-only under sim/thermal/hysteresis/<stamp>-<sha>-i907-<variant>/
never overwriting an earlier record; `--resume DIR` continues an interrupted one.
There is NO local fallback: a capacity refusal is recorded in refusals.jsonl and
the run exits non-zero (re-run with --resume). States are recorded; no spec row,
target or bound is applied or relaxed here.

Usage:
  python3 sim/thermal/run_sizing.py --variant r185 [--corners tt:3.30,...] [--resume DIR]
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import shlex
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "sim" / "bin"))
sys.path.insert(0, str(HERE))

import _probe_common as pc  # noqa: E402
import run_hysteresis as rh  # noqa: E402
import sizing_variants as sv  # noqa: E402
from _pdk_env import git_state, load_pin, resolve_pdk, tool_versions  # noqa: E402
from _record_common import write_new_text  # noqa: E402
from watch_worker_jobs import record_reports  # noqa: E402


def measurement_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    ap.add_argument("--corners", help="comma list of <process>:<supply>; default all 15")
    ap.add_argument("--tol", type=float, help="bisection bracket width (default 0.3125 C)")
    ap.add_argument("--grid-top", help="per-process bisection upper bound, e.g. ff:185 (default ff:180)")
    return ap


def measurement_settings(args, original=None) -> dict:
    settings = dict(original or {"corners": rh.parse_corners(""), "bisection_tol_c": 0.3125,
                                 "grid_top_c": dict(rh.bts.GRID_TOP_C)})
    if args.corners is not None:
        settings["corners"] = rh.parse_corners(args.corners)
    if args.tol is not None:
        settings["bisection_tol_c"] = args.tol
    if args.grid_top is not None:
        settings["grid_top_c"] = {p: float(t) for p, t in (s.split(":") for s in args.grid_top.split(","))}
    settings["corners"] = [list(pair) for pair in settings["corners"]]
    return settings


def recorded_settings(sizing: dict) -> dict:
    if "measurement_settings" in sizing:
        return sizing["measurement_settings"]
    # Records made before settings were structured kept the initial command,
    # sometimes followed by a semicolon and a later resume command.
    command = sizing["command"].split("; ", 1)[0]
    args, _ = measurement_parser().parse_known_args(shlex.split(command))
    return measurement_settings(args)


def main() -> int:
    ap = argparse.ArgumentParser(parents=[measurement_parser()])
    ap.add_argument("--variant", required=True, choices=sorted(sv.VARIANTS))
    ap.add_argument("--resume", type=Path, default=None, help="existing record dir to continue")
    ap.add_argument("--max-in-flight", type=int, default=12)
    ap.add_argument("--capacity-retries", type=int, default=2)
    ap.add_argument("--capacity-wait-s", type=int, default=600)
    args = ap.parse_args()
    original = None
    if args.resume:
        original = json.loads((args.resume / "sizing.json").read_text())
        if original["variant"] != args.variant:
            ap.error("variant differs from the original run")
    saved = recorded_settings(original) if original else None
    settings = measurement_settings(args, saved)
    if saved and settings != saved:
        ap.error("measurement settings differ from the original run; start a new record")
    args.grid_top_c = settings["grid_top_c"]
    args.tol = settings["bisection_tol_c"]
    corners = settings["corners"]

    pin = load_pin()
    pdk = resolve_pdk(pin)
    git = git_state()
    invocation = {
        "command": shlex.join(["python3", "sim/thermal/run_sizing.py", *sys.argv[1:]]),
        "tools": tool_versions(),
        "measurement_settings": settings,
        "pdk_pin": pin["open_pdks_commit"],
    }
    driver = {
        "source_commit": pc.git_provenance(REPO),
        "driver_sha256": pc.sha(Path(__file__).read_bytes()),
        "sizing_variants_py_sha256": pc.sha((HERE / "sizing_variants.py").read_bytes()),
        "run_hysteresis_py_sha256": pc.sha((HERE / "run_hysteresis.py").read_bytes()),
        "batch_thermal_staircase_py_sha256": pc.sha((REPO / "sim" / "bin" / "batch_thermal_staircase.py").read_bytes()),
    }
    if original:
        out = args.resume
        if (out / "result.json").exists():
            ap.error(f"{out} is already complete; start a new record")
        netlist = (out / "netlist.spice").read_bytes()
        if pc.sha(netlist) != original["pairing"]["variant_netlist_sha256"]:
            ap.error("saved netlist differs from its original sizing digest")
        if original["sizing"] != sv.sizing_of(args.variant):
            ap.error("variant geometry differs from its original sizing")
        stamps = rh.summarize_worker_pdk(rh.load_points(out).values(), pin["open_pdks_commit"])
        if (original.get("pdk_pin", pin["open_pdks_commit"]) != pin["open_pdks_commit"]
                or any(s["open_pdks_commit"] and not s["matches_pin"] for s in stamps["distinct_stamps"])):
            ap.error("PDK pin differs from the original measurement")
        name = f"resume-{dt.datetime.now(dt.timezone.utc):%Y%m%d-%H%M%S-%f}.json"
        invocation["pairing"] = {**original["pairing"], **driver}
        write_new_text(out / name, json.dumps(invocation, indent=2) + "\n")
        return rh.run_batch(args, pdk, pin, git, out.name, out, netlist.decode().splitlines(), corners,
                            provenance={**original, "resume_invocation": name}, record_reports=record_reports)

    with tempfile.TemporaryDirectory(prefix="i907-th-nl-") as nl:
        body, n_expr = rh.netlist_body_for_staircase(pdk, Path(nl))
    raw = "\n".join(body) + "\n"
    edited, notes = sv.apply_variant(raw, args.variant)
    problems = sv.check_variant(raw, edited, args.variant)
    if problems:
        raise SystemExit("variant invariant check failed: " + "; ".join(problems))
    body = edited.splitlines()

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    rec_id = f"{stamp}-{git['sha'][:8]}-i907-{args.variant}"
    out = HERE / "hysteresis" / rec_id
    out.mkdir(parents=True, exist_ok=False)  # append-only: never reuse a record directory
    (out / "netlist.spice").write_text(edited)
    (out / "netlist.diff").write_text("".join(difflib.unified_diff(
        raw.splitlines(True), edited.splitlines(True), "netlist.prod.spice", f"netlist.{args.variant}.spice")))

    provenance = {
        **invocation,
        "issue": 907,
        "variant": args.variant,
        "sizing": sv.sizing_of(args.variant),
        "load_width_ratio": sv.sizing_of(args.variant)["rcc_w"] / sv.RCD_W,
        "edit_notes": notes,
        "variant_invariant_problems": problems,
        "xschem_expr_substitutions": n_expr,
        "note": "issue #907 comparator sizing study on the bench's own DR-005 procedure "
                "(run_hysteresis.py / batch_thermal_staircase.py, issues #511/#541), reused as is; only "
                "the DUT sizing differs (variant, sizing above; netlist.diff in this directory). "
                "Measurement only: states are recorded, no spec row, target or bound is applied or relaxed.",
        "pairing": {
            **driver,
            "testbench_sha256": pc.sha((HERE / "testbench" / "tb_thermal_trip.sch").read_bytes()),
            "dut_sch_sha256": pc.sha((REPO / "design" / "ldo_3v3in_1v8out.sch").read_bytes()),
            "prod_netlist_sha256": pc.sha(raw.encode()),
            "variant_netlist_sha256": pc.sha(edited.encode()),
        },
    }
    write_new_text(out / "sizing.json", json.dumps(provenance, indent=2) + "\n")
    return rh.run_batch(args, pdk, pin, git, rec_id, out, body, corners,
                        provenance=provenance, record_reports=record_reports)


if __name__ == "__main__":
    sys.exit(main())

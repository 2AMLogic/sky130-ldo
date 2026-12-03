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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True, choices=sorted(sv.VARIANTS))
    ap.add_argument("--corners", default="", help="comma list of <process>:<supply>; default all 15")
    ap.add_argument("--resume", type=Path, default=None, help="existing record dir to continue")
    ap.add_argument("--tol", type=float, default=0.3125, help="bisection bracket width (C)")
    ap.add_argument("--max-in-flight", type=int, default=12)
    ap.add_argument("--capacity-retries", type=int, default=2)
    ap.add_argument("--capacity-wait-s", type=int, default=600)
    ap.add_argument("--grid-top", default="", help="per-process bisection upper bound, e.g. ff:180; "
                    "default is the bench's ff:180 lowered bound of issue #231")
    args = ap.parse_args()
    args.grid_top_c = (dict((a, float(b)) for a, b in (x.split(":") for x in args.grid_top.split(",")))
                       if args.grid_top else dict(rh.bts.GRID_TOP_C))
    corners = rh.parse_corners(args.corners)

    pin = load_pin()
    pdk = resolve_pdk(pin)
    git = git_state()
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
    out = args.resume or (HERE / "hysteresis" / rec_id)
    if args.resume:
        rec_id = out.name
        if (out / "result.json").exists():
            raise SystemExit(f"{out} is already complete; evidence is append-only, start a new record")
        if (out / "netlist.spice").read_text() != edited:
            raise SystemExit("netlist differs from the record being resumed; start a new record")
    else:
        out.mkdir(parents=True, exist_ok=False)  # append-only: never reuse a record directory
        (out / "netlist.spice").write_text(edited)
        (out / "netlist.diff").write_text("".join(difflib.unified_diff(
            raw.splitlines(True), edited.splitlines(True), "netlist.prod.spice", f"netlist.{args.variant}.spice")))

    command = "python3 sim/thermal/run_sizing.py " + " ".join(sys.argv[1:])
    if args.resume:  # sizing.json is rewritten below, so the original command is carried in the new one
        prior = json.loads((out / "sizing.json").read_text()).get("command", "") if (out / "sizing.json").exists() else ""
        command = (f"{prior}; " if prior else "") + f"python3 sim/thermal/run_sizing.py --resume {out}"
    provenance = {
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
            "source_commit": pc.git_provenance(REPO),
            "driver_sha256": pc.sha(Path(__file__).read_bytes()),
            "sizing_variants_py_sha256": pc.sha((HERE / "sizing_variants.py").read_bytes()),
            "run_hysteresis_py_sha256": pc.sha((HERE / "run_hysteresis.py").read_bytes()),
            "batch_thermal_staircase_py_sha256": pc.sha((REPO / "sim" / "bin" / "batch_thermal_staircase.py").read_bytes()),
            "testbench_sha256": pc.sha((HERE / "testbench" / "tb_thermal_trip.sch").read_bytes()),
            "dut_sch_sha256": pc.sha((REPO / "design" / "ldo_3v3in_1v8out.sch").read_bytes()),
            "prod_netlist_sha256": pc.sha(raw.encode()),
            "variant_netlist_sha256": pc.sha(edited.encode()),
        },
        "tools": tool_versions(),
        "command": command,
    }
    (out / "sizing.json").write_text(json.dumps({k: v for k, v in provenance.items() if k != "tools"}, indent=2) + "\n")
    return rh.run_batch(args, pdk, pin, git, rec_id, out, body, corners, provenance=provenance)


if __name__ == "__main__":
    sys.exit(main())

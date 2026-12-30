#!/usr/bin/env python3
"""PVT corner runner for sky130-ldo.

Netlists an xschem testbench, sweeps a process/voltage/temperature matrix
through ngspice against the pinned sky130 PDK, and writes an append-only
evidence record under sim/<experiment-slug>/. See sim/README.md for the
record format and the rules the runner enforces.

Ported from the sibling sky130-bandgap repo's sim/bin/corner-run.py (same
PDK, same pin, same harness convention -- issue #2), with two additions:
`--check-env` (a fast toolchain/PDK liveness check for sim/selftest.sh) and
`--no-write` (run every corner for real but skip persisting the evidence
record, so a CI selftest run does not mint new evidence on every push).

The reusable library layers live in importable sibling modules, because this
file's name has a hyphen and cannot be `import`ed: PDK resolution, toolchain
checks, provenance and xschem netlisting in `_pdk_env.py`, the Markdown record
renderers in `_corner_report.py` (both issue #827), the `klt sim` batch
backend in `_batch_backend.py` (issue #580) and the shared types and graders
in `_corner_model.py`. Manifest loading, local ngspice runs and campaign grading
live in `_corner_local.py`. This module re-exports the public runner helpers,
so `corner_run.<name>` keeps resolving for `load_corner_run_module()`
consumers.

Usage
-----
    sim/bin/corner-run.py sim/pdk-smoke                     # full PVT matrix
    sim/bin/corner-run.py sim/pdk-smoke --quick \\
        --subset-reason "harness liveness check"            # 3-point subset
    sim/bin/corner-run.py --print-env                       # PDK env exports
    sim/bin/corner-run.py --check-env                       # toolchain/PDK check
    sim/bin/corner-run.py --check-env --require-pdk         # ... tool drift is a FAIL

The runner never edits or deletes an existing record: it refuses to start if
the record id it would mint already exists on disk.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess  # noqa: F401  (re-exported for callers patching the runner)
import sys
import time  # noqa: F401  (re-exported for callers patching the runner)
from datetime import datetime, timezone
from pathlib import Path

import batch_line_regulation as blr  # noqa: F401  (re-exported; tests call corner_run.blr)
from ramp_monotonicity import evaluate_legs, ramp_check  # noqa: F401  (re-exported)
from xschem_exprs import eval_xschem_exprs  # noqa: F401  (re-exported; tests call corner_run.eval_xschem_exprs)
from _klt_sim import CAPACITY_RETRY_BACKOFF_S, CAPACITY_RETRY_BUDGET_S  # noqa: F401  (re-exported for tests)
from _record_common import (
    build_input_fingerprint,
    is_finite_number as _finite_number,  # noqa: F401  (re-exported)
    pvt_input_sections,
    reserve_record_id,
)
import _evidence_store
from _corner_model import (  # noqa: F401  (re-exported: corner_run.<name> is a public surface)
    BUILD_DIR,
    Corner,
    Experiment,
    HarnessError,
    Measurement,
    PDK_PIN_FILE,
    Pdk,
    REPO_ROOT,
    SIM_DIR,
    SOLVER_DIAGNOSTIC_MARKERS,
    SPICEINIT_FILE,
    XSCHEMRC_FILE,
    compare_tool_versions,
    detect_solver_diagnostic,
    fmt_temp,
    grade_bounds,
    grade_check,
    leg_values,
    parse_tool_version,
    unique_in_order,
    window_legs,
)
from _corner_local import (  # noqa: F401  (re-exported: corner_run.<name> is a public surface)
    GRID_FAILURE_CAP,
    MEAS_RE,
    build_deck,
    build_matrix,
    exit_note,
    expand_measurements,
    fmt_spice_value,
    grid_coverage,
    leg_measurement_name,
    load_experiment,
    parse_measurements,
    run_corner,
    signal_name,
    spread_checks,
    window_leg_lines,
)
from _batch_backend import (  # noqa: F401  (re-exported: corner_run.<name> is a public surface)
    BATCH_ALLOWLIST,
    BATCH_REFUSAL_HINT,
    BatchGroup,
    batch_legs,
    batch_remote_info,
    batch_tools,
    build_batch_netlist,
    build_batch_request,
    check_batch_supported,
    check_cold_start_batch_shape,
    check_ac_leg_grid_batch_shape,
    check_endpoint_batch_shape,
    check_window_grid_batch_shape,
    cold_start_step,
    ac_grid_deck,
    endpoint_deck,
    endpoint_module,
    endpoint_step,
    finalize_ac_grid_results,
    finalize_endpoint_results,
    group_batch_requests,
    is_ac_leg_grid,
    is_cold_start_crossing,
    is_endpoint_adapter,
    is_ramp_trace_grid,
    klt_binary,
    leg_template_name,
    loop_gain_adapter_info,
    merge_leg_parts,
    normalize_ac_grid_response,
    normalize_batch_response,
    normalize_endpoint_response,
    normalize_startup_response,
    prepare_batch_requests,
    run_batch,
    run_klt_batch,
    spiceinit_lines,
    startup_ramp_adapter_info,
    window_grid_step,
)
from _pdk_env import (  # noqa: F401  (re-exported: corner_run.<name> is a public surface)
    TOOL_VERSION_FLAGS,
    check_env,
    declared_tool_versions,
    default_author,
    first_line,
    git_state,
    installed_commit,
    load_pin,
    netlist_body,
    netlist_with_xschem,
    print_env,
    resolve_pdk,
    spiceinit_log_section,
    spiceinit_provenance,
    tool_versions,
)
from _corner_report import (  # noqa: F401  (re-exported: corner_run.<name> is a public surface)
    cold_start_adapter_info,
    endpoint_adapter_info,
    render_batch_execution,
    render_record,
    render_window_grid,
)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def csv_list(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def csv_floats(value: str) -> list[float]:
    return [float(v) for v in csv_list(value)]


def _int_at_least(minimum: int):
    def parse(value: str) -> int:
        number = int(value)
        if number < minimum:
            raise argparse.ArgumentTypeError(f"must be at least {minimum}, got {number}")
        return number

    parse.__name__ = "int"
    return parse


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="PVT corner runner for sky130-ldo (see sim/README.md)"
    )
    p.add_argument("experiment", nargs="?", help="path to sim/<experiment-slug>/")
    p.add_argument("--print-env", action="store_true", help="print PDK env exports and exit")
    p.add_argument(
        "--check-env",
        action="store_true",
        help="check ngspice/xschem/ciel/PDK are usable and exit (0 if all OK)",
    )
    p.add_argument(
        "--require-pdk",
        action="store_true",
        help="with --check-env: a tool version differing from sim/pdk.json 'tools' "
        "is a FAIL instead of a WARN",
    )
    p.add_argument("--process", type=csv_list, help="process corners (default: manifest)")
    p.add_argument("--temp", type=csv_floats, help="temperatures in °C (default: manifest)")
    p.add_argument("--supply", type=csv_floats, help="supply voltages (default: manifest)")
    p.add_argument("--quick", action="store_true", help="run the manifest's quick_subset only")
    p.add_argument(
        "--subset-reason",
        default="",
        help="why a subset of the full PVT matrix is acceptable (required for subsets)",
    )
    p.add_argument(
        "--leg-order",
        type=csv_list,
        help="window_grid leg execution order (a permutation of the declared legs); "
        "leg-order independence smoke check, issue #313",
    )
    p.add_argument("--supersedes", default="", help="record id this run supersedes")
    p.add_argument("--author", default="", help="record author (default: git user.email)")
    p.add_argument("--timeout", type=int, default=300, help="per-corner ngspice timeout (s)")
    p.add_argument(
        "--backend",
        choices=["local", "batch"],
        default="local",
        help="execution backend. `local` (default) runs ngspice here, one process per "
        "corner. `batch` hands the grid to `klt sim --backend batch` (one request per "
        "supply value, and per window-grid leg); opt-in and bounded to the unchanged "
        "sim/pdk-smoke shape, the sim/load-transient window grid and the validated "
        "sim/dropout-vs-load cold-start crossing -- every other experiment is "
        "refused (see sim/README.md, \"Batch backend\")",
    )
    p.add_argument(
        "--batch-concurrency",
        type=_int_at_least(1),
        default=1,
        help="(batch only) number of klt sim requests in flight at once (default 1)",
    )
    p.add_argument(
        "--batch-launch-attaches",
        type=_int_at_least(0),
        default=0,
        help="(batch only) when klt reports a launch of unknown outcome, try to collect that "
        "job with `klt sim --attach` up to this many times; never relaunches (default 0)",
    )
    p.add_argument(
        "--resume-from",
        metavar="RUN_DIR",
        help="batch only: finish an earlier failed run, given its `scratch run dir`. "
        "Requests with a usable saved response are reused, the rest run under "
        "`klt sim --resume`; refused if any request no longer matches",
    )
    p.add_argument(
        "--allow-pdk-mismatch",
        action="store_true",
        help="run even if the installed PDK differs from the sim/pdk.json pin",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="netlist and print the corner list and one deck, run nothing, write nothing",
    )
    p.add_argument(
        "--no-write",
        action="store_true",
        help="run every corner for real (ngspice included) but do not write an "
        "evidence record under sim/<experiment>/ -- for CI/selftest liveness runs "
        "that should not mint new evidence on every push",
    )
    return p.parse_args(argv)


def _format_corner_line(i: int, total: int, corner: Corner, res: dict) -> str:
    summary = ", ".join(
        f"{c['name']}={'n/a' if c['value'] is None else format(c['value'], '.6g')}"
        for c in res["measurements"]
    )
    return f"[{i:>3}/{total}] {corner.id:<20} {'PASS' if res['pass'] else 'FAIL'}  {summary}"


def _batch_adapter_info(exp: Experiment) -> dict | None:
    if is_endpoint_adapter(exp):
        return endpoint_adapter_info(exp)
    if is_cold_start_crossing(exp):
        return cold_start_adapter_info(exp)
    if is_ac_leg_grid(exp):
        return loop_gain_adapter_info(exp)
    if is_ramp_trace_grid(exp):
        return startup_ramp_adapter_info(exp)
    return None


def _print_batch_dry_run(
    exp: Experiment,
    matrix: list[Corner],
    prepared: list[tuple[BatchGroup, Path, dict]],
) -> None:
    ad = _batch_adapter_info(exp)
    if ad is not None:
        print(f"\n-- batch adapter {ad['name']} (issue #{ad['issue']}) --")
        for endpoint in ad.get("endpoints", []):
            print(
                f"  {endpoint['step']}: {endpoint['analysis']}; VIN={endpoint['vin']} I_LOAD={endpoint['iload']}"
            )
            for line in endpoint["sources"].values():
                print(f"    source (request netlist): {line}")
            for card in endpoint["cards"]:
                print(f"    card : {card}")
        if "step" in ad:
            print(f"  step {ad['step']}: {ad['analysis']}")
        if "esr_groups" in ad:
            print(f"  {ad['analysis']}; extra ngspice init: {ad['ngspice_init_extra']}")
            for g in ad["esr_groups"]:
                print(
                    f"  ESR group {g['key']}: request netlist `{g['hesr_line']}`; legs {', '.join(g['legs'])}"
                )
        if "waveform_signal" in ad:
            print(f"  analysis {ad['analysis']}; waveform signal {ad['waveform_signal']}")
        for card in ad.get("cards", []):
            print(f"  card : {card}")
        for line in ad.get("validated_stimulus", []):
            print(f"  stimulus (verified in each request netlist): {line}")
        if "ramp_tolerance_v" in ad:
            print(f"  ramp tolerance: {ad['ramp_tolerance_v']} V (strict, unchanged)")
            print(f"  traces: {ad['trace_source']}")
    print("\n-- corner list --")
    for corner in matrix:
        print(f"  {corner.id}")
    for group, _, request in prepared:
        print(f"\n-- klt sim request {group.key} (dry run; netlist: {request['netlist']}) --")
        print(json.dumps(request, indent=2))
    print("\n(dry run: klt sim not invoked, nothing submitted, nothing written under sim/<experiment>/)")


_REQUESTS_DIR = "klt-requests"
_RESPONSES_DIR = "klt-responses"
_REQUEST_NETLISTS_DIR = "klt-request-netlists"


def _stage_batch_artifacts(
    exp: Experiment,
    record: dict,
    store: _evidence_store.EvidenceRun,
    execution: dict,
    batch_logs: dict[str, str],
) -> None:
    record_id = record["record_id"]
    record["backend"] = "batch"
    record["tools"] = batch_tools(record["tools"], execution)
    link_reqs, link_resps, link_nets = {}, {}, {}
    for rq in execution["requests"]:
        key = rq["key"]
        request_file = Path(rq["request_file"])
        for directory, src, ext, links in (
            (_REQUESTS_DIR, request_file, "json", link_reqs),
            (_RESPONSES_DIR, Path(rq["response_file"]), "json", link_resps),
            (_REQUEST_NETLISTS_DIR, request_file.with_suffix(".spice"), "spice", link_nets),
        ):
            rel = f"{directory}/{record_id}.{key}.{ext}"
            store.stage_file(rel, src)
            links[key] = store.uri_label(rel)
        rq["request_file"] = link_reqs[key]
        rq["response_file"] = link_resps[key]
    for cid, text in batch_logs.items():
        store.stage_text(f"corners/{record_id}/{cid}.log", text)
    for res in record["corners"]:
        if res["corner_id"] in batch_logs:
            res["log"] = store.uri_label(f"corners/{record_id}/{res['corner_id']}.log")
    # Issue #336: the ramp traces were rebuilt from the returned waveform
    # artifacts, not written by a local deck — stage them beside the logs
    # so the record's per-leg sha256s are verifiable from the store.
    for entries in (execution.get("traces") or {}).values():
        for e in entries:
            store.stage_file(f"corners/{record_id}/{e['file']}", Path(e["path"]))
    record["execution"] = {"requested_backend": "batch", **execution}
    adapter = _batch_adapter_info(exp)
    if adapter is not None:
        record["execution"]["adapter"] = adapter
    record["links"].update(
        {"klt_requests": link_reqs, "klt_responses": link_resps, "request_netlists": link_nets}
    )


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    pin = load_pin()

    if args.check_env:
        return check_env(require_pdk=args.require_pdk)

    pdk = resolve_pdk(pin)

    if args.print_env:
        print_env(pdk)
        return 0

    if not args.experiment:
        raise HarnessError(
            "give an experiment directory, e.g. sim/pdk-smoke "
            "(or --print-env / --check-env)"
        )

    if not pdk.matches_pin and not args.allow_pdk_mismatch:
        raise HarnessError(
            f"installed PDK {pdk.variant} is open_pdks {pdk.installed_commit}, "
            f"but sim/pdk.json pins {pin['open_pdks_commit']}\n"
            f"  install the pin: {pin['install_command']}\n"
            f"  or re-run with --allow-pdk-mismatch (the record will say so)"
        )

    exp = load_experiment(Path(args.experiment))
    if args.leg_order:
        declared = [leg["id"] for leg in window_legs(exp.raw)]
        if sorted(args.leg_order) != sorted(declared):
            raise HarnessError(
                f"--leg-order must be a permutation of the declared window_grid legs: {declared}"
            )
        exp.leg_order = list(args.leg_order)
    batch = args.backend == "batch"
    if batch:
        # Refuse before netlisting, submission or any local ngspice.
        check_batch_supported(exp)
        if args.leg_order:
            raise HarnessError(
                "--leg-order is local-only: under --backend batch every window-grid leg is "
                "its own klt sim request (its own ngspice process), so there is no in-deck "
                "leg order to permute"
            )
        if not args.dry_run:
            klt_binary()  # fail fast if klt is missing
    resume_dir = Path(args.resume_from) if args.resume_from else None
    if resume_dir is not None:
        if not batch:
            raise HarnessError("--resume-from needs --backend batch")
        if not (resume_dir / "klt-requests").is_dir():
            raise HarnessError(f"--resume-from {resume_dir}: no klt-requests/ directory there")
    matrix, is_subset = build_matrix(exp, args, pin)
    if not matrix:
        raise HarnessError("empty corner matrix")
    if is_subset and not args.subset_reason:
        raise HarnessError(
            "this run is a subset of the full PVT matrix; pass --subset-reason "
            '"..." so the record states why (CLAUDE.md: PVT corners on every '
            "recorded result)"
        )

    git_info = git_state()
    now = datetime.now(timezone.utc)
    record_id = f"{now:%Y%m%d}-{now:%H%M%S}-{git_info['sha']}"

    records_dir = exp.dir / "records"
    snapshots_dir = exp.dir / "netlist-snapshots"
    corners_dir = exp.dir / "corners" / record_id
    record_md = records_dir / f"{record_id}.md"
    record_json = records_dir / f"{record_id}.json"
    snapshot = snapshots_dir / f"{record_id}.spice"

    if not args.dry_run and not args.no_write:
        # Atomic claim BEFORE any scratch dir/evidence is written (issue #310).
        reserve_record_id(BUILD_DIR, exp.dir.name, record_id, HarnessError)

    if not args.dry_run and not args.no_write:
        extra = []
        if batch:
            extra = [
                p
                for directory in (_REQUESTS_DIR, _RESPONSES_DIR, _REQUEST_NETLISTS_DIR)
                for p in (exp.dir / directory).glob(f"{record_id}.*")
            ]
        for path in (record_md, record_json, snapshot, corners_dir, *extra):
            if path.exists():
                raise HarnessError(
                    f"{path} already exists — sim/ is append-only, refusing to overwrite"
                )

    store = None
    if not args.dry_run and not args.no_write:
        # Fail closed BEFORE simulating: new evidence bytes go to the artifact
        # store, never into git (issue #436).
        try:
            store = _evidence_store.EvidenceRun(
                REPO_ROOT, exp.dir.name, record_id, _evidence_store.preflight()
            )
        except _evidence_store.EvidenceStoreError as err:
            raise HarnessError(str(err)) from err

    run_dir = BUILD_DIR / exp.slug / record_id
    if args.dry_run or args.no_write:
        # no evidence => no reservation, so keep scratch off any real run's dir
        run_dir = BUILD_DIR / exp.slug / f"{record_id}.ephemeral-{os.getpid()}"
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SPICEINIT_FILE, run_dir / ".spiceinit")

    netlist = netlist_with_xschem(exp.schematic, run_dir, pdk)
    body = netlist_body(netlist)

    print(f"experiment      : {exp.slug}")
    print(f"record id       : {record_id}" + (" (not written: --no-write)" if args.no_write else ""))
    print(f"PDK             : {pdk.dir} (open_pdks {pdk.installed_commit})")
    print(f"testbench       : {exp.schematic.relative_to(REPO_ROOT)}")
    print(f"corner points   : {len(matrix)}" + (" (SUBSET)" if is_subset else " (full matrix)"))
    print(f"scratch run dir : {run_dir}")

    if batch:
        prepared = prepare_batch_requests(
            exp, pdk, matrix, args.quick, body, run_dir, args.timeout
        )
        print(f"backend         : batch ({len(prepared)} klt sim request(s))")
        if args.dry_run:
            _print_batch_dry_run(exp, matrix, prepared)
            return 0

    if args.dry_run:
        print("\n-- corner list --")
        for corner in matrix:
            print(f"  {corner.id}")
        print(f"\n-- deck for {matrix[0].id} --")
        print(build_deck(exp, pdk, matrix[0], body))
        print("\n(dry run: ngspice not invoked, nothing written under sim/<experiment>/)")
        return 0

    if batch:
        results, batch_logs, execution = run_batch(
            exp, pdk, pin, prepared, matrix, run_dir, args.timeout, args.allow_pdk_mismatch,
            concurrency=args.batch_concurrency, launch_attaches=args.batch_launch_attaches,
            resume_dir=resume_dir,
        )
        for i, (corner, res) in enumerate(zip(matrix, results), start=1):
            print(_format_corner_line(i, len(matrix), corner, res))
            for why in res["batch_reasons"]:
                print(f"      {why}", file=sys.stderr)
    else:
        results = []
        for i, corner in enumerate(matrix, start=1):
            log_path = None if args.no_write else store.stage / "corners" / record_id / f"{corner.id}.log"
            res = run_corner(exp, pdk, corner, body, run_dir, log_path, args.timeout)
            results.append(res)
            print(_format_corner_line(i, len(matrix), corner, res))

    spreads = spread_checks(exp, results)
    grid = grid_coverage(exp, results, matrix)
    overall = (
        all(r["pass"] for r in results)
        and all(s["pass"] for s in spreads)
        and (grid is None or grid["pass"])
    )
    if grid is not None:
        print(
            f"window grid     : {grid['conditions_passing']}/{grid['conditions_expected']} "
            f"conditions passing ({'complete' if grid['complete'] else 'INCOMPLETE'}) -> "
            f"{'PASS' if grid['pass'] else 'FAIL'}"
        )

    if args.no_write:
        print()
        print("evidence : not recorded (--no-write)")
        print(f"overall  : {'PASS' if overall else 'FAIL'}")
        return 0 if overall else 2

    snapshot_rel = f"netlist-snapshots/{record_id}.spice"
    store.stage_text(snapshot_rel, "\n".join(body) + "\n.end\n")
    if not batch:
        for res in results:
            res["log"] = store.uri_label(f"corners/{record_id}/{res['corner_id']}.log")

    record = {
        "record_id": record_id,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": args.author or default_author(),
        "supersedes": args.supersedes,
        "experiment": {
            "slug": exp.slug,
            "title": exp.raw.get("title", exp.slug),
            "claim": exp.raw["claim"],
            "provenance": exp.raw.get("provenance", "schematic"),
            "provenance_source": exp.raw.get(
                "provenance_source", str(exp.schematic.relative_to(REPO_ROOT))
            ),
            "statistical_convention": exp.raw.get("statistical_convention", "N/A"),
        },
        "pdk": {
            "root": str(pdk.root),
            "variant": pdk.variant,
            "installed_commit": pdk.installed_commit,
            "pinned_commit": pin["open_pdks_commit"],
            "matches_pin": pdk.matches_pin,
            "lib_file": str(pdk.lib_file),
        },
        # The ngspice init settings are part of the input, not just the
        # toolchain — record their hash so the record says which solver
        # configuration produced it (issue #190).
        "tools": {**tool_versions(), **spiceinit_provenance()},
        # Versioned fingerprint of the effective experiment + solver inputs
        # (issue #237): the report's headless freshness check compares it.
        "input_fingerprint": build_input_fingerprint(
            "pvt", pvt_input_sections(exp.raw, SPICEINIT_FILE.read_text())
        ),
        "git": git_info,
        "matrix": {
            "process": unique_in_order(c.process for c in matrix),
            "temperature_c": sorted({c.temp_c for c in matrix}),
            "supply_v": sorted({c.supply_v for c in matrix}),
            "n_points": len(matrix),
            "is_subset": is_subset,
            "subset_reason": args.subset_reason,
            "points": [[c.process, c.temp_c, c.supply_v] for c in matrix],
            "point_ids": [c.id for c in matrix],
        },
        "corners": results,
        **(
            {"ramp_monotonicity_settings": exp.raw["ramp_monotonicity"]}
            if exp.raw.get("ramp_monotonicity")
            else {}
        ),
        "spread_checks": spreads,
        **({"window_grid": grid} if grid is not None else {}),
        "overall_pass": overall,
        "links": {
            "testbench": str(exp.schematic.relative_to(REPO_ROOT)),
            "manifest": str((exp.dir / "experiment.json").relative_to(REPO_ROOT)),
            "netlist_snapshot": store.uri_label(snapshot_rel),
            "corners_dir": store.uri_label(f"corners/{record_id}") + "/",
            "json": store.uri_label(f"records/{record_id}.json"),
            "artifact_manifest": store.manifest_rel(),
            "record": str(record_md.relative_to(REPO_ROOT)),
        },
    }

    if batch:
        _stage_batch_artifacts(exp, record, store, execution, batch_logs)

    store.stage_text(f"records/{record_id}.json", json.dumps(record, indent=2, sort_keys=True) + "\n")
    store.publish_record(record_md, record, render_record)

    print()
    print(f"record  : {record_md.relative_to(REPO_ROOT)}")
    print(f"manifest: {store.manifest_rel()}")
    print(f"overall : {'PASS' if overall else 'FAIL'}")
    return 0 if overall else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except HarnessError as err:
        print(f"corner-run: error: {err}", file=sys.stderr)
        sys.exit(1)

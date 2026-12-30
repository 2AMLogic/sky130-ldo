"""The opt-in `klt sim` batch backend for `sim/bin/corner-run.py` (issue #298).

Extracted verbatim from `corner-run.py` (issue #580): it was already one
banner-delimited section there, and four non-test modules
(`sim/bin/batch-preflight.py`, `sim/bin/psrr-cap-sweep-run.py`,
`sim/thermal/run_hysteresis.py`, `layout/cap-study/run-cap-study.py`) plus the
`sim/tests/test_batch_*.py` suites already consumed it as a library through
`_record_common.load_corner_run_module()`'s importlib-by-path shim. This module
has an importable filename, so they can reach it with a plain `import`.

This module prepares requests and runs them remotely. Its three siblings
hold the manifest pins (`_batch_allowlist`), translate and validate decks
(`_batch_adapters`), and grade responses and combine results across requests
(`_batch_normalize`). This module re-exports their public names for existing
callers, including `corner-run.py`. Shared types and graders live in
`_corner_model.py`.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import json
import shlex
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
from pathlib import Path

import batch_loop_gain as blg
import batch_startup_ramp as bsr
from _batch_allowlist import (  # noqa: F401  (re-exported: _batch_backend.<name> is a public surface)
    BATCH_ALLOWLIST,
    BATCH_REFUSAL_HINT,
    BatchGroup,
)
from _batch_adapters import (  # noqa: F401  (re-exported: _batch_backend.<name> is a public surface)
    _check_pinned_netlist,
    ac_grid_deck,
    batch_legs,
    chained_deck,
    chained_module,
    chained_request_shape,
    check_ac_leg_grid_batch_shape,
    check_batch_supported,
    check_chained_batch_shape,
    check_cold_start_batch_shape,
    check_endpoint_batch_shape,
    check_window_grid_batch_shape,
    cold_start_step,
    endpoint_deck,
    endpoint_module,
    endpoint_step,
    is_ac_leg_grid,
    is_chained_steps,
    is_cold_start_crossing,
    is_enable_shutdown,
    is_endpoint_adapter,
    is_psrr_dc,
    is_ramp_trace_grid,
    leg_template_name,
    loop_gain_adapter_info,
    startup_ramp_adapter_info,
    window_grid_step,
)
from _batch_normalize import (  # noqa: F401  (re-exported for existing callers)
    _corner_part,
    _finalize_corner_parts,
    _grade_indexed_corners,
    finalize_ac_grid_results,
    finalize_endpoint_results,
    merge_leg_parts,
    normalize_ac_grid_response,
    normalize_batch_response,
    normalize_chained_response,
    normalize_endpoint_response,
    normalize_startup_response,
)
from _corner_model import (
    Corner,
    Experiment,
    HarnessError,
    Pdk,
    SPICEINIT_FILE,
    compare_tool_versions,
    unique_in_order,
)
from _klt_sim import (
    attach_argv,
    assert_klt_read_the_pinned_pdk as _shared_assert_pdk,
    CAPACITY_RETRY_BUDGET_S,
    klt_binary as _shared_klt_binary,
    nonterminal_job,
    run_klt_sim,
)


# How long klt lets ONE paid launch command run (`batch.launch_timeout_s`,
# klayout-tools#11162; klt's own default is 900 s, which a busy fleet exceeds).
# A submission knob: not part of klt's request identity, nor of ours below.
LAUNCH_TIMEOUT_S = 3600


def spiceinit_lines() -> list[str]:
    """`sim/spiceinit` as request `ngspice_init` lines: empty lines dropped,
    comments, order and command text retained."""
    return [ln for ln in SPICEINIT_FILE.read_text().splitlines() if ln.strip()]


def group_batch_requests(
    matrix: list[Corner], quick: bool, legs: list[str] | None = None
) -> list[BatchGroup]:
    """Partition the selected points into `klt sim` requests.

    A supply is a netlist `.param`, not a klt corner axis, so each request has
    ONE fixed supply. The full/overridden Cartesian matrix becomes one request
    per supply (process x temperature grid); `--quick` tuples are explicit
    points and each is its own singleton request, never a Cartesian expansion.
    With window-grid `legs`, every such request is further split into one
    request per leg (supply-major, then declared leg order).
    """
    base = _group_by_supply(matrix, quick)
    if legs is None:
        return base
    return [
        BatchGroup(f"{g.key}-{leg}", g.supply_v, g.corners, g.process, g.temperature_c, leg)
        for g in base
        for leg in legs
    ]


def _group_by_supply(matrix: list[Corner], quick: bool) -> list[BatchGroup]:
    groups: list[BatchGroup] = []
    if quick:
        for i, c in enumerate(matrix, start=1):
            groups.append(BatchGroup(f"q{i}-{c.id}", c.supply_v, [c], [c.process], [c.temp_c]))
        return groups
    for supply in unique_in_order(c.supply_v for c in matrix):
        pts = [c for c in matrix if c.supply_v == supply]
        procs = unique_in_order(c.process for c in pts)
        temps = unique_in_order(c.temp_c for c in pts)
        if len(pts) != len(procs) * len(temps) or len({(c.process, c.temp_c) for c in pts}) != len(pts):
            raise HarnessError(
                f"batch grouping: points at {supply:g} V are not a process x temperature "
                "grid; refusing to widen the request"
            )
        groups.append(BatchGroup(f"v{supply:.2f}", supply, pts, procs, temps))
    return groups


def build_batch_netlist(exp: Experiment, group: BatchGroup, body: list[str]) -> list[str]:
    """Request netlist body: fixed `.param vsup`, deck params/options, saved
    vectors, then the circuit body (the same pieces `build_deck` emits)."""
    deck = exp.raw.get("deck", {})
    head = [f".param vsup={group.supply_v}"]
    for name, value in (deck.get("params") or {}).items():
        head.append(f".param {name}={value}")
    for opt in deck.get("options") or []:
        head.append(f".option {opt}")
    head.append(".save all")
    if is_ramp_trace_grid(exp):
        # Each leg request carries its element values in the netlist: an
        # `analysis_steps` request cannot return waveforms, so the leg runs
        # as a scalar tran with the alters baked in (issue #336).
        body = bsr.leg_netlist_body(exp, group.leg, body)
    elif is_endpoint_adapter(exp):
        # Each endpoint request carries that point's complete source state
        # (VIN, EN's PWL high level, load) in the netlist (issue #379).
        ep = next(e for e in endpoint_deck(exp) if e.step_name == group.leg)
        body = endpoint_module(exp).endpoint_body(body, ep)
    elif is_ac_leg_grid(exp):
        # Each ESR-group request carries that group's HESR gain (issue #754).
        body = blg.hesr_body(body, group.leg)
    return head + body


def build_batch_request(
    exp: Experiment, pdk: Pdk, group: BatchGroup, netlist_path: Path, timeout: int
) -> dict:
    if is_ramp_trace_grid(exp):
        # One scalar-tran request per leg (issue #336): the leg's values live
        # in the request netlist, and the ramp trace comes back as the
        # corner's waveform artifact (`options.waveforms`).
        shape = bsr.scalar_leg_request(exp, group.leg)
    elif is_endpoint_adapter(exp):
        # One single-step request per supply group x endpoint (issue #379).
        shape = {"analysis_steps": [endpoint_step(exp, group.leg)]}
    elif is_ac_leg_grid(exp):
        # One 12-step request per supply group x ESR group (issue #754). No
        # top-level `measurements[]`: all 56 are graded locally from the step
        # cards so an unreached -180 deg crossing is a FAIL, not a klt error.
        shape = {"analysis_steps": blg.group_steps(ac_grid_deck(exp), group.leg)}
    elif group.leg is not None:
        # One single-step request per window-grid leg (issue #326).
        shape = {"analysis_steps": [window_grid_step(exp, group.leg)]}
    elif is_chained_steps(exp):
        # One three-step chained request per supply group (issue #177): the
        # manifest's graded rows travel as klt derived measurements, named
        # `meas_<name>` so the response lookup and local grading match the
        # other backends' contract.
        shape = chained_request_shape(exp)
    elif is_cold_start_crossing(exp):
        # One single-step cold-start request per supply group (issue #374).
        shape = {"analysis_steps": [cold_start_step(exp)]}
    else:
        shape = {
            "analysis": {"kind": "op", "args": ""},
            "measurements": [
                {"name": f"meas_{m.name}", "expr": m.expr, "unit": m.unit} for m in exp.measurements
            ],
        }
    options = {
        "timeout_s": timeout,
        "keep_artifacts": True,
        "ngspice_init": spiceinit_lines(),
    }
    if is_ramp_trace_grid(exp):
        options["waveforms"] = True
    if is_ac_leg_grid(exp):
        options["ngspice_init"] = spiceinit_lines() + list(blg.NGSPICE_INIT_EXTRA)
    return {
        "netlist": str(netlist_path),
        "engine": "ngspice",
        "models": {"pdk": pdk.variant, "lib": str(pdk.lib_file.relative_to(pdk.dir))},
        "corners": {"process": list(group.process), "temperature_c": list(group.temperature_c)},
        **shape,
        "options": options,
        # A klt that classifies the fleet-cap refusal waits on its own (issue #345);
        # run_klt_batch's caller-side retry covers a klt that does not.
        "batch": {
            "capacity_wait_s": CAPACITY_RETRY_BUDGET_S,
            "launch_timeout_s": LAUNCH_TIMEOUT_S,
        },
    }


def prepare_batch_requests(
    exp: Experiment, pdk: Pdk, matrix: list[Corner], is_quick: bool, body: list[str],
    run_dir: Path, timeout: int,
) -> list[tuple[BatchGroup, Path, dict]]:
    """Write each request's netlist + request JSON under the scratch run dir."""
    # The stimulus travels in the netlist: refuse before any request is
    # written (and so before any submission) if it is not the validated one.
    _check_pinned_netlist(exp, body)
    req_dir = run_dir / "klt-requests"
    req_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for group in group_batch_requests(matrix, is_quick, batch_legs(exp)):
        netlist_path = (req_dir / f"{group.key}.spice").resolve()
        netlist_path.write_text("\n".join(build_batch_netlist(exp, group, body)) + "\n")
        request = build_batch_request(exp, pdk, group, netlist_path, timeout)
        request_path = req_dir / f"{group.key}.json"
        request_path.write_text(json.dumps(request, indent=2, sort_keys=True) + "\n")
        out.append((group, request_path, request))
    return out


def klt_binary() -> str:
    return _shared_klt_binary("run batch PVT grids", error_cls=HarnessError)


def run_klt_batch(
    request_path: Path, outdir: Path, pdk_root: Path, launch_attaches: int = 0,
    stop: threading.Event | None = None, caller_owns_capacity_wait: bool = False,
    resume: bool = False,
) -> tuple[dict, dict]:
    """`klt sim --backend batch` via the shared helper, with fleet-cap retry
    (see `_klt_sim.run_klt_sim`); never replaced by a local run."""
    return run_klt_sim(
        request_path, outdir, "batch", pdk_root,
        klt_exe=klt_binary(), error_cls=HarnessError, retry_capacity=True,
        launch_attaches=launch_attaches, stop=stop,
        caller_owns_capacity_wait=caller_owns_capacity_wait,
        extra_args=("--resume",) if resume else (),
    )


# --------------------------------------------------------------------------
# Resume (issue #1067): finish an earlier run's requests
# --------------------------------------------------------------------------


def _simulation_identity(request: dict) -> dict:
    """What a request computes: all of it but the netlist's location (the
    netlist bytes are compared separately) and the `batch` submission knobs."""
    return {k: v for k, v in request.items() if k not in ("netlist", "batch")}


def resume_requests(
    prepared: list[tuple[BatchGroup, Path, dict]], resume_dir: Path
) -> list[tuple[BatchGroup, Path, dict]]:
    """Point the freshly prepared requests at an earlier run's scratch dir.

    Every request is compared with what that run wrote BEFORE anything is
    reused or submitted: a differing netlist or request (schematic, manifest,
    grid, spiceinit or PDK changed) refuses the whole resume. On a match the
    earlier netlist path is kept, so klt's own `--resume` recognises the job.
    """
    req_dir = resume_dir.resolve() / "klt-requests"
    out = []
    for group, request_path, request in prepared:
        old_path = req_dir / f"{group.key}.json"
        old_netlist = old_path.with_suffix(".spice")
        try:
            old = json.loads(old_path.read_text())
            same = (
                _simulation_identity(old) == _simulation_identity(request)
                and old_netlist.read_bytes() == Path(request["netlist"]).read_bytes()
            )
        except (OSError, ValueError, AttributeError) as exc:
            raise HarnessError(
                f"--resume-from {resume_dir}: cannot read request {group.key}: {exc}"
            ) from exc
        if not same:
            raise HarnessError(
                f"--resume-from {resume_dir}: request {group.key} no longer matches the "
                "current request (netlist, manifest, grid or solver inputs changed); "
                "nothing reused or submitted -- start a fresh run"
            )
        out.append((group, old_path, {**request, "netlist": str(old_netlist)}))
    # Only after all of them matched: refresh the submission knobs on disk.
    for _, old_path, request in out:
        old_path.write_text(json.dumps(request, indent=2, sort_keys=True) + "\n")
    return out


def unfinished_units(response: dict) -> list[str]:
    """Corners the fleet never delivered (lost shard, poll timeout, interrupted
    job, unconfirmed launch): `<corner>: <code>`. A simulation error is a
    result and is not listed."""
    out = []
    for rc in response.get("corners") or []:
        if not isinstance(rc, dict):
            continue
        for d in rc.get("diagnostics") or []:
            code = str(d.get("code", "")) if isinstance(d, dict) else ""
            if code == "lost_shard" or code.startswith("batch_"):
                out.append(f"{rc.get('corner_id')}: {code}")
                break
    return out


def interrupted_launch(outdir: Path) -> str | None:
    """klt's message when it was stopped mid-launch and left no receipt. The
    job may exist, and `klt sim --resume` would submit a second one."""
    if (outdir / "batch-receipt.json").exists():
        return None
    try:
        error = json.loads((outdir / "report.json").read_text())["error"]
        if error["code"] == "batch_client_interrupted":
            return str(error.get("message"))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def saved_response(outdir: Path) -> tuple[dict, dict] | None:
    """The usable (response, meta) an earlier run left in `outdir`, else None."""
    try:
        response = json.loads((outdir / "response.json").read_text())
        meta = json.loads((outdir / "meta.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(response, dict) or not isinstance(response.get("corners"), list):
        return None
    if not isinstance(meta, dict) or "returncode" not in meta or unfinished_units(response):
        return None
    return response, meta


def batch_remote_info(response: dict) -> dict:
    env = response.get("environment") if isinstance(response.get("environment"), dict) else {}
    remote = env.get("remote") if isinstance(env.get("remote"), dict) else {}
    return {
        "reported_backend": remote.get("provider"),
        "job_id": remote.get("job_id"),
        "remote": remote,
        "engine": env.get("engine"),
        "engine_version": env.get("engine_version"),
        "klt_version": (response.get("provenance") or {}).get("klt_version"),
        "pdk_version": ((response.get("provenance") or {}).get("pdk") or {}).get("version"),
        "klt_status": response.get("status"),
    }


def run_batch(
    exp: Experiment, pdk: Pdk, pin: dict, prepared: list[tuple[BatchGroup, Path, dict]],
    matrix: list[Corner], run_dir: Path, timeout: int, allow_mismatch: bool,
    resume_dir: Path | None = None, *, concurrency: int = 1, launch_attaches: int = 0,
) -> tuple[list[dict], dict[str, str], dict]:
    """Submit the requests and reassemble results in matrix order.

    With `concurrency` 1 (default) each request is submitted only after the
    previous one was accepted. Above 1, at most that many are in flight, each
    validated by its own worker, and capacity waiting moves from klt
    (`capacity_wait_s` 0 in the request) to the caller so it can be stopped.
    The first failure stops any further launch; requests already in flight are
    waited for, and every failure and outstanding job is reported.

    With `resume_dir` (an earlier run's scratch dir), requests with a usable
    saved response are not resubmitted and the rest run under `klt sim
    --resume` in their earlier outdir, which collects an already launched job
    instead of launching a second one.
    """
    if resume_dir is not None:
        prepared = resume_requests(prepared, resume_dir)
        run_dir = resume_dir.resolve()
    by_id: dict[str, dict] = {}
    endpoint_parts: dict[str, list[dict]] = {}
    endpoint_mode = is_endpoint_adapter(exp)
    ac_mode = is_ac_leg_grid(exp)
    startup_mode = is_ramp_trace_grid(exp)
    logs: dict[str, str] = {}
    traces: dict[str, list[tuple[str, Path]]] = {}
    requests_meta = []
    jobs: list[str] = []
    stop = threading.Event()

    def submit(item) -> tuple[dict, dict, bool]:
        """`(response, meta, reused)` for one request."""
        group, request_path, _ = item
        outdir = run_dir / "klt-out" / group.key
        if resume_dir is not None:
            saved = saved_response(outdir)
            if saved is not None:
                return (*saved, True)
            stopped = interrupted_launch(outdir)
            if stopped:
                raise HarnessError(
                    f"request {group.key}: not resubmitting after an interrupted launch: "
                    f"{stopped}\n  once that job is cancelled or known not to run, delete "
                    f"{outdir / 'report.json'} and resume again"
                )
        response, meta = run_klt_batch(
            request_path, outdir, pdk.root, launch_attaches, stop,
            caller_owns_capacity_wait=concurrency > 1, resume=resume_dir is not None,
        )
        (outdir / "response.json").write_text(json.dumps(response, indent=2, sort_keys=True) + "\n")
        (outdir / "meta.json").write_text(json.dumps({"returncode": meta["returncode"]}) + "\n")
        return response, meta, False

    accepted: dict[int, tuple] = {}

    def accept(index: int, response: dict, meta: dict, reused: bool) -> None:
        group = prepared[index][0]
        outdir = run_dir / "klt-out" / group.key
        info = batch_remote_info(response)
        if info["job_id"]:
            jobs.append(str(info["job_id"]))
        _shared_assert_pdk(response, pdk, pin, allow_mismatch, error_cls=HarnessError, backend="batch")
        missing = unfinished_units(response)
        if missing:
            raise HarnessError(
                f"request {group.key}: the fleet did not deliver {len(missing)} corner(s): "
                + "; ".join(missing[:5])
            )
        if is_chained_steps(exp):
            # The chained legs are ONE klt request, so one response
            # covers all three steps of a corner and
            # normalize_chained_response -- completion gate at entry like
            # the other batch normalizers, then the shared per-corner
            # grading over that gate's corner index -- is the right
            # reader for it.
            res, lg = normalize_chained_response(exp, group, response, outdir, timeout)
        elif endpoint_mode:
            res, lg = normalize_endpoint_response(exp, group, response, outdir)
        elif ac_mode:
            res, lg = normalize_ac_grid_response(exp, group, response, outdir)
        elif startup_mode:
            res, lg = normalize_startup_response(exp, group, response, outdir, timeout)
        else:
            res, lg = normalize_batch_response(exp, group, response, outdir, timeout)
        accepted[index] = (meta, info, res, lg, reused)

    # (request index, error, job ids of its response), in the order they happened.
    failures: list[tuple[int, Exception, list[str]]] = []
    record_lock = threading.Lock()

    def run_one(index: int, item) -> None:
        """Submit and validate one request. A failure sets `stop` here, in the
        worker, so it is visible before anything else can be launched."""
        meta: dict = {}
        response: dict = {}
        try:
            response, meta, reused = submit(item)
            accept(index, response, meta, reused)
        except Exception as exc:
            if getattr(exc, "not_submitted", False) and stop.is_set():
                return
            still_running = nonterminal_job(response)
            if still_running:
                exc.outstanding_jobs = [still_running]
                exc.cmd = meta.get("cmd")
            with record_lock:
                failures.append((index, exc, list(meta.get("job_ids_seen") or [])))
                stop.set()

    def failure_report() -> HarnessError:
        index, exc, _ = failures[0]
        lines = [f"{exc}\n  request {prepared[index][0].key} failed; no evidence record written, "
                 "no local fallback, no resubmission"]
        lines += [f"  request {prepared[i][0].key} also failed: {e}" for i, e, _ in failures[1:]]
        for i, e, _ in failures:
            group, request_path, _ = prepared[i]
            # The command that launched it, when the failure carries one.
            cmd = getattr(e, "cmd", None) or [
                "klt", "sim", str(request_path), "-o", str(run_dir / "klt-out" / group.key),
                "--backend", "batch", "--format", "json",
            ]
            lines += [
                f"  MAY STILL BE RUNNING: request {group.key}, job {job} "
                f"(collect with: {shlex.join(attach_argv(cmd, job))})"
                for job in getattr(e, "outstanding_jobs", [])
            ]
        others = list(dict.fromkeys(jobs + [j for _, _, ids in failures for j in ids]))
        lines.append(
            f"  remote job id(s) from other requests: {', '.join(others) if others else 'none'}"
        )
        lines.append(f"  to finish this run, repeat the command with --resume-from {run_dir}")
        return HarnessError("\n".join(lines))

    if concurrency <= 1:
        for index, item in enumerate(prepared):
            run_one(index, item)
            if failures:
                break
    else:
        for _, request_path, request in prepared:
            request["batch"] = {**request.get("batch", {}), "capacity_wait_s": 0}
            request_path.write_text(json.dumps(request, indent=2, sort_keys=True) + "\n")
        waiting = iter(enumerate(prepared))
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            in_flight = {pool.submit(run_one, i, item) for i, item in islice(waiting, concurrency)}
            try:
                while in_flight:
                    finished, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
                    for future in finished:
                        future.result()
                    if not stop.is_set():
                        in_flight |= {
                            pool.submit(run_one, i, item)
                            for i, item in islice(waiting, concurrency - len(in_flight))
                        }
            finally:
                stop.set()
    if failures:
        raise failure_report() from failures[0][1]

    for index, (group, request_path, request) in enumerate(prepared):
        outdir = run_dir / "klt-out" / group.key
        meta, info, res, lg, reused = accepted[index]
        for r in res:
            for tr in r.get("ramp_monotonicity") or []:
                p = tr.pop("_trace_path", None)  # harness-internal; never recorded
                if p:
                    traces.setdefault(r["corner_id"], []).append((tr["trace_file"], Path(p)))
            if endpoint_mode or ac_mode:
                endpoint_parts.setdefault(r["corner"].id, []).append(r)
                continue
            cid = r["corner_id"]
            by_id[cid] = r if group.leg is None else merge_leg_parts(exp, by_id.get(cid), r)
        for cid, text in lg.items():
            if endpoint_mode:
                logs[cid] = logs.get(cid, "") + (
                    f"***** {exp.slug} endpoint {group.leg} (klt sim request {group.key}) *****\n{text}\n"
                )
            elif ac_mode:
                logs[cid] = logs.get(cid, "") + (
                    f"***** {exp.slug} ESR group {group.leg} (klt sim request {group.key}) *****\n{text}\n"
                )
            elif group.leg is None:
                logs[cid] = text
            else:
                logs[cid] = logs.get(cid, "") + (
                    f"***** window leg {group.leg} (klt sim request {group.key}) *****\n{text}\n"
                )
        requests_meta.append({
            "key": group.key,
            **({"endpoint" if endpoint_mode else "leg": group.leg} if group.leg is not None else {}),
            "supply_v": group.supply_v,
            "n_points": len(group.corners),
            "returncode": meta["returncode"],
            **({"launch_attaches": meta["launch_attaches"]} if meta.get("launch_attaches") else {}),
            **({"reused_response": True} if reused else {}),
            "response_file": str((outdir / "response.json")),
            "request_file": str(request_path),
            **info,
            "klt_pdk_names_pin": pin["open_pdks_commit"] in (info["pdk_version"] or ""),
        })
    if endpoint_mode:
        results = finalize_endpoint_results(exp, matrix, endpoint_parts, timeout)
    elif ac_mode:
        results = finalize_ac_grid_results(exp, matrix, endpoint_parts, timeout)
    else:
        results = [by_id[c.id] for c in matrix]
    traces_meta = {
        cid: [{"file": name, "path": str(path)} for name, path in entries]
        for cid, entries in traces.items()
    }
    return results, logs, {"requests": requests_meta, **({"traces": traces_meta} if traces_meta else {})}


def batch_tools(base: dict, execution: dict) -> dict:
    """The record's `tools` block for a batch run: ngspice is the executor's,
    as klt reported it, not this machine's."""
    tools = dict(base)
    engines = unique_in_order(
        f"{r['engine'] or 'ngspice'}-{r['engine_version']}" if r["engine_version"] else "unreported"
        for r in execution["requests"]
    )
    tools["ngspice"] = (
        f"{engines[0]} (remote executor, reported by klt sim)"
        if len(engines) == 1 else f"mixed: {', '.join(engines)} (remote executor, reported by klt sim)"
    )
    if tools.get("declared"):
        versions = {"ngspice": engines[0] if len(engines) == 1 else "mixed", "xschem": tools["xschem"]}
        tools["on_baseline"] = not compare_tool_versions(tools["declared"], versions)
    return tools

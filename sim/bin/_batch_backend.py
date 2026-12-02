"""The opt-in `klt sim` batch backend for `sim/bin/corner-run.py` (issue #298).

Extracted verbatim from `corner-run.py` (issue #580): it was already one
banner-delimited section there, and four non-test modules
(`sim/bin/batch-preflight.py`, `sim/bin/psrr-cap-sweep-run.py`,
`sim/thermal/run_hysteresis.py`, `layout/cap-study/run-cap-study.py`) plus the
`sim/tests/test_batch_*.py` suites already consumed it as a library through
`_record_common.load_corner_run_module()`'s importlib-by-path shim. This module
has an importable filename, so they can reach it with a plain `import`.

Since issue #831 the backend is an acyclic chain of three importable siblings:
`_batch_allowlist.py` (the declarative manifest pins and refusal text) ->
`_batch_adapters.py` (the per-adapter predicates, deck translators and shape /
netlist gates) -> this module (request preparation, remote execution, and the
response normalizers / finalizers). This module re-exports every public name
of both, so `corner_run.<name>` and `_batch_backend.<name>` keep resolving for
the `load_corner_run_module()` consumers unchanged. The shared types and
graders all of them need live in `_corner_model.py`; no sibling imports the
runner, and the runner imports only this module's names.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import json
from pathlib import Path

import batch_dropout
import batch_line_regulation as blr
import batch_loop_gain as blg
import batch_startup_ramp as bsr
from ramp_monotonicity import ramp_check
from _batch_allowlist import (  # noqa: F401  (re-exported: _batch_backend.<name> is a public surface)
    BATCH_ALLOWLIST,
    BATCH_REFUSAL_HINT,
    BatchGroup,
)
from _batch_adapters import (  # noqa: F401  (re-exported: _batch_backend.<name> is a public surface)
    _check_pinned_netlist,
    _vector_adapter,
    ac_grid_deck,
    batch_legs,
    chained_deck,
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
from _corner_model import (
    Corner,
    Experiment,
    HarnessError,
    Measurement,
    Pdk,
    SPICEINIT_FILE,
    compare_tool_versions,
    detect_solver_diagnostic,
    grade_check,
    unique_in_order,
)
from _klt_sim import (
    assert_klt_read_the_pinned_pdk as _shared_assert_pdk,
    CAPACITY_RETRY_BUDGET_S,
    klt_binary as _shared_klt_binary,
    run_klt_sim,
)
from _record_common import is_finite_number as _finite_number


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
        "batch": {"capacity_wait_s": CAPACITY_RETRY_BUDGET_S},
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


def run_klt_batch(request_path: Path, outdir: Path, pdk_root: Path) -> tuple[dict, dict]:
    """`klt sim --backend batch` via the shared helper, with fleet-cap retry
    (see `_klt_sim.run_klt_sim`); never replaced by a local run."""
    return run_klt_sim(
        request_path, outdir, "batch", pdk_root,
        klt_exe=klt_binary(), error_cls=HarnessError, retry_capacity=True,
    )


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


def _index_response_corners(
    group: BatchGroup, response: dict
) -> tuple[dict[tuple[str, float], Corner], dict[tuple[str, float], dict]]:
    """Match a response's corners to the request's points: malformed,
    unexpected, duplicate or missing points raise HarnessError."""
    want = {(c.process, c.temp_c): c for c in group.corners}
    seen: dict[tuple[str, float], dict] = {}
    for i, rc in enumerate(response["corners"]):
        if (
            not isinstance(rc, dict)
            or not isinstance(rc.get("process"), str)
            or not _finite_number(rc.get("temperature_c"))
            or not isinstance(rc.get("status"), str)
            or not isinstance(rc.get("measurements"), list)
        ):
            raise HarnessError(f"request {group.key}: malformed corner entry #{i} in response: {rc!r:.300}")
        key = (rc["process"], float(rc["temperature_c"]))
        if key not in want:
            raise HarnessError(f"request {group.key}: unexpected corner {key} in response")
        if key in seen:
            raise HarnessError(f"request {group.key}: duplicate corner {key} in response")
        seen[key] = rc
    missing = [k for k in want if k not in seen]
    if missing:
        raise HarnessError(f"request {group.key}: response is missing corner(s) {missing}")
    return want, seen


def _gate_response(group: BatchGroup, response: dict) -> tuple[dict, dict]:
    """The entry gate every batch normalizer applies to a response (issue
    #831): an unfinished / incompatible / unidentified remote job is never a
    result (issue #374 -- abort, no record, no fallback), then the response's
    corners are matched to the request's points. Returns
    `_index_response_corners`' (want, seen)."""
    problem = batch_dropout.remote_completion_problem(response)
    if problem:
        raise HarnessError(f"request {group.key}: {problem}")
    return _index_response_corners(group, response)


def _engine_log_check(rc: dict, outdir: Path, prefix: str) -> tuple[str | None, str | None, list[str]]:
    """Read one remote corner's engine log artifact and check its text for a
    solver diagnostic (a relative artifact path resolves against `outdir`).
    Returns (log text or None, solver diagnostic or None, failure reasons): a
    log missing from the response or unreadable on disk yields no text and one
    `prefix`-bearing reason, while a readable log — an empty one included —
    yields its text and a diagnostic reason only if a marker matched."""
    reasons: list[str] = []
    log_text: str | None = None
    art = rc.get("artifacts")
    log_ref = art.get("log") if isinstance(art, dict) else None
    if isinstance(log_ref, str) and log_ref:
        lp = Path(log_ref)
        if not lp.is_absolute():
            lp = outdir / lp
        try:
            log_text = lp.read_text(errors="replace")
        except OSError as exc:
            reasons.append(f"{prefix}engine log unreadable ({lp}: {exc})")
    else:
        reasons.append(f"{prefix}engine log not retained in klt sim response (artifacts.log absent)")
    solver_diagnostic = None
    if log_text is not None:
        solver_diagnostic = detect_solver_diagnostic(log_text)
        if solver_diagnostic is not None:
            reasons.append(f"{prefix}solver diagnostic: {solver_diagnostic}")
    return log_text, solver_diagnostic, reasons


def _corner_part(
    corner: Corner, rc: dict, outdir: Path, tag: str, logs: dict[str, str], request: str,
    extract=None, *, diagnostics: bool = True,
) -> dict:
    """One corner's gated entry: the per-corner bookkeeping every batch
    normalizer shares (issue #831), so the status, diagnostic, log and runtime
    gates have one source of truth. A klt status other than pass/fail is not a
    completed result; the klt error diagnostics are reasons unless
    `diagnostics` is off; `extract(raw corner response) -> (values, reasons)`
    contributes the adapter's own raw values and already-prefixed reasons (or
    None); the retained engine log goes into `logs` with its solver-diagnostic
    reasons; the runtime is normalized. The reasons keep that order, so the
    result's `batch_reasons` read: status, diagnostics, the adapter's, the
    log's. `normalize_batch_response` / `normalize_startup_response` grade
    from the part directly; `_collect_corner_parts` also keeps it as the
    finalizers' input."""
    reasons: list[str] = []
    status = rc["status"]
    if status not in ("pass", "fail"):
        reasons.append(f"{tag}klt sim corner status {status!r} (not a completed result)")
    if diagnostics:
        reasons.extend(f"{tag}{r}" for r in batch_dropout.corner_diagnostic_problems(rc))
    values = None
    if extract is not None:
        values, vreasons = extract(rc)
        reasons.extend(vreasons)
    log_text, solver_diagnostic, log_reasons = _engine_log_check(rc, outdir, tag)
    if log_text is not None:
        logs[corner.id] = log_text
    reasons.extend(log_reasons)
    runtime = rc.get("runtime_s")
    return {
        "corner": corner, "values": values, "reasons": reasons,
        "solver_diagnostic": solver_diagnostic,
        "elapsed_s": runtime if _finite_number(runtime) else None,
        "klt_request": request, "klt_corner_id": rc.get("corner_id"), "klt_status": status,
    }


def _batch_corner_result(
    corner: Corner,
    *,
    elapsed_s: float | None,
    timeout_s: int,
    measurements: list[dict],
    solver_diagnostic: str | None,
    klt_request,
    klt_corner_id,
    klt_status,
    batch_reasons: list[str],
    ramp_monotonicity: list[dict] | None = None,
) -> dict:
    """The 19-key corner result every batch normalizer emits (issue #736):
    one schema for the standard, startup ramp-trace and endpoint adapters, so
    a new key or adapter cannot drift from the others. `elapsed_s` is the
    already-normalized runtime (None when unobservable); the three `klt_*`
    fields are the per-corner values (or, for the endpoint adapter, the
    per-endpoint lists). `ramp_monotonicity` is included only when non-empty.
    A remote run's ngspice exit is not observable and never fabricated."""
    return {
        "corner_id": corner.id,
        "process": corner.process,
        "temperature_c": corner.temp_c,
        "supply_v": corner.supply_v,
        "execution": "batch",
        "ngspice_exit": None,
        "timed_out": False,
        "killed_by_signal": None,
        "killed_by_signal_name": None,
        "elapsed_s": elapsed_s,
        "timeout_s": timeout_s,
        "measurements": measurements,
        **({"ramp_monotonicity": ramp_monotonicity} if ramp_monotonicity else {}),
        "solver_diagnostic": solver_diagnostic,
        "pass": (not batch_reasons) and all(c["pass"] for c in measurements),
        "log": None,
        "klt_request": klt_request,
        "klt_corner_id": klt_corner_id,
        "klt_status": klt_status,
        "batch_reasons": batch_reasons,
    }


def normalize_batch_response(
    exp: Experiment, group: BatchGroup, response: dict, outdir: Path, timeout: int,
    corner_reasons=None,
) -> tuple[list[dict], dict[str, str]]:
    """Validate one response against its request and grade each point locally.

    Structure problems (missing/duplicate/unexpected/malformed points) raise
    HarnessError -- there is no trustworthy result to record. Per-point
    problems (errored/inconclusive corner, absent or non-finite value, absent
    log) become recorded FAIL results. klt's own verdict is never consulted;
    limits, spread and the solver-diagnostic gate are the harness's own.
    `corner_reasons(corner response) -> list[str]`, when given, appends each
    corner's own extra FAIL reasons read from its raw response entry: the
    chained grader's worker-error and step-result checks ride along here, on
    the corner the validated process/temperature pairing already identified
    (issue #808 -- the worker's `corner_id` stays provenance, never a key).
    Returns (results in request point order, {corner id: engine log text}).
    """
    cold_start = group.leg is None and is_cold_start_crossing(exp)
    if cold_start:
        # An unfinished / incompatible / unidentified remote job is never a
        # result (issue #374): abort, no record, no fallback. Only that
        # adapter also reads the klt error diagnostics per corner.
        want, seen = _gate_response(group, response)
    else:
        want, seen = _index_response_corners(group, response)
    if cold_start:
        wanted = [(m, batch_dropout.klt_result_name(m.name)) for m in exp.measurements]
    elif group.leg is None:
        wanted = [(m, f"meas_{m.name}") for m in exp.measurements]
    else:
        # klt names a step-scoped result `<step>.<name>`; the step is the leg.
        wanted = [(m, f"{group.leg}.{leg_template_name(m)}") for m in exp.measurements
                  if m.leg == group.leg]
    tag = "" if group.leg is None else f"[leg {group.leg}] "
    extra = None if corner_reasons is None else (lambda rc: (None, corner_reasons(rc)))

    results, logs = [], {}
    for key, corner in want.items():
        rc = seen[key]
        part = _corner_part(corner, rc, outdir, tag, logs, group.key, extra, diagnostics=cold_start)
        by_name: dict[str, list] = {}
        for rm in rc["measurements"]:
            if isinstance(rm, dict) and isinstance(rm.get("name"), str):
                by_name.setdefault(rm["name"], []).append(rm)
        checks = []
        for m, klt_name in wanted:
            entries = by_name.get(klt_name, [])
            value, reason = None, ""
            if len(entries) != 1:
                reason = ("measurement not found in klt sim response" if not entries
                          else "measurement reported more than once in klt sim response")
            elif not _finite_number(entries[0].get("value")):
                reason = f"measurement value is missing or non-finite ({entries[0].get('value')!r})"
            else:
                value = float(entries[0]["value"])
            checks.append(grade_check(m, value, missing_reason=reason))

        results.append(_result_from_part(part, checks, timeout))
    return results, logs


def normalize_startup_response(
    exp: Experiment, group: BatchGroup, response: dict, outdir: Path, timeout: int
) -> tuple[list[dict], dict[str, str]]:
    """Validate one startup ramp-trace leg response and grade each point
    locally (issue #336).

    Structure problems raise HarnessError (an unfinished/incompatible remote
    job is never a result; there is no trustworthy record to write). Per-point
    problems (errored corner, absent log, solver diagnostic, or a
    missing/duplicated/errored/non-finite/unexpected `.meas` card, as judged
    by the shared `extract_step_values` validator) become recorded FAIL
    reasons. The manifest's per-leg measurements are evaluated over the leg's
    raw card values with the manifest's own expressions, and the
    ramp-monotonicity condition is graded from the returned waveform artifact
    (a missing/unusable trace is an INVALID condition with its reasons — it
    can only lower the verdict). Returns (results in request point order,
    {corner id: engine log text}).
    """
    want, seen = _gate_response(group, response)
    template_cards = [name for name, _ in bsr._leg_template(exp).meas_cards]
    tag = f"[leg {group.leg}] "
    results, logs = [], {}
    for key, corner in want.items():
        rc = seen[key]
        part = _corner_part(
            corner, rc, outdir, tag, logs, group.key,
            lambda rc: blr.extract_step_values(group.leg, template_cards, rc["measurements"]),
        )
        reasons, card_values = part["reasons"], part["values"]

        checks = []
        for m in exp.measurements:
            if m.leg != group.leg:
                continue
            value = bsr.evaluate_measurement(m.expr, card_values)
            checks.append(grade_check(
                m, value,
                missing_reason=f"measurement not computable: {m.expr} over missing card value(s)",
            ))

        leg_result, trace_path, structural = bsr.leg_ramp_condition(
            exp, group.leg, corner.id, rc.get("artifacts"), outdir
        )
        reasons.extend(structural)
        checks.append(ramp_check(leg_result))
        if trace_path is not None:
            leg_result["_trace_path"] = str(trace_path)

        results.append(_result_from_part(part, checks, timeout, ramp_monotonicity=[leg_result]))
    return results, logs


def _result_from_part(part: dict, checks: list[dict], timeout: int, **extra) -> dict:
    """The corner result of a single-request adapter from its gated part
    (`ramp_monotonicity` rides in `extra`); `_corner_from_parts` is the
    multi-request counterpart."""
    return _batch_corner_result(
        part["corner"],
        elapsed_s=part["elapsed_s"],
        timeout_s=timeout,
        measurements=checks,
        solver_diagnostic=part["solver_diagnostic"],
        klt_request=part["klt_request"],
        klt_corner_id=part["klt_corner_id"],
        klt_status=part["klt_status"],
        batch_reasons=part["reasons"],
        **extra,
    )


def _collect_corner_parts(
    group: BatchGroup, response: dict, outdir: Path, tag: str, extract, label_key: str, label: str,
) -> tuple[list[dict], dict[str, str]]:
    """Per-response bookkeeping the endpoint (issue #379) and loop-gain
    (issue #754) adapters share (issue #770): gate the response on remote
    completion, index its corners and, per corner, collect `_corner_part` with
    that adapter's raw card values -- `extract(corner response)` returns them
    plus their reasons in final, already-prefixed form. `label_key`/`label`
    carry the coverage identity ("endpoint"/step name, "group"/ESR key) that
    adapter's finalizer counts parts by. Returns (parts in request corner
    order, {corner id: engine log text})."""
    want, seen = _gate_response(group, response)
    parts, logs = [], {}
    for key, corner in want.items():
        part = _corner_part(corner, seen[key], outdir, tag, logs, group.key, extract)
        part[label_key] = label
        parts.append(part)
    return parts, logs


def _corner_from_parts(
    corner: Corner, mine: list[dict], checks: list[dict], reasons: list[str], timeout: int
) -> dict:
    """Build one corner's `_batch_corner_result` from the parts its requests
    returned (the assembly tail the two multi-request finalizers share):
    solver diagnostics join with `; `, the runtime sums only when every part
    reported one, and each part's request identifiers become the corner's
    ordered provenance lists."""
    diags = [p["solver_diagnostic"] for p in mine if p["solver_diagnostic"]]
    elapsed = [p["elapsed_s"] for p in mine]
    return _batch_corner_result(
        corner,
        elapsed_s=sum(elapsed) if elapsed and all(_finite_number(e) for e in elapsed) else None,
        timeout_s=timeout,
        measurements=checks,
        solver_diagnostic="; ".join(diags) if diags else None,
        klt_request=[p["klt_request"] for p in mine],
        klt_corner_id=[p["klt_corner_id"] for p in mine],
        klt_status=[p["klt_status"] for p in mine],
        batch_reasons=reasons,
    )


def normalize_endpoint_response(
    exp: Experiment, group: BatchGroup, response: dict, outdir: Path
) -> tuple[list[dict], dict[str, str]]:
    """Validate one line-regulation endpoint response (issue #379) and return,
    per corner, that endpoint's RAW card values plus the reasons it cannot
    PASS. Grading happens in `finalize_endpoint_results` once all four
    endpoints of a corner are in hand (the slopes span two of them).

    Structure problems (and an unfinished/incompatible remote job) raise
    HarnessError; per-corner problems (errored status, klt error diagnostics,
    missing/duplicate/non-finite/unexpected results, absent log, solver
    diagnostic) become reasons.
    """
    ep = next(e for e in endpoint_deck(exp) if e.step_name == group.leg)
    return _collect_corner_parts(
        group, response, outdir, f"[{ep.step_name}] ",
        lambda rc: blr.extract_endpoint_values(ep, rc["measurements"]),
        "endpoint", ep.step_name,
    )


def _finalize_corner_parts(
    matrix: list[Corner], parts: dict[str, list[dict]], timeout: int, measurements: list[Measurement],
    coverage_reason, evaluate, missing_reason: str,
) -> list[dict]:
    """The grading loop the endpoint (issue #379) and loop-gain (issue #754)
    finalizers share (issue #831): per corner, its parts' reasons come first,
    then `coverage_reason(mine)`'s report over the expected labels; the
    parts' raw card values are merged and each measurement is evaluated over
    them with `evaluate(expr, values)` and `grade_check` (`missing_reason`
    names a value the adapter's results did not carry); the result is
    assembled by `_corner_from_parts`. The two callers differ only in their
    coverage rule, evaluator and that noun."""
    results = []
    for corner in matrix:
        mine = parts.get(corner.id, [])
        reasons = [r for p in mine for r in p["reasons"]]
        reasons.extend(coverage_reason(mine))
        values: dict[str, float | None] = {}
        for p in mine:
            values.update(p["values"])
        checks = [
            grade_check(m, evaluate(m.expr, values), missing_reason=missing_reason)
            for m in measurements
        ]
        results.append(_corner_from_parts(corner, mine, checks, reasons, timeout))
    return results


def finalize_endpoint_results(
    exp: Experiment, matrix: list[Corner], parts: dict[str, list[dict]], timeout: int
) -> list[dict]:
    """Grade each corner locally from its four endpoints' raw card values, with
    the manifest's own expressions and `grade_bounds` (identical to the local
    backend's grading). A corner missing an endpoint part cannot PASS."""
    endpoints = endpoint_deck(exp)
    refs = blr.card_refs(endpoints)

    def coverage(mine: list[dict]) -> list[str]:
        return [
            f"[{ep.step_name}] no result for this endpoint"
            for ep in endpoints if not any(p["endpoint"] == ep.step_name for p in mine)
        ]

    return _finalize_corner_parts(
        matrix, parts, timeout, exp.measurements, coverage,
        lambda expr, values: blr.evaluate(expr, values, refs),
        missing_reason="measurement not found in endpoint results",
    )


def normalize_chained_response(
    exp: Experiment, group: BatchGroup, response: dict, outdir: Path, timeout: int
) -> tuple[list[dict], dict[str, str]]:
    """One chained-steps (issue #177) response: `normalize_batch_response`'s
    per-corner grading -- the request's own `meas_<name>` derived results --
    with the endpoint adapters' strictness: an unfinished / incompatible /
    unidentified remote job is never a result (the same completion gate at
    entry the other batch normalizers apply, issue #374), a klt-side error
    diagnostic or a failed step is a reason the corner cannot PASS, and the
    response's result
    set is checked by NAME and COUNT against the request -- every step card
    and every derived row must be present exactly once (the local deck grades
    all twelve cards; a batch response that lost one would otherwise pass
    silently whenever no derived row happened to read it), and a result the
    request never asked for is refused rather than ignored.

    The diagnostic and step-result checks read the raw response entry of the
    corner the validated process/temperature pairing identified, so they
    follow that corner whatever the worker's optional `corner_id` says (issue
    #808: two corners sharing an id, or both omitting it, must not lose a
    corner's diagnostics onto whichever entry came last). The worker id is
    still recorded, as provenance only.
    """
    # The completion gate at entry; normalize_batch_response indexes the
    # corners itself (it gates completion only for the cold-start crossing).
    _gate_response(group, response)
    legs = chained_deck(exp)
    if _vector_adapter(exp) is not None:
        expected = _vector_adapter(exp).step_result_names(legs)
    else:
        expected = [f"{leg.step_name}.{name}" for leg in legs for name, _ in leg.cards]
    expected += [f"meas_{m.name}" for m in exp.measurements]
    expected_lower = {e.lower() for e in expected}

    def chained_corner_reasons(rc: dict) -> list[str]:
        reasons = batch_dropout.corner_diagnostic_problems(rc)
        names: dict[str, int] = {}
        for rm in rc.get("measurements") or []:
            if not isinstance(rm, dict) or not isinstance(rm.get("name"), str):
                continue
            key = rm["name"].lower()
            names[key] = names.get(key, 0) + 1
            if key not in expected_lower:
                reasons.append(f"result {rm['name']!r} is not one the request asked for")
            elif rm.get("status") == "error":
                reasons.append(f"result {rm['name']!r} is errored in klt sim response")
            elif not _finite_number(rm.get("value")):
                reasons.append(f"result {rm['name']!r} value is missing or non-finite ({rm.get('value')!r})")
        for want in expected:
            got = names.get(want.lower(), 0)
            if got != 1:
                reasons.append(
                    f"result {want!r} reported {got} time(s) in klt sim response (expected once)")
        return reasons

    return normalize_batch_response(
        exp, group, response, outdir, timeout, corner_reasons=chained_corner_reasons,
    )


def normalize_ac_grid_response(
    exp: Experiment, group: BatchGroup, response: dict, outdir: Path
) -> tuple[list[dict], dict[str, str]]:
    """Validate one loop-gain ESR-group response (issue #754) and return, per
    corner, that group's RAW step-card values plus the reasons it cannot PASS.
    Grading happens in `finalize_ac_grid_results` once all three ESR groups of
    a corner are in hand.

    Structure problems (and an unfinished/incompatible remote job) raise
    HarnessError; per-corner problems (non-completed status, klt error
    diagnostics, missing/duplicate/unexpected/errored/non-finite results,
    absent log, solver diagnostic) become reasons. A `not_reached` crossing
    card is a missing value, never an error and never a PASS.
    """
    legs = ac_grid_deck(exp)
    tag = f"[{group.leg}] "

    def extract(rc: dict) -> tuple[dict[str, float | None], list[str]]:
        values, vreasons = blg.extract_values(legs, group.leg, rc["measurements"])
        return values, [f"{tag}{r}" for r in vreasons]

    return _collect_corner_parts(group, response, outdir, tag, extract, "group", group.leg)


def finalize_ac_grid_results(
    exp: Experiment, matrix: list[Corner], parts: dict[str, list[dict]], timeout: int
) -> list[dict]:
    """Grade each corner locally from its three ESR groups' raw card values,
    with the manifest's own expressions and `grade_bounds` (identical to the
    local backend's grading). A corner missing a group, or carrying a group
    twice, cannot PASS."""
    legs = ac_grid_deck(exp)
    refs = blg.card_refs(legs)

    def coverage(mine: list[dict]) -> list[str]:
        out = []
        for key in blg.GROUP_KEYS:
            n = sum(1 for p in mine if p["group"] == key)
            if n != 1:
                out.append(f"[{key}] {n} result(s) for this ESR group (expected exactly one)")
        return out

    return _finalize_corner_parts(
        matrix, parts, timeout, exp.measurements, coverage,
        lambda expr, values: blg.evaluate(expr, values, refs),
        missing_reason="measurement not found in AC-grid results",
    )


def merge_leg_parts(exp: Experiment, acc: dict | None, part: dict) -> dict:
    """Fold one window-grid leg's batch result for a corner into that corner's
    single result dict (issue #326). Checks are kept in manifest order; the
    corner passes only if every leg part passed; reasons, requests and klt
    statuses accumulate, and runtime sums only while every part reported one."""
    if acc is None:
        merged = dict(part)
        merged["klt_request"] = [part["klt_request"]]
        merged["klt_corner_id"] = [part["klt_corner_id"]]
        merged["klt_status"] = [part["klt_status"]]
        merged["batch_reasons"] = list(part["batch_reasons"])
        return merged
    order = {m.name: i for i, m in enumerate(exp.measurements)}
    merged = dict(acc)
    merged["measurements"] = sorted(
        acc["measurements"] + part["measurements"], key=lambda c: order.get(c["name"], len(order))
    )
    ramp = acc.get("ramp_monotonicity", []) + part.get("ramp_monotonicity", [])
    if ramp:
        merged["ramp_monotonicity"] = ramp
    merged["pass"] = acc["pass"] and part["pass"]
    merged["batch_reasons"] = acc["batch_reasons"] + part["batch_reasons"]
    merged["klt_request"] = acc["klt_request"] + [part["klt_request"]]
    merged["klt_corner_id"] = acc["klt_corner_id"] + [part["klt_corner_id"]]
    merged["klt_status"] = acc["klt_status"] + [part["klt_status"]]
    diags = [d for d in (acc["solver_diagnostic"], part["solver_diagnostic"]) if d]
    merged["solver_diagnostic"] = "; ".join(diags) if diags else None
    a, b = acc["elapsed_s"], part["elapsed_s"]
    merged["elapsed_s"] = a + b if _finite_number(a) and _finite_number(b) else None
    return merged


def run_batch(
    exp: Experiment, pdk: Pdk, pin: dict, prepared: list[tuple[BatchGroup, Path, dict]],
    matrix: list[Corner], run_dir: Path, timeout: int, allow_mismatch: bool,
) -> tuple[list[dict], dict[str, str], dict]:
    """Submit each request in turn and reassemble results in matrix order."""
    by_id: dict[str, dict] = {}
    endpoint_parts: dict[str, list[dict]] = {}
    endpoint_mode = is_endpoint_adapter(exp)
    ac_mode = is_ac_leg_grid(exp)
    startup_mode = is_ramp_trace_grid(exp)
    logs: dict[str, str] = {}
    traces: dict[str, list[tuple[str, Path]]] = {}
    requests_meta = []
    jobs: list[str] = []
    for group, request_path, request in prepared:
        outdir = run_dir / "klt-out" / group.key
        try:
            response, meta = run_klt_batch(request_path, outdir, pdk.root)
            (outdir / "response.json").write_text(json.dumps(response, indent=2, sort_keys=True) + "\n")
            info = batch_remote_info(response)
            if info["job_id"]:
                jobs.append(str(info["job_id"]))
            _shared_assert_pdk(response, pdk, pin, allow_mismatch, error_cls=HarnessError, backend="batch")
            if is_chained_steps(exp):
                # The chained legs are ONE klt request, so one response
                # covers all three steps of a corner and
                # normalize_chained_response -- completion gate at entry like
                # the other batch normalizers, then normalize_batch_response's
                # per-corner grading -- is the right reader for it.
                res, lg = normalize_chained_response(exp, group, response, outdir, timeout)
            elif endpoint_mode:
                res, lg = normalize_endpoint_response(exp, group, response, outdir)
            elif ac_mode:
                res, lg = normalize_ac_grid_response(exp, group, response, outdir)
            elif startup_mode:
                res, lg = normalize_startup_response(exp, group, response, outdir, timeout)
            else:
                res, lg = normalize_batch_response(exp, group, response, outdir, timeout)
            for r in res:
                for tr in r.get("ramp_monotonicity") or []:
                    p = tr.pop("_trace_path", None)  # harness-internal; never recorded
                    if p:
                        traces.setdefault(r["corner_id"], []).append((tr["trace_file"], Path(p)))
        except HarnessError as exc:
            raise HarnessError(
                f"{exc}\n  request {group.key} failed; no evidence record written, no local "
                f"fallback, no resubmission\n  remote job id(s) from earlier requests: "
                f"{', '.join(jobs) if jobs else 'none'}"
            ) from exc
        for r in res:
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

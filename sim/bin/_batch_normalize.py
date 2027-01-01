"""Normalize batch responses and engine logs into locally graded corner results.

The backend calls the per-adapter normalizers after each request and the
finalizers once all parts of a multi-request corner are available.
"""

from __future__ import annotations

from pathlib import Path

import batch_dropout
import batch_line_regulation as blr
import batch_loop_gain as blg
import batch_startup_ramp as bsr
from _batch_adapters import (
    ac_grid_deck,
    chained_deck,
    chained_module,
    endpoint_deck,
    is_cold_start_crossing,
    leg_template_name,
)
from _batch_allowlist import BatchGroup
from _corner_model import (
    Corner,
    Experiment,
    HarnessError,
    Measurement,
    detect_solver_diagnostic,
    grade_check,
)
from _record_common import is_finite_number as _finite_number
from ramp_monotonicity import ramp_check

__all__ = [
    "normalize_batch_response",
    "normalize_startup_response",
    "normalize_endpoint_response",
    "finalize_endpoint_results",
    "normalize_chained_response",
    "normalize_ac_grid_response",
    "finalize_ac_grid_results",
    "merge_leg_parts",
]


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


def _grade_indexed_corners(
    exp: Experiment, group: BatchGroup, index: tuple[dict, dict], outdir: Path, timeout: int,
    corner_reasons=None,
) -> tuple[list[dict], dict[str, str]]:
    """The grading loop `normalize_batch_response` runs over a response that
    is already matched to the request's points -- `_index_response_corners`'s
    (or `_gate_response`'s) `(want, seen)` -- so an adapter that gated the
    response itself (`normalize_chained_response`, issue #1052) grades from
    that one index instead of matching the same corners a second time. Each
    request point is graded in order from its own raw entry; `corner_reasons`
    rides along as documented on `normalize_batch_response`. Returns
    (results in request point order, {corner id: engine log text})."""
    want, seen = index
    cold_start = group.leg is None and is_cold_start_crossing(exp)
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
    chained grader's worker-error and step-result checks ride along the same
    grading loop (`_grade_indexed_corners`, which that adapter enters with the
    index its own completion gate built, issue #1052), on the corner the
    validated process/temperature pairing already identified (issue #808 --
    the worker's `corner_id` stays provenance, never a key).
    Returns (results in request point order, {corner id: engine log text}).
    """
    if group.leg is None and is_cold_start_crossing(exp):
        # An unfinished / incompatible / unidentified remote job is never a
        # result (issue #374): abort, no record, no fallback. Only that
        # adapter also reads the klt error diagnostics per corner.
        index = _gate_response(group, response)
    else:
        index = _index_response_corners(group, response)
    return _grade_indexed_corners(exp, group, index, outdir, timeout, corner_reasons)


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
    entry the other batch normalizers apply, issue #374 -- and the corner
    index that gate builds is the one graded, issue #1052), a klt-side error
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
    # The completion gate at entry (issue #374) also matches the response's
    # corners to the request's points: the grader reads that one index
    # (issue #1052) rather than matching the same corners a second time.
    index = _gate_response(group, response)
    legs = chained_deck(exp)
    expected = chained_module(exp).step_result_names(legs) + [
        f"meas_{m.name}" for m in exp.measurements
    ]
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

    return _grade_indexed_corners(exp, group, index, outdir, timeout, chained_corner_reasons)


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
    # What this group's request asked for, from the steps it sends: built once
    # per response, then read for every corner in it.
    cards = blg.response_cards(blg.group_steps(ac_grid_deck(exp), group.leg))
    tag = f"[{group.leg}] "

    def extract(rc: dict) -> tuple[dict[str, float | None], list[str]]:
        values, vreasons = blg.extract_values(cards, rc["measurements"])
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

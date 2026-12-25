"""Manifest loading, local ngspice execution and campaign grading for PVT runs."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from _corner_model import (
    Corner, Experiment, HarnessError, Measurement, Pdk, REPO_ROOT,
    detect_solver_diagnostic, fmt_temp, grade_bounds, grade_check, leg_values, window_legs,
)
from _pdk_env import spiceinit_log_section
from _record_common import is_finite_number as _finite_number
from ramp_monotonicity import evaluate_legs, ramp_check


# --------------------------------------------------------------------------
# experiment manifest
# --------------------------------------------------------------------------


def leg_measurement_name(template: str, leg_id: str) -> str:
    """Name of a per-leg measurement. The leg id (which carries the COUT/ESR
    coordinates) is part of the name so every result row is self-describing."""
    return f"{template}__{leg_id}"


def expand_measurements(raw: dict) -> list[Measurement]:
    """Manifest measurements -> concrete Measurements. A `per_leg` template
    becomes one measurement per declared window_grid leg (template order, then
    leg order); everything else passes through unchanged."""
    legs = window_legs(raw)
    out: list[Measurement] = []
    for m in raw["measurements"]:
        if not m.get("per_leg"):
            out.append(Measurement(**m))
            continue
        if not legs:
            raise HarnessError(
                f"measurement {m['name']!r} is per_leg but the manifest declares no window_grid legs"
            )
        for leg in legs:
            fields = {k: v for k, v in m.items() if k != "per_leg"}
            fields.update(
                name=leg_measurement_name(m["name"], leg["id"]),
                leg=leg["id"],
                cout_f=leg["cout_f"],
                esr_ohm=leg["esr_ohm"],
            )
            out.append(Measurement(**fields))
    return out


def load_experiment(path: Path) -> Experiment:
    exp_dir = path.resolve()
    manifest = exp_dir / "experiment.json"
    if not manifest.is_file():
        raise HarnessError(f"no experiment.json in {exp_dir}")
    raw = json.loads(manifest.read_text())
    for key in ("slug", "claim", "schematic", "corners", "measurements"):
        if key not in raw:
            raise HarnessError(f"{manifest}: missing required key {key!r}")
    exp = Experiment(dir=exp_dir, raw=raw)
    exp.measurements = expand_measurements(raw)
    if not exp.schematic.is_file():
        raise HarnessError(f"{manifest}: schematic not found: {exp.schematic}")
    return exp


# --------------------------------------------------------------------------
# corner matrix
# --------------------------------------------------------------------------


def build_matrix(exp: Experiment, args: argparse.Namespace, pin: dict) -> tuple[list[Corner], bool]:
    corners = exp.raw["corners"]
    if args.quick:
        subset = exp.raw.get("quick_subset")
        if not subset:
            raise HarnessError(f"{exp.slug}: --quick needs a quick_subset in experiment.json")
        return [Corner(p, float(t), float(v)) for p, t, v in subset], True

    process = args.process or corners["process"]
    temps = args.temp if args.temp is not None else corners["temperature_c"]
    supplies = args.supply if args.supply is not None else corners["supply_v"]

    known = set(pin["process_corners"])
    unknown = [p for p in process if p not in known]
    if unknown:
        raise HarnessError(
            f"process corner(s) {unknown} are not in sim/pdk.json process_corners "
            f"{sorted(known)}; add them there once verified against the PDK "
            f"library sections"
        )

    matrix = [
        Corner(p, float(t), float(v))
        for p in process
        for t in temps
        for v in supplies
    ]
    is_subset = (
        list(process) != list(corners["process"])
        or [float(t) for t in temps] != [float(t) for t in corners["temperature_c"]]
        or [float(v) for v in supplies] != [float(v) for v in corners["supply_v"]]
    )
    return matrix, is_subset


# --------------------------------------------------------------------------
# deck generation and simulation
# --------------------------------------------------------------------------


def fmt_spice_value(value: float) -> str:
    return repr(float(value))


def window_leg_lines(
    exp: Experiment, leg_ids: list[str] | None = None, corner_id: str = "{corner_id}"
) -> list[str]:
    """The in-deck COUT/ESR window walk (issue #313): one independent block per
    declared leg -- `reset`, that leg's own `alter` cards, its own `tran` and
    measurements. `leg_ids` selects/reorders legs (used by the leg-order
    independence smoke check); the default is the declared order.

    ESR = 0 is realised electrically, not with a stand-in resistor: COUT moves
    to the direct VOUT-to-ground branch (`cdir`) and the series COUT+RESR branch
    is set to 0 F (open); every ESR > 0 leg does the reverse.
    """
    grid = exp.raw.get("window_grid")
    if not grid:
        return []
    by_id = {leg["id"]: leg for leg in grid["legs"]}
    order = leg_ids or exp.leg_order or [leg["id"] for leg in grid["legs"]]
    template = grid["leg_analyses"]
    lines: list[str] = []
    for leg_id in order:
        leg = by_id[leg_id]
        cout, esr = float(leg["cout_f"]), float(leg["esr_ohm"])
        subs = {k: fmt_spice_value(v) for k, v in leg_values(grid, leg).items()}
        lines.append(
            f"* --- window leg {leg_id}: COUT={cout:g} F, ESR={esr:g} ohm "
            "(independent reset/seed/tran) ---"
        )
        for ln in template:
            for key, val in subs.items():
                ln = ln.replace("{" + key + "}", val)
            # `{leg_id}`/`{corner_id}` name a per-leg trace file (issue #336).
            lines.append(ln.replace("{leg_id}", leg_id).replace("{corner_id}", corner_id))
        for m in exp.measurements:
            if m.leg == leg_id:
                lines.append(f"let meas_{m.name} = {m.expr}")
                lines.append(f"print meas_{m.name}")
    return lines


def build_deck(exp: Experiment, pdk: Pdk, corner: Corner, body: list[str]) -> str:
    deck = exp.raw.get("deck", {})
    head = [
        f"* {exp.slug} corner deck -- generated by sim/bin/corner-run.py, do not edit",
        f"* corner: {corner.id}",
        f".param vsup={corner.supply_v}",
    ]
    for name, value in (deck.get("params") or {}).items():
        head.append(f".param {name}={value}")
    for opt in deck.get("options") or []:
        head.append(f".option {opt}")
    head.append(f".temp {fmt_temp(corner.temp_c)}")
    head.append(f'.lib "{pdk.lib_file}" {corner.process}')

    control = [".control", "save all"]
    # `{corner_id}` lets a manifest write a per-corner trace file (issue #309).
    control += [ln.replace("{corner_id}", corner.id) for ln in (deck.get("analyses") or ["op"])]
    control += window_leg_lines(exp, corner_id=corner.id)
    # Per-leg measurements are evaluated inside their own leg block (each leg's
    # tran is its own plot, so a trailing `let` could not see them).
    for m in exp.measurements:
        if m.leg is None:
            control.append(f"let meas_{m.name} = {m.expr}")
    for m in exp.measurements:
        if m.leg is None:
            control.append(f"print meas_{m.name}")
    control += ["quit", ".endc", ".end", ""]

    return "\n".join(head + body + control)


MEAS_RE = re.compile(r"^meas_([A-Za-z0-9_]+)\s*=\s*(-?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)")


def parse_measurements(log: str) -> dict[str, float]:
    values: dict[str, float] = {}
    for line in log.splitlines():
        m = MEAS_RE.match(line.strip())
        if m:
            values[m.group(1)] = float(m.group(2))
    return values


def signal_name(signum: int) -> str:
    """POSIX name for a signal number, e.g. 9 -> 'SIGKILL'."""
    try:
        return signal.Signals(signum).name
    except ValueError:
        return f"signal {signum}"


def exit_note(rc: int, timed_out: bool, killed_by_signal: int | None) -> str:
    """One-line explanation of *why* a corner produced no measurement.

    The three failure modes are otherwise indistinguishable in the record: the
    harness's own timeout, a child killed by a signal from outside the harness
    (OOM killer, an operator, a session reaper), and a clean nonzero exit from
    ngspice itself.
    """
    if timed_out:
        return " (TIMEOUT — the harness killed ngspice after --timeout expired)"
    if killed_by_signal is not None:
        return (
            f" ({signal_name(killed_by_signal)} — ngspice was killed by a signal from"
            " OUTSIDE the harness; the harness did not time it out)"
        )
    return ""


def run_corner(
    exp: Experiment,
    pdk: Pdk,
    corner: Corner,
    body: list[str],
    run_dir: Path,
    log_path: Path | None,
    timeout: int,
) -> dict:
    deck_text = build_deck(exp, pdk, corner, body)
    deck_path = run_dir / f"{corner.id}.deck.spice"
    deck_path.write_text(deck_text)

    started = time.monotonic()
    try:
        proc = subprocess.run(
            ["ngspice", "-b", deck_path.name],
            cwd=run_dir,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
        stdout, stderr, rc = proc.stdout, proc.stderr, proc.returncode
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        rc = -1
        timed_out = True
    elapsed_s = time.monotonic() - started

    # subprocess reports a signal-killed child as a NEGATIVE return code. The
    # harness's own timeout path above is the only place that sets rc = -1, so
    # any other negative rc means something outside the harness killed ngspice.
    killed_by_signal = None if timed_out else (-rc if rc < 0 else None)

    values = parse_measurements(stdout + "\n" + stderr)
    solver_diagnostic = detect_solver_diagnostic(stdout + "\n" + stderr)
    checks = []
    ok = rc == 0 and not timed_out and solver_diagnostic is None
    for m in exp.measurements:
        value = values.get(m.name)
        check = grade_check(m, value)
        checks.append(check)
        ok = ok and check["pass"]

    ramp_legs = []
    ramp_cfg = exp.raw.get("ramp_monotonicity")
    if ramp_cfg:
        ramp_legs = evaluate_legs(ramp_cfg, run_dir, corner.id)
        for leg in ramp_legs:
            check = ramp_check(leg)
            checks.append(check)
            ok = ok and check["pass"]
        if log_path is not None:
            for leg in ramp_legs:
                src = run_dir / leg["trace_file"]
                if src.is_file():
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, log_path.parent / leg["trace_file"])

    log_text = "\n".join(
        [
            f"# corner: {corner.id}",
            f"# process={corner.process} temp={fmt_temp(corner.temp_c)}C "
            f"supply={corner.supply_v:.2f}V",
            f"# ngspice exit: {rc}{exit_note(rc, timed_out, killed_by_signal)}",
            f"# wall clock: {elapsed_s:.1f}s (--timeout was {timeout}s)",
            f"# result: {'PASS' if ok else 'FAIL'}",
            *(
                [f"# solver diagnostic: {solver_diagnostic}"]
                if solver_diagnostic is not None
                else []
            ),
            "",
            "# ngspice was given TWO inputs: the deck below and the .spiceinit below",
            "# it. To reproduce this corner by hand, write the `|`-prefixed deck to",
            f"# {corner.id}.spice, write the `|`-prefixed .spiceinit block to",
            "# `.spiceinit` in the SAME directory, then run",
            f"#     ngspice -b {corner.id}.spice",
            "# Both are required: .spiceinit selects the linear solver, so a run",
            "# without it can differ in its solver diagnostics (issue #190).",
            "",
            "# ==== deck (1st input: the .spice file given to ngspice) ====",
            *[f"| {ln}" for ln in deck_text.splitlines()],
            "",
            *spiceinit_log_section(run_dir),
            "",
            "# ==== ngspice stdout ====",
            stdout.rstrip(),
            "",
            "# ==== ngspice stderr ====",
            stderr.rstrip(),
            "",
        ]
    )
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(log_text)
    if not ok:
        # Failure diagnostics survive --no-write (issue #288): the full
        # simulator log lands next to the deck in the scratch run dir, which CI
        # uploads as an artifact on failure.
        (run_dir / f"{corner.id}.fail.log").write_text(log_text)
        print(f"  ngspice diagnostics ({corner.id}, exit {rc}):", file=sys.stderr)
        for ln in (stdout + "\n" + stderr).splitlines():
            if re.search(r"error|undefined|fatal|cannot|timestep too small", ln, re.I):
                print(f"    {ln.strip()[:200]}", file=sys.stderr)
        print(f"  full log: {run_dir / (corner.id + '.fail.log')}", file=sys.stderr)

    return {
        "corner_id": corner.id,
        "process": corner.process,
        "temperature_c": corner.temp_c,
        "supply_v": corner.supply_v,
        "ngspice_exit": rc,
        "timed_out": timed_out,
        "killed_by_signal": killed_by_signal,
        "killed_by_signal_name": (
            signal_name(killed_by_signal) if killed_by_signal is not None else None
        ),
        "elapsed_s": round(elapsed_s, 3),
        "timeout_s": timeout,
        "measurements": checks,
        **({"ramp_monotonicity": ramp_legs} if ramp_legs else {}),
        "solver_diagnostic": solver_diagnostic,
        "pass": ok,
        "log": str(log_path.relative_to(REPO_ROOT)) if log_path is not None else None,
    }


# --------------------------------------------------------------------------
# window-grid aggregation (issue #313)
# --------------------------------------------------------------------------

GRID_FAILURE_CAP = 200  # failing conditions itemised in the record (count is exact)


def _grid_conditions(exp: Experiment, grid: dict) -> Iterator[tuple[Measurement | None, dict]]:
    """Each condition's bounds (ramp checks carry their own verdict) and failure-row fields."""
    for m in exp.measurements:
        if m.leg is not None:
            yield m, {
                "leg": m.leg,
                "cout_f": m.cout_f,
                "esr_ohm": m.esr_ohm,
                "direction": m.direction,
                "measurement": m.name,
            }
    by_leg = {leg["id"]: leg for leg in grid["legs"]}
    for ramp_leg in (exp.raw.get("ramp_monotonicity") or {}).get("legs") or []:
        leg_id = ramp_leg["id"]
        leg = by_leg.get(leg_id, {})
        yield None, {
            "leg": leg_id,
            "cout_f": leg.get("cout_f"),
            "esr_ohm": leg.get("esr_ohm"),
            "direction": "ramp",
            "measurement": f"ramp_drawdown_{leg_id}_v",
        }


def grid_coverage(exp: Experiment, results: list[dict], corners: list[Corner]) -> dict | None:
    """Conservative campaign-level verdict for a manifest's COUT/ESR window grid.

    The grid PASSes only if EVERY declared (corner x COUT x ESR x direction)
    measurement is present, finite, within its manifest bounds AND flagged
    passing by the per-corner run. The expected set is derived from the manifest
    and the corner matrix, never from what the results happen to contain, so a
    missing leg, a missing corner, a NaN/unparsable value, or one failed
    condition can only lower the verdict. Returns None for an experiment with no
    `window_grid`.
    """
    grid = exp.raw.get("window_grid")
    if not grid:
        return None
    by_corner = {r.get("corner_id"): r for r in results}
    conditions = list(_grid_conditions(exp, grid))
    expected = len(corners) * len(conditions)
    evaluated = passing = 0
    failures: list[dict] = []
    for corner in corners:
        res = by_corner.get(corner.id)
        present = {c.get("name"): c for c in (res or {}).get("measurements") or []}
        for measurement, fields in conditions:
            check = present.get(fields["measurement"], {})
            value = check.get("value")
            if value is None:
                status = "missing"
                reason = (
                    "no result for this condition"
                    if measurement is not None
                    else "no valid ramp-monotonicity trace for this condition"
                )
            elif not _finite_number(value):
                status, reason, value = "non-finite", "value is NaN/inf", None
            else:
                evaluated += 1
                in_bounds, reason = (
                    grade_bounds(measurement, value) if measurement is not None else (True, "")
                )
                if in_bounds and check.get("pass") is True:
                    passing += 1
                    continue
                status, reason = "fail", reason or check.get("reason") or "flagged failing"
            if len(failures) < GRID_FAILURE_CAP:
                failures.append(
                    {
                        "corner_id": corner.id,
                        "process": corner.process,
                        "temperature_c": corner.temp_c,
                        "supply_v": corner.supply_v,
                        **fields,
                        "status": status,
                        "value": value,
                        "reason": reason,
                    }
                )
    n_failures = expected - passing
    complete = expected > 0 and evaluated == expected
    return {
        "title": grid.get("title", ""),
        "legs": [
            {"id": leg["id"], "cout_f": leg["cout_f"], "esr_ohm": leg["esr_ohm"]}
            for leg in grid["legs"]
        ],
        "directions": list(grid.get("directions") or []),
        "leg_order": list(exp.leg_order or [leg["id"] for leg in grid["legs"]]),
        "pvt_points": len(corners),
        "conditions_expected": expected,
        "conditions_evaluated": evaluated,
        "conditions_passing": passing,
        "complete": complete,
        "pass": complete and passing == expected,
        "n_failing_or_missing": n_failures,
        "failures": failures,
        "failures_truncated": max(0, n_failures - len(failures)),
        "sampling_statement": grid.get("sampling_statement", ""),
        "coverage_note": (
            "PVT coverage and COUT/ESR coverage are separate axes: this record ran "
            f"{len(corners)} PVT point(s) x {len(grid['legs'])} declared COUT/ESR leg(s); "
            "the legs are a finite sample of the DR-002 window, not a continuous proof."
        ),
    }


# --------------------------------------------------------------------------
# spread checks (is the harness actually corner-aware?)
# --------------------------------------------------------------------------


def spread_checks(exp: Experiment, results: list[dict]) -> list[dict]:
    out = []
    for check in exp.raw.get("spread_checks") or []:
        name = check["measurement"]
        values = [
            c["value"]
            for r in results
            for c in r["measurements"]
            if c["name"] == name and c["value"] is not None
        ]
        spread = (max(values) - min(values)) if len(values) > 1 else 0.0
        passed = len(values) > 1 and spread >= float(check["min_spread"])
        out.append(
            {
                "measurement": name,
                "min_spread": float(check["min_spread"]),
                "observed_spread": spread,
                "n": len(values),
                "pass": passed,
                "note": check.get("note", ""),
                "reason": (
                    ""
                    if passed
                    else (
                        "fewer than two corner points"
                        if len(values) < 2
                        else "spread below min_spread -- corners may not be taking effect"
                    )
                ),
            }
        )
    return out

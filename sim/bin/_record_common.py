"""Shared `record.md` header/footer rendering for `sim/bin/corner-run.py`
and `sim/bin/mc-run.py` (issue #46).

Standard library only, matching every `render-*.py` / `*-run.py` script's
own convention. The "who/what/where" provenance framing (record id,
experiment identity, PDK/tool/repo state header; timestamp/supersedes
footer) was byte-identical modulo one Tools-line clause between the two
scripts before this module existed -- pure extraction, no behavior change.

Mirrors the `layout/bin/_layout_record_common.py` convention from issue
#41/#44 (PR #42/#45), one directory over. The two modules hold different
schemas and record formats and do not share an import name (#829): layout/bin's
helper is `_layout_record_common`, so a process that has imported both trees'
helpers resolves every `from _record_common import ...` to this module.

Also home to `git()` (issue #51), a `-C <repo_root>` git subprocess helper
shared by `corner-run.py` and `measurements/build_characterization_report.py`
-- both previously carried byte-identical copies.

Also home to `load_corner_run_module()` (issue #96), the importlib-by-path
loader for `corner-run.py` (its filename has a hyphen, so it can't be
`import`ed directly) -- `sim/bin/mc-run.py` and
`measurements/build_characterization_report.py` previously carried
byte-identical copies of this same importlib dance.

Also home to `klt_binary()` (issue #224), the `shutil.which("klt")`
fail-fast check -- `sim/bin/mc-run.py` and `sim/bin/yield-run.py` previously
carried byte-identical copies of this function, differing only in the
trailing usage phrase of their error message.

Also home to `is_finite_number()` (issue #522), the "real finite number (not
bool/NaN/inf)" predicate -- six `sim/bin/` scripts previously carried
byte-equivalent copies under `_finite` / `_finite_number`.

Also home to the thermal staircase runner frame (issue #597): the shared
`thermal_scrub_log` / `thermal_deck_frame` / `ThermalRunner` that the two
thermal drivers previously carried as duplicated `deck_text`/`Runner` copies,
widening the issue-#297 extraction from the leaf helpers to the shell around
them.

Also home to `cold_enable_temps()` (issue #715), the cold-start / EN
re-enable sampling schedule derived from the T_reset and T_trip midpoints --
the integrated bench, the standalone comparator demo and the batch planner
previously carried three syntactically identical copies of the expression.

Also home to `single_corner_campaign()` (issue #869), the four-stage local
staircase campaign around `ThermalRunner` (coarse grid, bisection, amplitude
robustness, cold start / EN re-enable) together with its `result.json`
assembly, bracket summary and workdir cleanup -- the two thermal drivers
previously carried it as two ~70-line copies, 52 non-blank lines in common.
"""

from __future__ import annotations

import datetime
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def git(repo_root: Path, *args: str) -> str:
    """Run `git -C <repo_root> <args>`, returning stripped stdout on
    success or `""` on any subprocess failure (non-zero exit, missing
    git, timeout)."""
    try:
        return subprocess.run(
            ["git", "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


# --------------------------------------------------------------------------
# effective-input fingerprint (issue #237)
# --------------------------------------------------------------------------
#
# A campaign record's schematic freshness (a live re-netlist compared against
# the committed netlist snapshot) says nothing about the OTHER inputs of a run:
# the experiment manifest's analyses, measurement expressions/bounds and
# declared matrix, and the solver settings. This block fingerprints exactly
# those, so `measurements/build_characterization_report.py` can compare a
# record against the current tree without xschem or the PDK.
#
# Every section is built from an explicit ALLOW-LIST of execution-relevant
# manifest keys (never a deny-list), so prose keys -- `claim`, `title`,
# `note`s, `corners_note`, `unit`, ... -- can be edited freely without
# invalidating a simulation. Bump INPUT_FINGERPRINT_VERSION whenever an
# allow-list or the serialization changes: the checker reports a version
# mismatch as "unverified", never as a (false) match or mismatch. The actual
# allow-lists are built inline in `pvt_input_sections()` (sections: analyses,
# measurements, matrix, plus a conditional ramp_monotonicity when the manifest
# declares one and a conditional solver when sim/spiceinit is present) and
# `mc_input_sections()` (analyses, measurements, matrix, netlist_patch).

INPUT_FINGERPRINT_VERSION = 1


def _canon(value):
    """Normalize a JSON value so numerically-equal spellings serialize alike
    (`27` vs `27.0`)."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else float(value)
    if isinstance(value, (list, tuple)):
        return [_canon(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in value.items()}
    return str(value)


def canonical_digest(value) -> str:
    """sha256 of the deterministic (sorted-key, compact) JSON of *value*."""
    text = json.dumps(_canon(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _code_lines(lines) -> list[str]:
    """Drop whole-line `*` SPICE comments and blank lines (prose inside a
    deck's `analyses` list); every other line is execution input."""
    out = []
    for ln in lines or []:
        stripped = str(ln).strip()
        if stripped and not stripped.startswith("*"):
            out.append(stripped)
    return out


def spiceinit_sha256(text: str) -> str:
    """sha256 of an ngspice init-settings file (same digest corner-run.py
    records as `tools.spiceinit_sha256`, issue #190)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def measurement_fingerprint_entry(m: dict) -> dict:
    """The fingerprinted view of one manifest measurement (issue #335).

    Legacy compatibility: `min_inclusive` / `max_inclusive` default to inclusive
    (True). They are added to the entry ONLY when present and not True, so a
    manifest that omits them, or states the default explicitly, digests exactly
    as it did before the flags existed and existing records stay fresh. Any
    non-default (strict or malformed) value enters the digest, so a
    comparison-policy-only change invalidates input freshness.
    """
    entry = {k: m.get(k) for k in ("name", "expr", "min", "max")}
    for flag in ("min_inclusive", "max_inclusive"):
        if flag in m and m[flag] is not True:
            entry[flag] = m[flag]
    return entry


def pvt_input_sections(raw: dict, spiceinit_text: str | None) -> dict[str, str]:
    """Per-dimension digests of a PVT (`corner-run.py`) manifest's effective
    inputs, plus the `sim/spiceinit` solver settings ngspice reads."""
    deck = raw.get("deck") or {}
    corners = raw.get("corners") or {}
    analyses = {
        "options": list(deck.get("options") or []),
        "params": deck.get("params") or {},
        "analyses": _code_lines(deck.get("analyses") or ["op"]),
    }
    grid = raw.get("window_grid")
    if grid:
        # issue #313: the COUT/ESR legs and their per-leg deck template are
        # execution input. Added only when declared, so every other
        # experiment's digest is unchanged.
        analyses["window_grid"] = {
            "legs": grid.get("legs"),
            "directions": grid.get("directions"),
            "leg_analyses": _code_lines(grid.get("leg_analyses")),
            "resr_park_ohm": grid.get("resr_park_ohm"),
        }
    sections = {
        "analyses": canonical_digest(analyses),
        "measurements": canonical_digest(
            {
                "measurements": [measurement_fingerprint_entry(m) for m in raw.get("measurements") or []],
                "spread_checks": [
                    {k: c.get(k) for k in ("measurement", "min_spread")}
                    for c in raw.get("spread_checks") or []
                ],
            }
        ),
        "matrix": canonical_digest(
            {
                "process": corners.get("process"),
                "temperature_c": corners.get("temperature_c"),
                "supply_v": corners.get("supply_v"),
                "quick_subset": raw.get("quick_subset"),
            }
        ),
    }
    if raw.get("ramp_monotonicity"):
        sections["ramp_monotonicity"] = canonical_digest(raw["ramp_monotonicity"])
    if spiceinit_text is not None:
        sections["solver"] = spiceinit_sha256(spiceinit_text)
    return sections


def mc_input_sections(raw: dict) -> dict[str, str]:
    """Per-dimension digests of a Monte Carlo (`mc-run.py`) manifest's
    effective inputs.

    No `solver` section, deliberately: the klt backend runs ngspice under its
    own configuration and this harness cannot show it reads `sim/spiceinit`,
    so claiming that file as an MC input would be a fabricated dependency.
    The sample count / vary / k_sigma / seed are CLI-overridable, so they are
    recorded in the record's own `monte_carlo_request`, not fingerprinted
    against the manifest's defaults.
    """
    corner = raw.get("mc_corner") or {}
    analysis = raw.get("mc_analysis") or {}
    patch = raw.get("netlist_patch")
    return {
        "analyses": canonical_digest({k: v for k, v in analysis.items() if k in ("kind", "args")}),
        "measurements": canonical_digest(
            [
                {"name": m.get("name"), "spice": m.get("spice"), "limits": m.get("limits")}
                for m in raw.get("mc_measurements") or []
            ]
        ),
        "matrix": canonical_digest(
            {k: corner.get(k) for k in ("process", "temperature_c", "vsup")}
        ),
        "netlist_patch": canonical_digest(
            None
            if not patch
            else [
                {k: s.get(k) for k in ("match", "replace", "count")}
                for s in patch.get("substitutions") or []
            ]
        ),
    }


def build_input_fingerprint(kind: str, sections: dict[str, str]) -> dict:
    """The record's `input_fingerprint` block: version, backend kind
    (`pvt` | `mc`), per-dimension digests, and one overall digest."""
    return {
        "version": INPUT_FINGERPRINT_VERSION,
        "kind": kind,
        "sections": dict(sections),
        "sha256": canonical_digest({"version": INPUT_FINGERPRINT_VERSION, "kind": kind, "sections": sections}),
    }


def load_corner_run_module(bin_dir: Path):
    """Import `corner-run.py` by file path and return the loaded module.

    `corner-run.py`'s filename has a hyphen, so it can't be `import`ed
    directly -- this is the importlib-by-path workaround, shared by
    `sim/bin/mc-run.py` and `measurements/build_characterization_report.py`
    (issue #96).

    `bin_dir` is the directory containing `corner-run.py` (`sim/bin/`). It is
    inserted at the front of `sys.path` (if not already present) so that
    `corner-run.py`'s own `from _record_common import ...` resolves, then the
    module is loaded, registered as `sys.modules["corner_run"]` (`dataclass()`
    needs this in `sys.modules` to resolve), and executed.
    """
    bin_dir_str = str(bin_dir)
    if bin_dir_str not in sys.path:
        sys.path.insert(0, bin_dir_str)
    spec = importlib.util.spec_from_file_location("corner_run", Path(bin_dir) / "corner-run.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["corner_run"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def klt_binary(usage_context: str, error_cls: type[Exception] = RuntimeError) -> str:
    """Return the path to the `klt` binary on `PATH`, or raise `error_cls`
    with an install hint if it is missing.

    `usage_context` is the trailing phrase describing what the caller needs
    `klt` for (e.g. `"run Monte Carlo experiments"`), since that's the one
    part of the error message that differs between callers. `error_cls`
    lets each caller preserve its own exception type for an existing
    `except HarnessError` handler (`mc-run.py` uses `corner_run.HarnessError`;
    `yield-run.py` defines its own `HarnessError`).
    """
    exe = shutil.which("klt")
    if not exe:
        raise error_cls(
            "klt not found on PATH; install klayout-tools "
            f"(https://github.com/2AMLogic/klayout-tools) to {usage_context}"
        )
    return exe


JOB_ID_RE = re.compile(r"klt-sim-[0-9a-f]+")

# Shared-fleet saturation (issue #345): the only failure retried. The refusal
# happens at launch, before a job exists, so a resubmit cannot double-run.
CAPACITY_REFUSAL_TEXT = "exceeds BATCH_MAX_CONCURRENT_INSTANCES"
CAPACITY_RETRY_BACKOFF_S = 90
CAPACITY_RETRY_BUDGET_S = 3 * 3600


def run_klt_sim(
    request_path: Path,
    outdir: Path,
    backend: str,
    pdk_root: Path | None = None,
    *,
    klt_exe: str,
    error_cls: type[Exception] = RuntimeError,
    retry_capacity: bool = False,
    extra_args: tuple[str, ...] = (),
    resolve_paths: bool = False,
    require_corners: bool = True,
) -> tuple[dict, dict]:
    """Invoke `klt sim` once (never replaced by a local run) and return
    `(response, meta)`; the one shared copy of what five scripts re-implemented.

    `klt_exe` comes from the caller's `klt_binary(...)` wrapper (which owns
    the install-hint wording and exception type). `pdk_root`, when given, is
    exported as `PDK_ROOT` (issue #211). `klt.stdout`/`klt.stderr` are always
    persisted in `outdir`, and the stdout JSON must be an object; with
    `require_corners` (default) it must also hold a `corners` list, so an
    error envelope is refused rather than read as a sim result.

    `retry_capacity` retries ONLY a fleet-cap refusal (`CAPACITY_REFUSAL_TEXT`
    with no job id seen) every `CAPACITY_RETRY_BACKOFF_S` for at most
    `CAPACITY_RETRY_BUDGET_S`; any other failure is fatal and unretried.
    `resolve_paths` makes `request_path`/`outdir` absolute (a relative `-o`
    breaks klt's per-corner cwd, klayout-tools#2892). Raises `error_cls`,
    keeping whatever stdout/stderr/job ids exist. `meta` is `returncode`,
    `cmd` and `job_ids_seen`.
    """
    if resolve_paths:
        request_path, outdir = request_path.resolve(), outdir.resolve()
    cmd = [
        klt_exe, "sim", str(request_path), "-o", str(outdir),
        "--backend", backend, "--format", "json", *extra_args,
    ]
    env = None
    if pdk_root is not None:
        env = dict(os.environ)
        env["PDK_ROOT"] = str(pdk_root)
    outdir.mkdir(parents=True, exist_ok=True)

    def job_ids(stdout: str, stderr: str) -> list[str]:
        return list(dict.fromkeys(JOB_ID_RE.findall((stdout or "") + "\n" + (stderr or ""))))

    def diag(stdout: str, stderr: str) -> str:
        (outdir / "klt.stdout").write_text(stdout or "")
        (outdir / "klt.stderr").write_text(stderr or "")
        ids = job_ids(stdout, stderr)
        return (
            f"  cmd: {' '.join(cmd)}\n"
            f"  remote job id(s) seen: {', '.join(ids) if ids else 'none'}\n"
            f"  stdout: {(stdout or '').strip()[:2000]}\n"
            f"  stderr: {(stderr or '').strip()[:2000]}\n"
            f"  diagnostics kept in {outdir}"
        )

    def launch() -> subprocess.CompletedProcess:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=None, env=env,
            stdin=subprocess.DEVNULL,
        )

    def capacity_refused(p: subprocess.CompletedProcess) -> bool:
        text = (p.stdout or "") + "\n" + (p.stderr or "")
        return (
            p.returncode != 0
            and CAPACITY_REFUSAL_TEXT in text
            and not JOB_ID_RE.search(text)
        )

    try:
        proc = launch()
        attempts, waited = 1, 0
        while retry_capacity and capacity_refused(proc):
            if waited + CAPACITY_RETRY_BACKOFF_S > CAPACITY_RETRY_BUDGET_S:
                raise error_cls(
                    f"klt sim ({backend}) refused for fleet capacity on all {attempts} "
                    f"attempt(s) over {waited} s (budget {CAPACITY_RETRY_BUDGET_S} s); "
                    "NOT falling back to a local run\n" + diag(proc.stdout, proc.stderr)
                )
            time.sleep(CAPACITY_RETRY_BACKOFF_S)
            waited += CAPACITY_RETRY_BACKOFF_S
            attempts += 1
            proc = launch()
    except subprocess.TimeoutExpired as exc:
        def _s(v):
            return v.decode(errors="replace") if isinstance(v, bytes) else (v or "")
        raise error_cls(
            f"klt sim ({backend}) timed out; NOT resubmitting and NOT falling back to a "
            "local run -- the remote job may still be running\n"
            + diag(_s(exc.stdout), _s(exc.stderr))
        ) from exc
    except OSError as exc:
        raise error_cls(f"could not launch klt sim: {exc}") from exc
    if not proc.stdout.strip():
        raise error_cls(
            f"klt sim produced no stdout (rc {proc.returncode})\n" + diag(proc.stdout, proc.stderr)
        )
    try:
        response = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise error_cls(
            f"klt sim produced non-JSON stdout ({exc}; rc {proc.returncode})\n"
            + diag(proc.stdout, proc.stderr)
        ) from exc
    detail = diag(proc.stdout, proc.stderr)
    if not isinstance(response, dict) or (
        require_corners and not isinstance(response.get("corners"), list)
    ):
        raise error_cls(
            f"klt sim returned an error envelope / non-sim response (rc {proc.returncode})\n"
            + detail
        )
    return response, {
        "returncode": proc.returncode,
        "cmd": cmd,
        "job_ids_seen": job_ids(proc.stdout, proc.stderr),
    }


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


class WorkerPdkStamp:
    """The worker's SOURCES stamp and klt's separate worker/submitter comparison."""

    def __init__(self, remote: dict):
        worker = _as_dict(remote.get("worker_environment"))
        pdk = _as_dict(worker.get("pdk"))
        text = pdk.get("stamp_text")
        self.text = text.strip() if isinstance(text, str) else ""
        self.scope = pdk.get("stamp_scope")
        comparison = _as_dict(worker.get("pdk_stamp_comparison")).get("status")
        self.comparison = comparison if isinstance(comparison, str) and comparison else "unavailable"
        # A SOURCES file can also name other dependencies' commits. Only
        # its open_pdks entry identifies the pin, and only at executed scope.
        revisions = re.findall(r"^open_pdks[ \t]+([0-9a-fA-F]{40})[ \t]*$", self.text, re.MULTILINE)
        self.commit = revisions[0].lower() if self.scope == "executed" and len(revisions) == 1 else None

    def describe(self) -> str:
        # Keep a multi-line SOURCES stamp in one Markdown list item or table cell.
        stamp = " ".join(self.text.splitlines()).replace("|", r"\|")
        if self.commit:
            observation = f"`{stamp}`"
        else:
            observation = "unavailable"
            if stamp:
                observation += f" (reported `{stamp}`, scope `{self.scope or 'unavailable'}`)"
        return f"executed worker PDK stamp {observation}, worker/submitter comparison `{self.comparison}`"


def assert_klt_read_the_pinned_pdk(
    response: dict,
    pdk,
    pin: dict,
    allow_mismatch: bool,
    error_cls: type[Exception] = RuntimeError,
    *,
    backend: str | None = None,
) -> None:
    """Check `klt sim`'s OWN provenance names the PDK this harness pinned.

    The pre-run `resolve_pdk()`/`matches_pin` check (issue #2) verifies the
    install *this harness* resolved. It says nothing about the one `klt`
    resolved, and before issue #211 nothing did: `run_klt_sim` passed no
    `PDK_ROOT`, the request's `models.lib` is relative, and on a host with two
    sky130A installs `klt` read the other one -- so a record could name the
    pinned open_pdks commit while the simulation behind it read a different
    build's FET cards. Passing `PDK_ROOT` fixes the cause; this asserts the
    effect, because a provenance claim nothing checks is the kind that rots
    silently. `allow_mismatch` (`--allow-pdk-mismatch`) downgrades it to a
    warning, the same escape hatch the pre-run check offers. Missing
    provenance counts as a mismatch: absent evidence never implies a pin.

    On a remote run, provenance.pdk.version names the submitter's PDK.
    Independently verify the worker's executed stamp against the repository pin.
    """
    expected = pin["open_pdks_commit"]
    env = _as_dict(response.get("environment"))
    problems = []
    if env.get("engine_host") == "worker" or backend in ("batch", "remote"):
        remote = _as_dict(env.get("remote"))
        worker = WorkerPdkStamp(remote)
        if worker.commit != expected or worker.comparison == "mismatch":
            problems.append(
                f"klt job {remote.get('job_id') or '(no job id reported)'}: {worker.describe()}. "
                f"Expected sim/pdk.json's pinned open_pdks commit {expected}."
            )
    claimed = ((response.get("provenance") or {}).get("pdk") or {}).get("version") or ""
    if expected not in claimed:
        problems.append(
            f"klt sim's own provenance.pdk.version is {claimed!r}, which does not name "
            f"sim/pdk.json's pinned open_pdks commit {expected}\n"
            f"  this harness resolved: {pdk.dir}\n"
            "  check PDK_ROOT and the resolved install"
        )
    if not problems:
        return
    message = "\n".join(problems)
    if not allow_mismatch:
        raise error_cls(message)
    print(f"WARNING: {message}", file=sys.stderr)


def render_record_header(record: dict, tools_line: str) -> list[str]:
    """Render the shared Record ID/Experiment/Claim/Netlist provenance/PDK/
    Tools/Repo state header lines common to both runners' `record.md`.

    `tools_line` is the already-formatted `- **Tools**: ...` value, since
    that's the one line whose content differs between the two callers
    (`mc-run.py` adds a `klt {version}` clause `corner-run.py` doesn't have).
    """
    r = record
    lines = [f"# Record {r['record_id']}", ""]
    lines.append(f"- **Record ID**: {r['record_id']}")
    lines.append(f"- **Experiment**: `{r['experiment']['slug']}` — {r['experiment']['title']}")
    lines.append(f"- **Claim**: {r['experiment']['claim']}")
    lines.append(
        f"- **Netlist provenance**: {r['experiment']['provenance']} "
        f"(`{r['experiment']['provenance_source']}`)"
    )
    pdk = r["pdk"]
    label = "Submitter PDK" if r.get("backend") in ("remote", "batch") else "PDK"
    pin_state = "matches sim/pdk.json pin" if pdk["matches_pin"] else "**MISMATCH vs sim/pdk.json pin**"
    lines.append(
        f"- **{label}**: {pdk['variant']} @ open_pdks `{pdk['installed_commit']}` ({pin_state}); "
        f"models `{pdk['lib_file']}`"
    )
    lines.append(f"- **Tools**: {tools_line}")
    lines.append(
        f"- **Repo state**: `{r['git']['sha']}` on `{r['git']['branch']}`"
        + (" (working tree dirty at run time)" if r["git"]["dirty"] else " (clean working tree)")
    )
    return lines


def render_record_footer(record: dict, script_name: str) -> list[str]:
    """Render the shared Timestamp/Supersedes/Written-by footer lines common
    to both runners' `record.md`, parameterized by the writing script's name
    (e.g. `"corner-run.py"`) for the append-only-evidence note."""
    r = record
    lines = [f"- **Timestamp / author**: {r['timestamp']}, {r['author']}"]
    lines.append(f"- **Supersedes**: {r['supersedes'] or '(none)'}")
    lines.append("")
    lines.append(
        f"Written by `sim/bin/{script_name}`. Append-only: never edit this file — "
        "a correction is a new record with a `Supersedes` field (see `sim/README.md`)."
    )
    lines.append("")
    return lines


# --------------------------------------------------------------------------
# atomic record-ID reservation + exclusive publication (issue #310)
# --------------------------------------------------------------------------
#
# Record IDs are second-resolution UTC time + short SHA, so two invocations
# for the same experiment in the same second pick the same ID. An
# "exists()" pre-check cannot close that window (check-then-act), so each
# runner takes an exclusive reservation -- an atomic `mkdir` under the
# git-ignored scratch tree -- BEFORE creating any scratch directory or
# evidence. The loser fails before netlisting or submission. Publication then
# refuses replacement too (`write_new_text` / `copy_new`, O_EXCL) as a second
# defence. Reservations are never released or deleted by the tools: a consumed
# ID stays consumed (see sim/README.md "Concurrent and interrupted runs").

RESERVATION_DIRNAME = ".reservations"


def reserve_record_id(build_dir: Path, experiment: str, record_id: str, error_cls=RuntimeError) -> Path:
    """Atomically reserve `record_id` for `experiment` (the experiment
    directory name). Returns the reservation directory. Raises `error_cls`
    if another invocation already holds it. Never touches an existing
    reservation."""
    parent = Path(build_dir) / RESERVATION_DIRNAME / experiment
    parent.mkdir(parents=True, exist_ok=True)
    resv = parent / record_id
    try:
        resv.mkdir()  # atomic: exactly one concurrent caller succeeds
    except FileExistsError:
        owner = ""
        try:
            owner = (resv / "owner.json").read_text().strip()
        except OSError:
            pass
        raise error_cls(
            f"record id {record_id} for experiment {experiment} is already reserved "
            f"({resv}{'; owner ' + owner if owner else ''}) -- another run holds it or "
            "was interrupted; wait a second and re-run to mint a fresh id. "
            "Reservations are never removed automatically (sim/README.md)"
        ) from None
    (resv / "owner.json").write_text(
        json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "time": time.time()}) + "\n"
    )
    return resv


def write_new_text(path: Path, text: str) -> None:
    """Write `text` to `path`, refusing (FileExistsError) to replace it."""
    with open(path, "x") as fh:
        fh.write(text)


def copy_new(src, dest: Path) -> None:
    """Copy `src` to `dest`, refusing (FileExistsError) to replace it."""
    with open(src, "rb") as fi, open(dest, "xb") as fo:
        shutil.copyfileobj(fi, fo)


# ---- thermal trip/release search helpers (issue #297) ----------------------
# Shared by sim/thermal/run_hysteresis.py and sim/thermal-regen-cmp/run_demo.py.


def read_dat(path: Path, names):
    """Parse an ngspice `wrdata` file: (time, value) column pairs, one pair per
    vector in `names` order. Returns (time vector from column 0, {name: values})."""
    rows = [list(map(float, ln.split())) for ln in path.read_text().splitlines() if ln.strip()]
    t = [r[0] for r in rows]
    return t, {n: [r[2 * i + 1] for r in rows] for i, n in enumerate(names)}


def at(t, y, t_us):
    """Nearest-sample value of `y` at `t_us` microseconds (no interpolation;
    ties pick the first index, out-of-range targets pick an endpoint)."""
    target = t_us * 1e-6
    best = min(range(len(t)), key=lambda i: abs(t[i] - target))
    return y[best]


def tripped(v_cmp: float, supply_v: float) -> bool:
    """Comparator output counts as tripped when strictly below half-supply."""
    return v_cmp < supply_v / 2


def bisect(pred, lo, hi, tol, want_lowest):
    """pred is monotone: for want_lowest, False..False True..True over [lo,hi]
    (find the lowest True); otherwise True..True False..False (highest True)."""
    assert pred(hi) if want_lowest else pred(lo), "bracket end does not satisfy predicate"
    assert (not pred(lo)) if want_lowest else (not pred(hi)), "bracket other end already satisfies predicate"
    while hi - lo > tol:
        mid = round((lo + hi) / 2, 4)
        ok = pred(mid)
        if want_lowest:
            lo, hi = (lo, mid) if ok else (mid, hi)
        else:
            lo, hi = (mid, hi) if ok else (lo, mid)
    return lo, hi


# ---- cold-start / EN re-enable temperature schedule (issue #715) -------------
# The temperatures the cold-start and EN disable/re-enable checks run at,
# derived from the two bracket midpoints.  One definition shared by
# sim/thermal/run_hysteresis.py, sim/thermal-regen-cmp/run_demo.py and
# sim/bin/batch_thermal_staircase.py (previously three identical copies, so a
# schedule change needed three edits and a fourth copy lived on in a test).


def cold_enable_temps(reset_mid: float, trip_mid: float) -> list[int]:
    """Sorted whole-degree temperatures for the cold-start and EN re-enable
    checks: seven offsets around the two midpoints (-8/-1/+2 around
    `reset_mid`, the window middle, -2/+1/+8 around `trip_mid`), rounded to
    degrees C, de-duplicated and sorted.  A pure function of the midpoints,
    so a resumed batch run reproduces the same set."""
    return sorted({round(x) for x in (reset_mid - 8, reset_mid - 1, reset_mid + 2, (reset_mid + trip_mid) / 2,
                                      trip_mid - 2, trip_mid + 1, trip_mid + 8)})


# ---- thermal staircase runner frame (issue #597) -----------------------------
# The `deck_text`/`Runner` shell around the helpers above, which the two
# thermal drivers (run_hysteresis.py, run_demo.py) previously carried as two
# ~62-line copies, 41 of them byte-identical.


THERMAL_PROGRESS_RE = re.compile(r"\s*Reference value :\s*[-+0-9.eE]+")

# Marker net scanned when corner-run's `detect_solver_diagnostic` finds nothing.
# "Error:" is deliberately included for BOTH benches (issue #597): one copy had
# drifted without it, and a wider net can only surface a diagnostic sooner,
# never hide one the narrower net caught.
THERMAL_EXTRA_MARKERS = ("source stepping failed", "timestep too small", "Transient op", "Error:")


def thermal_scrub_log(raw: str, drop_prefixes: tuple = ()) -> str:
    """Normalised run log for a thermal staircase point: CR -> LF, the
    transient `Reference value :` progress lines blanked, blank lines dropped,
    and lines starting with any of `drop_prefixes` removed (the
    integrated-LDO bench filters its echoed `option SCALE` card)."""
    return "\n".join(
        ln
        for ln in (THERMAL_PROGRESS_RE.sub("", x).rstrip() for x in raw.replace("\r", "\n").splitlines())
        if ln and not ln.startswith(drop_prefixes)
    )


def thermal_deck_frame(
    netlist_body: list[str], pdk, temp_c: float, dist_param: str, dist_val, en_dip: str, dat: str,
    *, vectors: list[str], banner: str, process: str, vsup, tstep: str, t_stop_us,
    extra_options: tuple = (),
) -> str:
    """The deck head/`.control` frame shared by the two thermal staircase
    benches: the `vsup` / disturbance / `en_dip` `.param`s, `.temp`, `.lib`,
    then `tran ... uic` + `wrdata`.  Bench-specific: `banner`, the disturbance
    `.param` name, any `extra_options` `.option` cards, the wrdata `vectors`
    and the corner/`tran` values."""
    head = [
        banner,
        f"* corner: {process} / {vsup} V / {temp_c} C",
        f".param vsup={vsup}",
        f".param {dist_param}={dist_val}",
        f".param en_dip={en_dip}",
        *extra_options,
        f".temp {temp_c}",
        f'.lib "{pdk.lib_file}" {process}',
    ]
    ctl = [
        ".control",
        "save all",
        f"tran {tstep} {t_stop_us}u uic",
        f"wrdata {dat} " + " ".join(vectors),
        "quit",
        ".endc",
        ".end",
        "",
    ]
    return "\n".join(head + netlist_body + ctl)


class ThermalRunner:
    """The local single-corner ngspice staircase runner shared by the two
    thermal benches (sim/thermal/run_hysteresis.py `--backend local` and
    sim/thermal-regen-cmp/run_demo.py): deck write, the `ngspice -b`
    invocation, log scrub + solver-diagnostic fallback, the missing-`.dat`
    error, the per-run `.log`/`.csv` writers, the run counter / `runs` list,
    the progress line and the two monotone hold predicates.

    Subclasses declare their bench constants as class attributes, bind their
    module-level `deck_text` (so it late-binds the module's PROCESS/VSUP),
    and return the bench-specific half of each per-run record from
    `measure(t, v)` (merged after the shared id/corner/tripped-flags frame).
    """

    KEYS: list = []     # read_dat vector names, in wrdata order
    AMP_KEY = ""        # per-run record key carrying the disturbance amplitude
    HOT_AMP = 0.0       # default disturbance amplitudes for the hold predicates
    COLD_AMP = 0.0
    # amplitude-robustness points of the local campaign's stage [3] (issue #869), in bench units
    AMPS_HOT: tuple = ()
    AMPS_COLD: tuple = ()
    T_COLD = T_FORCED = T_HOLD = T_EN_LOW = T_REEN = 0.0  # observation instants (us)
    # Deliberately ONE decimation target for both benches (issue #597): the
    # pre-refactor copies had drifted to 220 vs 260 rows.  The CSV is a
    # human-inspection convenience artifact, not graded evidence, so the
    # unified value carries no bench-specific meaning.
    CSV_ROWS = 260
    # Log-line prefixes dropped before the diagnostic scan; per-bench (the
    # integrated-LDO bench echoes its `option SCALE` card into the log).
    LOG_DROP_PREFIXES: tuple = ()
    EXTRA_MARKERS = THERMAL_EXTRA_MARKERS

    def __init__(self, out: Path, pdk, body, supply_v, detect_diag, work_prefix: str):
        self.out, self.pdk, self.body = out, pdk, body
        self.supply_v, self.detect_diag = supply_v, detect_diag
        self.n = 0
        self.runs: list[dict] = []
        self.work = Path(tempfile.mkdtemp(prefix=work_prefix))
        shutil.copy(Path(__file__).resolve().parents[1] / "spiceinit", self.work / ".spiceinit")
        (out / "runs").mkdir(parents=True, exist_ok=True)

    def rid_suffix(self, amp: float) -> str:
        """Disturbance tag in the run id, in bench units; empty when amp == 0."""
        return ""

    def amp_label(self, amp: float) -> str:  # pragma: no cover - overridden by both benches
        """Disturbance amplitude as the `amplitude_robustness` keys spell it, in bench units."""
        raise NotImplementedError

    def measure(self, t, v) -> dict:  # pragma: no cover - overridden by both benches
        raise NotImplementedError

    def run(self, scenario: str, temp_c: float, amp: float = 0.0, en_dip: str = "vsup") -> dict:
        self.n += 1
        rid = f"{self.n:03d}_{scenario}_{temp_c:g}C" + self.rid_suffix(amp)
        dat = self.work / f"{rid}.dat"
        deck = self.work / f"{rid}.cir"
        deck.write_text(self.deck_text(self.body, self.pdk, temp_c, amp, en_dip, str(dat)))
        proc = subprocess.run(
            ["ngspice", "-b", str(deck)],
            cwd=self.work, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL,
        )
        log = thermal_scrub_log(proc.stdout + "\n" + proc.stderr, self.LOG_DROP_PREFIXES)
        diag = self.detect_diag(log) or next(
            (ln.strip() for ln in log.splitlines() if any(m in ln for m in self.EXTRA_MARKERS)), None
        )
        if not dat.is_file():
            raise RuntimeError(f"{rid}: ngspice produced no data (rc={proc.returncode})\n{log[-800:]}")
        t, v = read_dat(dat, self.KEYS)
        res = {
            "id": rid, "scenario": scenario, "temp_c": temp_c, self.AMP_KEY: amp, "en_dip": en_dip,
            "ngspice_rc": proc.returncode, "solver_diagnostic": diag,
            "cold_start_tripped": tripped(at(t, v["ts_cmp"], self.T_COLD), self.supply_v),
            "forced_tripped": tripped(at(t, v["ts_cmp"], self.T_FORCED), self.supply_v),
            "hold_tripped": tripped(at(t, v["ts_cmp"], self.T_HOLD), self.supply_v),
            **self.measure(t, v),
        }
        (self.out / "runs" / f"{rid}.log").write_text(log + "\n")
        with (self.out / "runs" / f"{rid}.csv").open("w") as f:
            f.write("t_us," + ",".join(self.KEYS) + "\n")
            for i in range(0, len(t), max(1, len(t) // self.CSV_ROWS)):
                f.write(f"{t[i]*1e6:.3f}," + ",".join(f"{v[k][i]:.5f}" for k in self.KEYS) + "\n")
        self.runs.append(res)
        print(f"  {rid}: forced={'T' if res['forced_tripped'] else 'u'} hold={'T' if res['hold_tripped'] else 'u'}"
              f" cold={'T' if res['cold_start_tripped'] else 'u'} diag={diag}", flush=True)
        return res

    # ---- monotone hold predicates -------------------------------------
    def tripped_held(self, temp, amp=None):
        r = self.run("hot", temp, self.HOT_AMP if amp is None else amp)
        return r["forced_tripped"] and r["hold_tripped"]

    def untripped_held(self, temp, amp=None):
        r = self.run("cold_exc", temp, self.COLD_AMP if amp is None else amp)
        return (not r["forced_tripped"]) and (not r["hold_tripped"])


# ---- single-corner staircase campaign (issue #869) ---------------------------
# The four-stage local campaign around the runner above, which the two thermal
# drivers previously carried as two ~70-line copies, together with the
# result.json assembly, the three-line bracket summary and the workdir cleanup.

COARSE_GRID_C = (130, 140, 150, 160, 170, 180, 190)  # stage [1]: the 10 C grid


def coarse_bracket(held: dict, below) -> tuple:
    """(lo, hi) bracket that a coarse-grid hold map implies: `lo` is the highest
    grid point with every point at or below it evaluating to `below`, `hi` the
    next grid point.  The tripped-held map runs F..F T..T (`below` False), the
    untripped-held map T..T F..F (`below` True)."""
    grid = sorted(held)
    lo = max(T for T in grid if all(held[x] == below for x in grid if x <= T))
    return lo, min(T for T in grid if T > lo and held[T] != below)


def single_corner_campaign(r, tol: float, *, rec_id: str, issue: int, process: str, command: str,
                           tools: dict, git: dict, extra: dict | None = None,
                           banner_suffix: str = "") -> dict:
    """Run the local single-corner staircase campaign on `r` (a ThermalRunner)
    and write its `result.json` into `r.out` -- the one campaign behind both
    drivers' local routes (sim/thermal-regen-cmp/run_demo.py and
    sim/thermal/run_hysteresis.py --backend local):

      [1] the coarse COARSE_GRID_C grid -> the monotone bracket of each hold predicate
      [2] bisection: T_reset (falling; tripped state held) and T_trip (rising; untripped held)
      [3] amplitude robustness at the flip points (r.AMPS_HOT / r.AMPS_COLD, spelled by r.amp_label)
      [4] cold start and EN disable/re-enable on the cold_enable_temps schedule

    then the three-line bracket summary, and `r.work` removed.  The provenance
    (`rec_id`, `issue`, `process`, `command`, `tools`, `git` -> `repo`) is
    written through verbatim, the corner being `process` / `r.supply_v`;
    `extra` holds the top-level keys one bench adds between
    `runs_with_solver_diagnostic` and `runs`, and `banner_suffix` extends the
    first stdout line.  Returns the written result."""
    print(f"record {rec_id}: {process} / {r.supply_v} V, bisection tol {tol} C{banner_suffix}", flush=True)

    print("[1] coarse bracket (10 C grid)", flush=True)
    held_t = {T: r.tripped_held(T) for T in COARSE_GRID_C}
    held_u = {T: r.untripped_held(T) for T in COARSE_GRID_C}
    t_lo_reset, t_hi_reset = coarse_bracket(held_t, False)
    t_lo_trip, t_hi_trip = coarse_bracket(held_u, True)

    print("[2] bisect T_reset (falling) and T_trip (rising)", flush=True)
    reset_lo, reset_hi = bisect(r.tripped_held, t_lo_reset, t_hi_reset, tol, True)
    trip_lo, trip_hi = bisect(r.untripped_held, t_lo_trip, t_hi_trip, tol, False)
    reset_mid, trip_mid = (reset_lo + reset_hi) / 2, (trip_lo + trip_hi) / 2

    print("[3] amplitude robustness at the flip points", flush=True)
    robust = {}
    for amp in r.AMPS_HOT:
        robust[f"tripped_held_{r.amp_label(amp)}_at_{reset_hi:g}C"] = r.tripped_held(reset_hi, amp)
        robust[f"tripped_held_{r.amp_label(amp)}_at_{reset_lo:g}C"] = r.tripped_held(reset_lo, amp)
    for amp in r.AMPS_COLD:
        robust[f"untripped_held_{r.amp_label(amp)}_at_{trip_lo:g}C"] = r.untripped_held(trip_lo, amp)
        robust[f"untripped_held_{r.amp_label(amp)}_at_{trip_hi:g}C"] = r.untripped_held(trip_hi, amp)

    print("[4] cold start and EN disable/re-enable inside and outside the window", flush=True)
    pts = cold_enable_temps(reset_mid, trip_mid)
    cold = {T: r.run("cold", T) for T in pts}
    en = {T: r.run("en", T, r.HOT_AMP, "0") for T in pts}

    diag_runs = [x["id"] for x in r.runs if x["solver_diagnostic"]]
    result = {
        "record_id": rec_id,
        "issue": issue,
        "corner": {"process": process, "supply_v": r.supply_v, "note": "single corner; NOT PVT qualification"},
        "bisection_tol_c": tol,
        "t_reset_falling_c": {"bracket": [reset_lo, reset_hi], "midpoint": reset_mid,
                              "def": "lowest T at which the tripped state is still held"},
        "t_trip_rising_c": {"bracket": [trip_lo, trip_hi], "midpoint": trip_mid,
                            "def": "highest T at which the untripped state is still held"},
        "hysteresis_c": {
            "midpoint": trip_mid - reset_mid,
            "min": trip_lo - reset_hi, "max": trip_hi - reset_lo,
            "grid_resolution_c": 2.0,
            "exceeds_grid_resolution": (trip_lo - reset_hi) > 2.0,
        },
        "amplitude_robustness": robust,
        "cold_start_by_temp": {str(T): {"tripped": x["cold_start_tripped"], "sns_minus_ref_mv": x["sns_minus_ref_mv_at_hold"]}
                               for T, x in cold.items()},
        "en_reenable_from_tripped_by_temp": {
            str(T): {
                "tripped_before_dip": x["hold_tripped"], "ts_cmp_while_en_low_v": x["ts_cmp_while_en_low_v"],
                # only the integrated bench's measure() observes EN itself
                **({"en_while_low_v": x["en_while_low_v"]} if "en_while_low_v" in x else {}),
                "tripped_after_reenable": x["after_en_reenable_tripped"],
            } for T, x in en.items()},
        "n_runs": len(r.runs),
        "runs_with_solver_diagnostic": diag_runs,
        **(extra or {}),
        "runs": r.runs,
        "tools": tools,
        "pdk": {"variant": r.pdk.variant, "installed_commit": r.pdk.installed_commit,
                "pinned_commit": r.pdk.pin["open_pdks_commit"], "lib": str(r.pdk.lib_file)},
        "repo": git,
        "command": command,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    (r.out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    h = result["hysteresis_c"]
    print(f"T_reset(falling) = {reset_mid:.3f} C [{reset_lo:g},{reset_hi:g}]")
    print(f"T_trip(rising)   = {trip_mid:.3f} C [{trip_lo:g},{trip_hi:g}]")
    print(f"hysteresis = {h['midpoint']:.3f} C (min {h['min']:.3f}, max {h['max']:.3f}); solver-diagnostic runs: {diag_runs}")
    shutil.rmtree(r.work, ignore_errors=True)
    return result


def is_finite_number(x) -> bool:
    """True for an int/float that is not a bool and not NaN/inf."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

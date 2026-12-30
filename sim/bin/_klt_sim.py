"""Run `klt sim` subprocesses and verify the PDK reported by the worker."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

__all__ = [
    "CAPACITY_REFUSAL_TEXT",
    "CAPACITY_RETRY_BACKOFF_S",
    "CAPACITY_RETRY_BUDGET_S",
    "JOB_ID_RE",
    "WorkerPdkStamp",
    "assert_klt_read_the_pinned_pdk",
    "klt_binary",
    "run_klt_sim",
    "saved_remote_metadata",
]


def klt_binary(usage_context: str, error_cls: type[Exception] = RuntimeError) -> str:
    """Return the path to the `klt` binary on `PATH`, or raise `error_cls`
    with an install hint if it is missing.

    `usage_context` is the trailing phrase describing what the caller needs
    `klt` for (e.g. `"run Monte Carlo experiments"`), since that's the one
    part of the error message that differs between callers. `error_cls`
    lets each caller raise its own exception type (runners pass
    `_corner_model.HarnessError` for their `except HarnessError` handler;
    standalone scripts use the default `RuntimeError`).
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

# klt's code for a paid launch whose outcome it could not confirm
# (klayout-tools#10665): the job may still start. It is never launched again;
# the only recovery is `--attach <error.job_id>`, which collects and launches
# nothing.
LAUNCH_UNKNOWN_CODE = "batch_launch_unknown"


# klt's structured codes for a launch the fleet refused for capacity: the job
# was not launched. Retried here only when the caller owns the capacity wait.
CAPACITY_REFUSAL_CODES = ("batch_no_capacity", "batch_concurrency_cap")

# Per-corner codes of a response klt returned while its job may still be running.
NONTERMINAL_CODES = ("batch_poll_timeout", "batch_job_interrupted")


def _error_envelope(proc: subprocess.CompletedProcess) -> dict:
    """The `error` object of klt's JSON error envelope, else `{}`."""
    for text in (proc.stderr or "", proc.stdout or ""):
        start = text.find("{")
        if start < 0:
            continue
        try:
            body, _ = json.JSONDecoder().raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            return error
    return {}


def _unknown_launch_job(proc: subprocess.CompletedProcess) -> str | None:
    """The job id of klt's `batch_launch_unknown` error envelope, else None."""
    error = _error_envelope(proc)
    job = error.get("job_id")
    if error.get("code") == LAUNCH_UNKNOWN_CODE and isinstance(job, str) and JOB_ID_RE.fullmatch(job):
        return job
    return None


def nonterminal_job(response: dict) -> str | None:
    """The job id of a response reporting a job that may still be running
    (klt's poll timeout or interruption, returned as per-corner errors)."""
    corners = response.get("corners")
    for corner in corners if isinstance(corners, list) else []:
        for diagnostic in _as_dict(corner).get("diagnostics") or []:
            if _as_dict(diagnostic).get("code") in NONTERMINAL_CODES:
                remote = _as_dict(_as_dict(response.get("environment")).get("remote"))
                return str(remote.get("job_id") or "(no job id reported)")
    return None


def _sim_response(proc: subprocess.CompletedProcess) -> dict | None:
    """stdout as a sim response (a `corners` list), else None."""
    try:
        body = json.loads(proc.stdout or "")
    except json.JSONDecodeError:
        return None
    return body if isinstance(body, dict) and isinstance(body.get("corners"), list) else None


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
    launch_attaches: int = 0,
    stop: threading.Event | None = None,
    caller_owns_capacity_wait: bool = False,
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
    `CAPACITY_RETRY_BUDGET_S`. `caller_owns_capacity_wait` (the request asks klt
    not to wait) also retries klt's structured `CAPACITY_REFUSAL_CODES`, so
    that `stop` can end the wait. `launch_attaches` (default 0) recovers a
    request klt reported as `batch_launch_unknown`: up to that many
    `--attach <original job id>` calls, never a second launch. Each call's
    stdout/stderr and `launch-attempts.json` are kept in `outdir`. Once `stop`
    is set, nothing further is launched or attached; an error raised for that
    reason has `not_submitted` set. A response for a job that may still be
    running does not count as collected by `--attach`, and the error then has
    `outstanding_jobs`. Any other failure is fatal and unretried.
    `resolve_paths` makes `request_path`/`outdir` absolute (a relative `-o`
    breaks klt's per-corner cwd, klayout-tools#2892). Raises `error_cls`,
    keeping whatever stdout/stderr/job ids exist. `meta` is `returncode`,
    `cmd`, `job_ids_seen` and `launch_attaches` (`--attach` calls made).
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

    def launch(extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
        return subprocess.run(
            attach_argv(cmd, extra[1]) if extra else cmd, capture_output=True, text=True, timeout=None, env=env,
            stdin=subprocess.DEVNULL,
        )

    def capacity_refused(p: subprocess.CompletedProcess) -> bool:
        text = (p.stdout or "") + "\n" + (p.stderr or "")
        if p.returncode == 0:
            return False
        if caller_owns_capacity_wait and _error_envelope(p).get("code") in CAPACITY_REFUSAL_CODES:
            return True
        return CAPACITY_REFUSAL_TEXT in text and not JOB_ID_RE.search(text)

    def collected(p: subprocess.CompletedProcess) -> bool:
        body = _sim_response(p)
        return body is not None and nonterminal_job(body) is None

    def withheld(message: str) -> Exception:
        error = error_cls(message)
        error.not_submitted = True
        return error

    history: list[dict] = []

    def note(p: subprocess.CompletedProcess, mode: str, disposition: str, job: str | None) -> None:
        n = len(history) + 1
        (outdir / f"klt.attempt-{n}.stdout").write_text(p.stdout or "")
        (outdir / f"klt.attempt-{n}.stderr").write_text(p.stderr or "")
        history.append({
            "attempt": n, "mode": mode, "returncode": p.returncode, "job_id": job,
            "job_ids_seen": job_ids(p.stdout, p.stderr), "disposition": disposition,
        })
        (outdir / "launch-attempts.json").write_text(json.dumps(history, indent=2) + "\n")

    def stopped() -> bool:
        return stop is not None and stop.is_set()

    unknown_job: str | None = None
    attaches = 0
    try:
        if stopped():
            raise withheld("not submitted: another request in this run already failed")
        proc = launch()
        attempts, waited = 1, 0
        while True:
            if unknown_job is None:
                unknown_job = _unknown_launch_job(proc)
                if unknown_job:
                    note(proc, "launch", "launch outcome unknown", unknown_job)
            elif not collected(proc):
                note(proc, "attach", "not collected", unknown_job)
            if unknown_job:
                # From here on only `--attach`: never a second launch.
                if collected(proc) or attaches >= launch_attaches or stopped():
                    break
                print(
                    f"WARNING: klt sim launch outcome unknown for {request_path.name}; job "
                    f"{unknown_job} may still start. --attach {attaches + 1}/{launch_attaches} "
                    f"in {CAPACITY_RETRY_BACKOFF_S} s (nothing is relaunched).",
                    file=sys.stderr,
                )
                time.sleep(CAPACITY_RETRY_BACKOFF_S)
                if stopped():
                    break
                attaches += 1
                proc = launch(("--attach", unknown_job))
                continue
            if not (retry_capacity and capacity_refused(proc)):
                break
            if stopped():
                raise withheld("refused for fleet capacity; not resubmitted after another failure")
            if waited + CAPACITY_RETRY_BACKOFF_S > CAPACITY_RETRY_BUDGET_S:
                raise error_cls(
                    f"klt sim ({backend}) refused for fleet capacity on all {attempts} "
                    f"attempt(s) over {waited} s (budget {CAPACITY_RETRY_BUDGET_S} s); "
                    "NOT falling back to a local run\n" + diag(proc.stdout, proc.stderr)
                )
            time.sleep(CAPACITY_RETRY_BACKOFF_S)
            if stopped():
                raise withheld("refused for fleet capacity; not resubmitted after another failure")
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
        message = f"could not launch klt sim: {exc}"
        if unknown_job:
            # An `--attach` that never started says nothing about the job.
            # No `diag()` here: it writes files, which may be what failed.
            message += (
                f"\n  job {unknown_job} was launched earlier and may still run; it was NOT "
                f"relaunched. Collect it with: {shlex.join(attach_argv(cmd, unknown_job))}\n"
                f"  diagnostics kept in {outdir}"
            )
        error = error_cls(message)
        if unknown_job:
            error.outstanding_jobs, error.cmd = [unknown_job], cmd
        raise error from exc
    if unknown_job:
        body = _sim_response(proc)
        remote = _as_dict(_as_dict(_as_dict(body).get("environment")).get("remote"))
        if not collected(proc) or remote.get("job_id") != unknown_job:
            if collected(proc):
                note(proc, "attach", "response names a different job", unknown_job)
            error = error_cls(
                f"klt sim ({backend}) launch outcome unknown: job {unknown_job} was not collected "
                f"after {attaches} --attach call(s) and may still start. It was NOT relaunched. "
                f"Collect it with: {shlex.join(attach_argv(cmd, unknown_job))}\n"
                + diag(proc.stdout, proc.stderr)
            )
            error.outstanding_jobs, error.cmd = [unknown_job], cmd
            raise error
        if attaches:
            note(proc, "attach", "collected", unknown_job)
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
        "job_ids_seen": list(dict.fromkeys(
            ([unknown_job] if unknown_job else []) + job_ids(proc.stdout, proc.stderr)
        )),
        "launch_attaches": attaches,
    }


def attach_argv(cmd: list[str], job: str) -> list[str]:
    """The command that collects `job`, launched by `cmd`. `--attach` only
    collects; it does not take the launch's `--resume`."""
    return [*(a for a in cmd if a != "--resume"), "--attach", job]


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def saved_remote_metadata(remote: dict) -> dict:
    """The `remote` block a saved point record keeps, from klt's
    `environment.remote`: the job fields and the executed worker's PDK stamp
    (issue #795), so a stored point names the open_pdks build behind it.

    Stamp values are copied verbatim -- `WorkerPdkStamp` normalizes them for
    validation and is deliberately not used here. A missing block yields None
    fields, not a crash; the guard has already refused such a report."""
    worker = _as_dict(remote.get("worker_environment"))
    stamp = _as_dict(worker.get("pdk"))
    comparison = _as_dict(worker.get("pdk_stamp_comparison"))
    return {
        **{k: remote.get(k) for k in ("provider", "job_id", "state", "runner_compatibility")},
        "worker_environment": {
            "pdk": {"stamp_scope": stamp.get("stamp_scope"), "stamp_text": stamp.get("stamp_text")},
            "pdk_stamp_comparison": {"status": comparison.get("status")},
        },
    }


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

    def pin_problem(self, expected: str) -> str | None:
        if self.commit == expected and self.comparison != "mismatch":
            return None
        return f"{self.describe()}. Expected sim/pdk.json's pinned open_pdks commit {expected}."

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
        problem = WorkerPdkStamp(remote).pin_problem(expected)
        if problem:
            problems.append(f"klt job {remote.get('job_id') or '(no job id reported)'}: {problem}")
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

"""Run `klt sim` subprocesses and verify the PDK reported by the worker."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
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

# klt's fixed 900 s limit on the fleet launch command (klayout-tools#11162).
# Unlike a capacity refusal, the outcome is UNKNOWN: a job may have been
# allocated, so a resubmit is opt-in (`launch_retries`) and can pay for a
# second job. Only the response of the resubmitted request is ever read.
LAUNCH_TIMEOUT_TEXT = "batch-fleet-provision.sh launch timed out after"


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
    launch_retries: int = 0,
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
    `CAPACITY_RETRY_BUDGET_S`. `launch_retries` (default 0) also resubmits a
    request that failed on klt's launch timeout (`LAUNCH_TIMEOUT_TEXT`, no
    sim response) at most that many times. Any other failure is fatal and
    unretried.
    `resolve_paths` makes `request_path`/`outdir` absolute (a relative `-o`
    breaks klt's per-corner cwd, klayout-tools#2892). Raises `error_cls`,
    keeping whatever stdout/stderr/job ids exist. `meta` is `returncode`,
    `cmd`, `job_ids_seen` and `launch_retries` (resubmissions used).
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

    def launch_timed_out(p: subprocess.CompletedProcess) -> bool:
        if p.returncode == 0 or LAUNCH_TIMEOUT_TEXT not in (p.stdout or "") + (p.stderr or ""):
            return False
        try:
            body = json.loads(p.stdout or "")
        except json.JSONDecodeError:
            return True
        return not (isinstance(body, dict) and isinstance(body.get("corners"), list))

    try:
        proc = launch()
        attempts, waited, relaunched = 1, 0, 0
        while True:
            if relaunched < launch_retries and launch_timed_out(proc):
                relaunched += 1
                ids = ", ".join(job_ids(proc.stdout, proc.stderr)) or "none"
                print(
                    f"WARNING: klt sim launch timed out for {request_path.name}; resubmission "
                    f"{relaunched}/{launch_retries} in {CAPACITY_RETRY_BACKOFF_S} s. A job may "
                    f"still have been allocated (job id(s) seen: {ids}).",
                    file=sys.stderr,
                )
                time.sleep(CAPACITY_RETRY_BACKOFF_S)
                proc = launch()
                continue
            if not (retry_capacity and capacity_refused(proc)):
                break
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
        "launch_retries": relaunched,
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

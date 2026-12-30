#!/usr/bin/env python3
"""Issue #263: PVT + seeded-mismatch qualification of folded series resistors.

Reads the predeclared ``layout/folded-res-qual/pvt/matrix.json`` and mints one
append-only record under ``layout/folded-res-qual/pvt-reports/<id>/``:

* ``deck.cir`` + ``det.request.json`` + ``mc.request.json`` -- written first.
* ``klt sim`` is run for each request on the backend named by
  ``--backend`` (default: ``$KLT_SIM_BACKEND``, i.e. the Spot batch fleet on
  dispatch workers). There is NO local fallback: if a batch submit fails the
  record is minted as BLOCKED with the exact error and the process exits 2.
* ``det.report.json`` / ``mc.report.json.gz`` -- raw klt reports.
* ``summary.json`` + ``record.md`` -- every verdict, judged against the gates
  in matrix.json (unchanged #253 tolerance + mismatch gates M1/M2).

Standard library + a ``klt`` on PATH. Exit 0 = study complete (any mix of
QUALIFIED / not qualified is a finding); 1 = invalid study (control passed,
missing or mismatched data; ``LATEST`` is not moved); 2 = backend blocked.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import json
import os
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _folded_res_analysis as fra  # noqa: E402
import _folded_res_pvt as pvt  # noqa: E402
from _layout_record_common import git as _repo_git  # noqa: E402

LAYOUT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = LAYOUT_DIR.parent
QUAL_DIR = LAYOUT_DIR / "folded-res-qual"
DEFAULT_MATRIX = "layout/folded-res-qual/pvt/matrix.json"

# The pinned klt refuses a split whose jobs could exceed the fleet's whole-job
# ceiling: units x options.timeout_s + overhead must be <= the ceiling.
JOB_CEILING_S = 3600
JOB_OVERHEAD_S = 120
UNIT_TIMEOUT_S = 120
# A split may not lower the per-unit timeout below this. The corners of record
# 20261017-031511-76e0ba72 ran 10.7-16.6 s each (the report's runtime_s, which
# times the same ngspice process the timeout applies to).
MIN_UNIT_TIMEOUT_S = 60
DEFAULT_MAX_UNITS = (JOB_CEILING_S - JOB_OVERHEAD_S) // MIN_UNIT_TIMEOUT_S


# A job runs its units concurrently (8 workers on a 16-vCPU instance), so the
# serial bound above overstates its wall time about eightfold. A cap above
# DEFAULT_MAX_UNITS states the job ceiling itself as batch.job_timeout_s
# instead. 1600 units x 17 s / 8 workers = 3400 s still fits the ceiling.
MAX_STATED_BOUND_UNITS = 1600


def job_batch_block(max_units: int) -> dict:
    """The request's `batch` block for a split of `max_units` ({} if the serial
    bound of the per-unit timeout already fits)."""
    return {"job_timeout_s": JOB_CEILING_S} if max_units > DEFAULT_MAX_UNITS else {}


def unit_timeout_s(max_units: int) -> int:
    """Per-unit timeout that lets a job of `max_units` fit the job ceiling."""
    if not max_units or DEFAULT_MAX_UNITS < max_units <= MAX_STATED_BOUND_UNITS:
        return UNIT_TIMEOUT_S
    t = min(UNIT_TIMEOUT_S, (JOB_CEILING_S - JOB_OVERHEAD_S) // max_units)
    if max_units < 0 or t < MIN_UNIT_TIMEOUT_S:
        raise SystemExit(f"--max-units-per-job {max_units} cannot give each unit {MIN_UNIT_TIMEOUT_S} s within the "
                         f"{JOB_CEILING_S} s job ceiling (at most {MAX_STATED_BOUND_UNITS})")
    return t


# First release that gives every job of a capped split its own capacity wait
# (klayout-tools 05d0949da). Older clients, including the layout flow's pin,
# count one budget from the start of a request, so later waves get none.
PER_JOB_WAIT_KLT = (0, 10, 0)


def waits_per_job(version_line: str) -> bool:
    """Whether `klt --version` output names such a client."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)(\.dev\d+)?", version_line)
    if not m:
        return False
    release = tuple(int(x) for x in m.group(1, 2, 3))
    return release > PER_JOB_WAIT_KLT or (release == PER_JOB_WAIT_KLT and not m.group(4))


def report_problem(rep: dict, request: dict) -> str:
    """Why a report cannot be judged ('' if it can): every requested unit, and
    no other, must be there with every measurement, from a simulation klt
    graded as passing. An errored corner can still carry numbers."""
    mixed = mixed_library_reason(rep)
    if mixed:
        return mixed
    points = pvt.corner_values(rep)
    names = {m["name"] for m in request["measurements"]}
    bad = [(c, v) for c, v in points if set(v) != names]
    if bad:
        cid, got = bad[0]
        return (f"{len(bad)} units lack a full measurement set (first: {cid}; missing "
                f"{sorted(names - set(got))[:3]}, undeclared {sorted(set(got) - names)[:3]})")
    failed = [c for c in rep["corners"] if c.get("status") != "pass"]
    if failed:
        codes = sorted({d.get("code", "?") for c in failed for d in c.get("diagnostics", [])})
        return (f"{len(failed)} units did not pass (first: {failed[0]['corner_id']} "
                f"{failed[0].get('status')}, diagnostics {codes})")
    if rep.get("status") != "pass":
        return f"report status {rep.get('status')!r}, expected 'pass'"
    expected = pvt.expected_units(request)
    if len(points) != len(expected):
        return f"unit count {len(points)}, expected {len(expected)}"
    missing = set(expected) - {pvt.unit_key(c) for c in rep["corners"]}
    if missing:
        return (f"{len(missing)} requested units are absent (other units were returned in their place; "
                f"first missing: {sorted(missing, key=repr)[0]})")
    if request.get("monte_carlo"):
        draws = pvt.expected_draws(request)
        wrong = [c["corner_id"] for c in rep["corners"]
                 if {k: (c.get("monte_carlo") or {}).get(k) for k in draws[pvt.unit_key(c)]} != draws[pvt.unit_key(c)]]
        if wrong:
            return (f"{len(wrong)} units were not drawn with the seeds of this request's base seed "
                    f"{request['monte_carlo']['seed']} (first: {wrong[0]})")
    return ""


def check_prior_requests(prior: Path, requests: dict[str, dict]) -> None:
    """The results a resume reuses must have been asked for by the same requests
    this run records (the per-unit timeout, which changes no result, aside)."""
    def asked(req: dict) -> dict:
        return {**req, "options": {k: v for k, v in req.get("options", {}).items() if k != "timeout_s"}}

    for name, req in requests.items():
        path = prior / f"{name}.request.json"
        if not path.exists() or asked(json.loads(path.read_text())) != asked(req):
            raise SystemExit(f"--resume-from {prior}: {path.name} is missing or differs from the request this "
                             "matrix and tooling generate; refusing to mix")


def failed_controls(det_report: dict, matrix: dict, tol: dict) -> str:
    """Why the deterministic report invalidates the study ('' if it does not):
    a known nonequivalent control passed. Needs no Monte Carlo result."""
    det = pvt.det_shifts(pvt.corner_values(det_report), matrix, tol)
    controls = {d["schematic_device"]: d["control_segments"] for d in matrix["devices"]}
    decision = control_decision(pvt.qualification(det, {}, matrix), controls)
    return "" if decision.ok else decision.message


def load_attach_ids(path: Path, processes: list[str]) -> dict[str, str]:
    """The resume manifest: exactly one distinct job id per MC process. Checked
    before anything runs, since a missing id would be an ordinary submit."""
    ids = json.loads(path.read_text())
    if not (isinstance(ids, dict) and sorted(ids) == sorted(processes)
            and all(isinstance(v, str) and v.strip() for v in ids.values())
            and len(set(ids.values())) == len(ids)):
        raise SystemExit(f"{path}: need one distinct job id for each of {', '.join(processes)} "
                         f"and nothing else, got {json.dumps(ids)}")
    return ids


def worker_pdk(remote, pin: str) -> str:
    """The PDK the fleet workers report having run, as opposed to the
    submitter's install. `remote` is one report's `environment.remote`, or a
    list of them; a split run's holds one entry per job under `fleet`."""
    def workers(r):
        if isinstance(r, list):
            return [w for x in r for w in workers(x)]
        return workers(r["fleet"]) if r and "fleet" in r else [r]

    seen = []
    for r in workers(remote):
        env = (r or {}).get("worker_environment") or {}
        pdk = env.get("pdk") or {}
        stamp = pdk.get("stamp_text")
        if not stamp:
            text = "no worker PDK stamp reported"
        else:
            text = f"{stamp} ({'matches' if pin in stamp else 'DIFFERS from'} pin)"
            if pdk.get("models_staged"):
                text += ", models staged from the submitter so the stamp describes the image tree"
        status = (env.get("pdk_stamp_comparison") or {}).get("status", "not reported")
        seen.append(f"{text}; klt worker/submitter comparison: {status}")
    return " | ".join(dict.fromkeys(seen))


# klt's codes for a batch unit that never ran (sim_batch_resume.UNRUN_BATCH_CODES);
# `klt sim --resume` dispatches such units again.
UNRUN_CODES = frozenset({"lost_shard", "batch_launch_credentials", "batch_job_failed", "batch_job_timeout",
                         "batch_poll_timeout", "batch_job_interrupted"})


def unrun_reason(rep: dict) -> str:
    """The distinct diagnostics of a report's units that never ran ('' if none):
    a job the fleet refused, lost or failed comes back inside a report, not as
    an error."""
    per_unit = [[d for d in c.get("diagnostics", []) if d.get("code") in UNRUN_CODES] for c in rep.get("corners", [])]
    unrun = [d for d in per_unit if d]
    if not unrun:
        return ""
    distinct = list(dict.fromkeys(json.dumps(d, sort_keys=True) for u in unrun for d in u))
    return f"{len(unrun)} of {len(per_unit)} units never ran: " + "; ".join(distinct)


def mixed_library_reason(rep: dict) -> str:
    """klt's finding that a resumed report combines units run under different
    model libraries ('' if it made none). klt grades such units as passing, but
    they are not one sample population, and another resume reuses them."""
    reuse = ((rep.get("environment") or {}).get("resume") or {}).get("models_lib_reuse") or {}
    found = [d for d in rep.get("diagnostics", []) if d.get("code") == "resume_models_lib_mixed"]
    if reuse.get("status") != "mismatch" and not found:
        return ""
    detail = reuse.get("warning") or " ".join(d.get("message", "") for d in found)
    return f"resume_models_lib_mixed: {detail}".strip()


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def pct(x: float, d: int = 4) -> str:
    return f"{x * 100:+.{d}f} %"


def sim_cmd(klt: str, req: Path, backend: str, attach: str | None = None,
            wait_s: int = 0, max_units: int = 0, max_jobs: int = 0) -> list[str]:
    """`klt sim` argv. Capacity wait and job splitting are batch-only; the
    wait is not sent with `--attach`, which launches nothing. Each request gets
    its own `--outdir`, which keeps the requests' klt artifacts apart: they
    share a directory, so klt's default output directory would be common."""
    outdir = req.parent / ".klt" / "sim" / req.name.removesuffix(".request.json")
    cmd = [*shlex.split(klt), "sim", str(req), "--backend", backend, "--format", "json", "--outdir", str(outdir)]
    if backend == "batch":
        if max_units:
            cmd += ["--max-units-per-job", str(max_units)]
            if max_jobs:
                cmd += ["--max-concurrent-jobs", str(max_jobs)]
        if wait_s and not attach:
            cmd += ["--wait-for-capacity", str(wait_s)]
    if attach:
        cmd += ["--attach", attach]
    return cmd


def run_sim(klt: str, req: Path, backend: str, env: dict, attach: str | None = None,
            wait_s: int = 0, max_units: int = 0, max_jobs: int = 0,
            resume: bool = False) -> tuple[dict | None, str, int]:
    cmd = sim_cmd(klt, req, backend, attach, wait_s, max_units, max_jobs)
    proc = sh(cmd + (["--resume"] if resume else []), env=env)
    try:
        rep = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        rep = None
    if rep is not None and "error" in rep:
        # stderr names the submitted jobs, which the error object may not
        return None, "\n".join(filter(None, [json.dumps(rep["error"]), proc.stderr.strip()])), proc.returncode
    if rep is None:
        return None, (proc.stderr.strip() or "no stdout"), proc.returncode
    return rep, proc.stderr.strip(), proc.returncode


class ControlDecision(NamedTuple):
    ok: bool
    message: str
    exit_code: int


def control_decision(quals: list[dict], controls: dict[str, list[int]]) -> ControlDecision:
    """Study validity from the known nonequivalent controls (issue #306: pure,
    PDK-free tested). Any qualification row flagged `control` whose
    deterministic criterion passed (`det_ok`) invalidates the study: exit 1.
    `controls` maps each device to its declared control segment counts, all
    named in the message."""
    ctl_fail = [q for q in quals if q["control"] and q["det_ok"]]
    control_ok = not ctl_fail
    message = ("The known nonequivalent control(s) "
               + ", ".join(f"{d} N={n}" for d, ns in controls.items() for n in ns)
               + (" FAILED the deterministic criterion as required (study valid)." if control_ok
                  else " PASSED the deterministic criterion: the study is INVALID."))
    return ControlDecision(control_ok, message, 0 if control_ok else 1)


def render(summary: dict) -> str:
    L = []
    a = L.append
    a(f"# Folded-resistor PVT / mismatch qualification -- record {summary['record_id']}\n")
    a("Issue #263. Isolated passive devices only (PDK resistor model chains plus the measured li1 joint "
      "resistance). **Not** a full-core compliance claim and not a layout record. The matrix, the "
      "equivalence criterion (unchanged from #253) and the mismatch gates M1/M2 were committed in "
      f"`{summary.get('matrix', DEFAULT_MATRIX)}` before any run.\n")
    if summary["status"] != "COMPLETE":
        a(f"## Status: {summary['status']}\n")
        a(f"```\n{summary.get('blocked_reason', '')}\n```\n")
        a("No local fallback was run (host rule: grids go to the batch fleet). The matrix and request "
          "files in this directory are the supportable deliverable; **no segment-count recommendation "
          "is made from this record.**\n")
        return "\n".join(L)
    p = summary["provenance"]
    a("## Provenance\n")
    for k, v in p.items():
        a(f"- **{k}**: {v}")
    a("")
    a("## Tolerance (unchanged from #253)\n")
    a("| resistor | sigma_local (unsplit) | tolerance (3 sigma) |\n|---|---|---|")
    for d, t in summary["tolerance"].items():
        a(f"| {d} | {t['sigma_frac'] * 100:.4f} % | {t['tolerance_frac'] * 100:.4f} % |")
    a("")
    a(f"## Deterministic matrix ({summary['det_points']} corner x temperature x voltage points)\n")
    a("Shift = R_chain / R_unsplit - 1, each taken at the same point. `j1` = measured pinned-geometry "
      "strap (37.79 ohm/joint), the judged column; `noj` = PDK model only; `j4` = 4x joint sensitivity.\n")
    for dev in summary["devices"]:
        a(f"### {dev}\n")
        a("| N | worst shift (j1) | at | min..max (j1) | noj worst | j4 worst | verdict (j1) | j4 verdict |\n|---|---|---|---|---|---|---|---|")
        for r in summary["det"]:
            if r["device"] != dev or r["mode"] != "j1":
                continue
            n = r["segments"]
            nj = next(x for x in summary["det"] if x["device"] == dev and x["segments"] == n and x["mode"] == "noj")
            j4 = next(x for x in summary["det"] if x["device"] == dev and x["segments"] == n and x["mode"] == "j4")
            ctl = " (control)" if n in summary["controls"].get(dev, []) else ""
            a(f"| {n}{ctl} | {pct(r['worst_shift'])} | `{r['worst_point']}` | {pct(r['min_shift'])} .. {pct(r['max_shift'])} "
              f"| {pct(nj['worst_shift'])} | {pct(j4['worst_shift'])} | {r['verdict']} | {j4['verdict']} |")
        a("")
    a(f"## Seeded mismatch Monte Carlo (n={summary['mc']['n']} per point, seed {summary['mc']['seed']}, "
      f"{summary['mc_points']} process x temperature points, joint mode j1)\n")
    a("M1: |mean shift| <= tolerance at every point. M2: sigma_chain/sigma_unsplit <= "
      f"{summary['mc']['sigma_ratio_max']} at every point. Mean-shift standard error is in the JSON.\n")
    a("Sigma-ratio SE assumes independent Gaussian samples (relative SE of each sample sigma = 1/sqrt(2(n-1))). "
      "An M2 verdict is *resolved* when ratio +- 2 SE lies entirely on one side of the gate at every point (PASS) "
      "or at any failing point (FAIL); otherwise it is *ambiguous*. No multiple-comparison correction over the "
      f"{summary['mc_points']} points is applied.\n")
    a("| resistor | N | worst abs mean shift | worst sigma ratio +- SE | M1 | M2 | M2 resolution |\n|---|---|---|---|---|---|---|")
    for r in summary["mc_rollup"]:
        a(f"| {r['device']} | {r['segments']} | {r['worst_abs_mean_shift'] * 100:.4f} % "
          f"| {r['worst_sigma_ratio']:.4f} +- {r['worst_sigma_ratio_se']:.4f} "
          f"| {'pass' if r['m1'] else 'FAIL'} | {'pass' if r['m2'] else 'FAIL'} | {r['m2_resolution']} |")
    a("")
    a("### Sigma detail at tt_mm / 27C (relative, j1)\n")
    a("| resistor | N | sigma unsplit | sigma chain | ratio | mean shift +- SE |\n|---|---|---|---|---|---|")
    for r in summary["mc_detail_tt27"]:
        a(f"| {r['device']} | {r['segments']} | {r['sigma_rel_unsplit'] * 100:.4f} % | {r['sigma_rel_chain'] * 100:.4f} % "
          f"| {r['sigma_ratio']:.3f} +- {r['sigma_ratio_se']:.3f} | {pct(r['mean_shift'])} +- {r['mean_shift_se'] * 100:.4f} % |")
    a("")
    a("## Qualification and recommendation\n")
    a("QUALIFIED = deterministic criterion (all points, j1) AND M1 AND M2.\n")
    a("| resistor | N | det worst | det | M1 | M2 | QUALIFIED | j4 flips verdict |\n|---|---|---|---|---|---|---|---|")
    for q in summary["qualification"]:
        ctl = " (control)" if q["control"] else ""
        a(f"| {q['device']} | {q['segments']}{ctl} | {q['det_worst_abs_shift'] * 100:.4f} % | {'ok' if q['det_ok'] else 'FAIL'} "
          f"| {'ok' if q['m1'] else 'FAIL'} | {'ok' if q['m2'] else 'FAIL'} | **{'YES' if q['qualified'] else 'no'}** | {'yes' if q['j4_flips'] else 'no'} |")
    a("")
    if summary.get("comparison"):
        cmpd = summary["comparison"]
        a(f"### Comparison with record {cmpd['against']} (M2 verdicts, old vs new)\n")
        a("Ratios are the worst over all MC points. `old` = that record, `new` = this one.\n")
        if cmpd.get("pdk"):
            a(cmpd["pdk"] + "\n")
        a("| resistor | N | old ratio | old M2 | new ratio | new M2 | new resolution | verdict flipped |\n|---|---|---|---|---|---|---|---|")
        fm = lambda v: "-" if v is None else f"{v:.4f}"
        fv = lambda v: "-" if v is None else ("pass" if v else "FAIL")
        for c in cmpd["rows"]:
            a(f"| {c['device']} | {c['segments']} | {fm(c['old_ratio'])} | {fv(c['old_m2'])} | {fm(c['new_ratio'])} "
              f"| {fv(c['new_m2'])} | {c['new_resolution'] or '-'} | {'yes' if c['flipped'] else 'no'} |")
        a("")
    a("### Control check\n")
    a(summary["control_check"] + "\n")
    a("### Divider (R_FB) VOUT sensitivity, informational\n")
    a("Relative VOUT change of the 1:2 divider from the deterministic worst R_FB shift, if only R_FB_A is "
      "folded vs. all three units folded identically (common shift cancels to first order). Not a spec claim.\n")
    a("| N | worst unit shift | only R_FB_A folded | all three folded |\n|---|---|---|---|")
    for r in summary["divider"]:
        a(f"| {r['segments']} | {pct(r['shift'])} | {pct(r['vout_only_a'])} | {pct(r['vout_all'])} |")
    a("")
    a("### R_BIAS current sensitivity, informational\n")
    a("I_bias ~ 1/R_BIAS to first order; the worst deterministic R shift moves I_bias by the negative of it. "
      "Whether that is acceptable is a design/spec decision, not made here.\n")
    a("## Verdict\n")
    for dev, rec in summary["recommendation"].items():
        if rec is None:
            a(f"- **{dev}: NO QUALIFIED FOLD** among the candidates; only the unsplit device is supported.")
        else:
            a(f"- **{dev}: largest qualified segment count N = {rec}** (uncompensated, drawn L = schematic L). "
              "Candidates above it are not qualified in this record.")
    a("\nThese are passive-device electrical results. They do not touch the Area row, do not "
      "claim core compliance, and leave length compensation and schematic changes out of scope.\n")
    a("## Limitations\n")
    for lim in summary["limitations"]:
        a(f"- {lim}")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", type=Path, default=QUAL_DIR / "pvt" / "matrix.json")
    ap.add_argument("--out-root", type=Path, default=QUAL_DIR / "pvt-reports")
    ap.add_argument("--backend", default=os.environ.get("KLT_SIM_BACKEND", "batch"))
    ap.add_argument("--klt", default="klt")
    ap.add_argument("--pdk-root", type=Path, default=Path(os.environ.get("PDK_ROOT", Path.home() / ".ciel")))
    ap.add_argument("--wait-for-capacity", type=int, default=600,
                    help="batch: seconds each launch waits out a fleet capacity refusal (a split of more than "
                         "--max-concurrent-jobs jobs needs a klt that counts this per job)")
    ap.add_argument("--max-units-per-job", type=int, default=DEFAULT_MAX_UNITS,
                    help="batch: split each request into jobs of at most this many units, lowering the per-unit "
                         "timeout so a job fits the fleet's whole-job ceiling (0 = no split; ignored with "
                         "--resume-from, which re-attaches to unsplit jobs)")
    ap.add_argument("--max-concurrent-jobs", type=int, default=8,
                    help="batch: cap on split jobs in flight across the whole run (at least 1); divided "
                         "between the MC requests under --parallel-mc")
    ap.add_argument("--parallel-mc", action="store_true",
                    help="submit the per-process MC requests together (after det passes) instead of one at a time")
    ap.add_argument("--resume-retries", type=int, default=0,
                    help="batch split: re-run a request with `klt sim --resume` up to this many times while its "
                         "report cannot be judged (lost or interrupted jobs); only the failed units run again. "
                         "Each report retried from is kept as <request>.attempt-<n>.report.json.gz")
    ap.add_argument("--measure-form", choices=("expr", "meas"), default="expr",
                    help="'meas' = `.meas dc` cards, for older klt clients without measurements[].expr")
    ap.add_argument("--resume-from", type=Path,
                    help="earlier record dir holding det.report.json, mc-<process>.request.json and mc-jobs.json "
                         "({process: batch job id}, from `klt sim --submit-only`): mint a NEW record that reuses the "
                         "raw det report and re-attaches to the already-submitted MC jobs instead of submitting")
    ap.add_argument("--compare-to", type=Path,
                    help="earlier record dir whose M2 verdicts are tabulated against this run's")
    ap.add_argument("--dry-run", action="store_true", help="write deck/requests and exit (no simulation)")
    args = ap.parse_args()
    if args.max_concurrent_jobs < 1:
        ap.error("--max-concurrent-jobs must be at least 1: klt launches every split job at once without a cap")
    if args.resume_retries < 0:
        ap.error("--resume-retries must not be negative")

    matrix = json.loads(args.matrix.read_text())
    sim_pdk = json.loads((REPO_ROOT / "sim" / "pdk.json").read_text())
    pdk_variant_dir = args.pdk_root / sim_pdk["variant"]
    src = (pdk_variant_dir / "SOURCES").read_text() if (pdk_variant_dir / "SOURCES").exists() else ""
    m = re.search(r"open_pdks\s+([0-9a-f]{40})", src)
    pdk_commit = m.group(1) if m else "unknown"
    if pdk_commit != sim_pdk["open_pdks_commit"]:
        raise SystemExit(f"PDK at {pdk_variant_dir} is {pdk_commit}, pin is {sim_pdk['open_pdks_commit']}")
    lib_dir = pdk_variant_dir / "libs.tech" / "combined"
    lib_text = (lib_dir / "sky130.lib.spice").read_text()
    glob_text = (lib_dir / "continuous" / "models_global.spice").read_text()
    tol_info = {
        d["schematic_device"]: fra.tolerance(d["model"], d["w_um"], d["l_um"], glob_text, lib_text)
        for d in matrix["devices"]
    }
    tol = {k: v["tolerance_frac"] for k, v in tol_info.items()}

    # A resume re-attaches to jobs submitted unsplit, so it must not re-plan a split.
    max_units = args.max_units_per_job if args.backend == "batch" and not args.resume_from else 0
    timeout_s = unit_timeout_s(max_units)
    batch_block = job_batch_block(max_units)

    def mc_request(processes: list[str] | None = None) -> dict:
        req = pvt.mc_request(matrix, "deck.cir", args.measure_form, processes)
        req["options"]["timeout_s"] = timeout_s
        if batch_block:
            req["batch"] = batch_block
        return req

    det_req = pvt.det_request(matrix, "deck.cir", args.measure_form)
    det_req["options"]["timeout_s"] = timeout_s
    if batch_block:
        det_req["batch"] = batch_block
    mcm = matrix["monte_carlo"]
    # MC goes out as one request per process section so each fleet job fits its time limit.
    requests = {"det": det_req, **{f"mc-{p}": mc_request([p]) for p in mcm["process"]}}
    attach_ids = {}
    parallel = len(mcm["process"]) if args.parallel_mc and not args.resume_from else 1
    if parallel > args.max_concurrent_jobs:
        ap.error(f"--parallel-mc needs --max-concurrent-jobs of at least {parallel}")
    job_cap = args.max_concurrent_jobs // parallel
    if args.resume_from:
        attach_ids = load_attach_ids(args.resume_from / "mc-jobs.json", mcm["process"])
        check_prior_requests(args.resume_from, requests)
        if (args.resume_from / "deck.cir").read_text() != pvt.build_deck(matrix, args.measure_form):
            raise SystemExit(f"--resume-from {args.resume_from}: deck.cir differs from the one this tooling generates; "
                             "refusing to mix")
    env = dict(os.environ)
    env["PDK_ROOT"] = str(args.pdk_root)
    klt_ver = "" if args.dry_run else sh([*shlex.split(args.klt), "--version"]).stdout.strip()
    if not args.dry_run and max_units and args.wait_for_capacity and not waits_per_job(klt_ver):
        waves = max(-(-(-(-len(pvt.expected_units(r)) // max_units)) // job_cap)
                    for r in requests.values())
        if waves > 1:
            raise SystemExit(f"{klt_ver or 'unknown klt'}: this split needs {waves} waves of jobs, and only klt >= "
                             f"{'.'.join(map(str, PER_JOB_WAIT_KLT))} gives each job its own "
                             "--wait-for-capacity; pass such a client with --klt")

    git_sha = _repo_git(REPO_ROOT, "rev-parse", "HEAD")
    git_dirty = bool(_repo_git(REPO_ROOT, "status", "--porcelain", "--", "layout/bin", "layout/folded-res-qual/pvt"))
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    record_id = f"{ts}-{_repo_git(REPO_ROOT, 'rev-parse', '--short', 'HEAD')}"
    out = args.out_root / record_id
    out.mkdir(parents=True, exist_ok=False)  # append-only: never reuse an id
    print(f"run-folded-res-pvt: record {record_id} -> {out}")

    matrix_path = args.matrix.resolve()
    matrix_name = (matrix_path.relative_to(REPO_ROOT).as_posix() if matrix_path.is_relative_to(REPO_ROOT)
                   else str(matrix_path))
    (out / "matrix.json").write_text(args.matrix.read_text())
    (out / "deck.cir").write_text(pvt.build_deck(matrix, args.measure_form))
    mc_req = mc_request()
    (out / "det.request.json").write_text(json.dumps(det_req, indent=2) + "\n")
    (out / "mc.request.json").write_text(json.dumps(mc_req, indent=2) + "\n")
    if args.dry_run:
        return 0

    summary: dict = {"record_id": record_id, "status": "COMPLETE", "matrix": matrix_name}
    reports = {}
    jobs = [(name, out / f"{name}.request.json") for name in requests]
    for name, req in jobs[1:]:
        req.write_text(json.dumps(requests[name], indent=2) + "\n")
    prior_det = None
    if args.resume_from:
        prior = args.resume_from
        prior_det = json.loads((prior / "det.report.json").read_text())
        (out / "mc-jobs.json").write_text(json.dumps(attach_ids, indent=2) + "\n")
        (out / "RESUMED_FROM").write_text(f"{prior.name}\n")
        jobs = [j for j in jobs if j[0] != "det"]
    shards: dict[str, dict] = {}

    def stop(status: str, reason: str, code: int) -> int:
        summary.update(status=status, blocked_reason=reason,
                       provenance={"klt": klt_ver, "backend": args.backend, "git_sha": git_sha})
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        (out / "record.md").write_text(render(summary))
        print(reason, file=sys.stderr)
        return code

    if prior_det is not None:
        problem = report_problem(prior_det, det_req) or failed_controls(prior_det, matrix, tol)
        if problem:
            (out / "det.report.json").write_text(json.dumps(prior_det, indent=1))
            return stop("INVALID", f"det (reused from {args.resume_from.name}): {problem}", 1)

    def keep(stem: str, rep: dict) -> None:
        (out / f"{stem}.report.json.gz").write_bytes(gzip.compress(json.dumps(rep, indent=1).encode()))

    def submit(name: str, req: Path) -> tuple[dict | None, str, int]:
        attach = attach_ids[name.removeprefix("mc-")] if args.resume_from else None
        # det runs alone, so it may use the whole job cap
        cap = args.max_concurrent_jobs if name == "det" else job_cap
        for attempt in range(args.resume_retries + 1):
            rep, msg, rc = run_sim(args.klt, req, args.backend, env, attach,
                                   args.wait_for_capacity, max_units, cap, resume=attempt > 0)
            if rep is None or not max_units:
                break
            problem = unrun_reason(rep) or report_problem(rep, requests[name])
            if not problem or mixed_library_reason(rep) or attempt == args.resume_retries:
                break
            # the retry may fail outright, so keep what this attempt measured first
            keep(f"{name}.attempt-{attempt + 1}", rep)
            print(f"{name}: attempt {attempt + 1}: {problem}", file=sys.stderr, flush=True)
        return rep, msg, rc

    def judge(name: str, result: tuple[dict | None, str, int]) -> tuple[str, str, int] | None:
        """Keep the report as evidence; (status, reason, code) if it stops the run."""
        rep, msg, rc = result
        unrun = unrun_reason(rep) if rep is not None and not mixed_library_reason(rep) else ""
        if unrun:
            # keep what did run as evidence, then record the refusal
            keep(name, rep)
            rep, msg = None, "\n".join(filter(None, [unrun, msg]))  # stderr names the jobs
        if rep is None:
            kept = sorted(p.name for p in out.glob(f"{name}.*report.json.gz"))
            partial = f"\npartial reports kept: {', '.join(kept)}" if kept else ""
            return "BLOCKED", f"{name}: klt sim --backend {args.backend} failed (rc {rc}): {msg}{partial}", 2
        if name == "det":
            reports["det"] = rep
            (out / "det.report.json").write_bytes(json.dumps(rep, indent=1).encode())
        else:
            shards[name] = rep
            keep(name, rep)
        print(f"{name}: {rep['corner_count']} units, status {rep['status']}, "
              f"env.remote={rep['environment'].get('remote')}", flush=True)
        # judged here, so a failed request stops the run before the next is submitted
        problem = report_problem(rep, requests[name])
        if not problem and name == "det":
            problem = failed_controls(rep, matrix, tol)
        return ("INVALID", f"{name} (rc {rc}): {problem}", 1) if problem else None

    # det comes first (a cheap fail-fast); a refused or failed request stops the
    # run before later ones are submitted. Under --parallel-mc the MC requests
    # are all in flight together, so each one's outcome is written as it
    # finishes and the record names every one that failed.
    head = [j for j in jobs if j[0] == "det"] if parallel > 1 else jobs
    for name, req in head:
        stopped = judge(name, submit(name, req))
        if stopped:
            return stop(*stopped)
    tail = jobs[len(head):]
    if tail:
        stops = {}
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            futures = {pool.submit(submit, name, req): name for name, req in tail}
            for future in as_completed(futures):
                name = futures[future]
                stopped = judge(name, future.result())
                if stopped:
                    stops[name] = stopped
                    (out / f"{name}.failure.txt").write_text(stopped[1] + "\n")
        if stops:
            failed = [stops[name] for name, _ in tail if name in stops]
            # INVALID (exit 1) outranks BLOCKED (exit 2): bad data is the stronger finding
            status, _, code = min(failed, key=lambda x: x[2])
            return stop(status, "\n\n".join(reason for _, reason, _ in failed), code)
    if prior_det is not None:
        reports["det"] = prior_det
        (out / "det.report.json").write_text(json.dumps(prior_det, indent=1))
        print(f"det: reused raw report from {args.resume_from.name}")
    mc_reports = [shards[name] for name, _ in jobs if name in shards]  # request order, not finish order
    reports["mc"] = {**mc_reports[0], "corners": [c for r in mc_reports for c in r["corners"]],
                     "corner_count": sum(r["corner_count"] for r in mc_reports)}
    reports["mc"]["environment"] = {**mc_reports[0]["environment"],
                                    "remote": [r["environment"].get("remote") for r in mc_reports]}

    det_pts = pvt.corner_values(reports["det"])
    mc_pts = pvt.corner_values(reports["mc"])

    det = pvt.det_shifts(det_pts, matrix, tol)
    groups = pvt.mc_groups(mc_pts)
    mc_rows = pvt.mc_stats(groups, matrix, tol)
    agg = pvt.mc_rollup(mc_rows)
    quals = pvt.qualification(det, agg, matrix)

    controls = {d["schematic_device"]: d["control_segments"] for d in matrix["devices"]}
    decision = control_decision(quals, controls)
    control_check = decision.message
    divider = []
    for r in det:
        if r["device"] == "R_FB_A" and r["mode"] == "j1" and r["segments"] > 1:
            s = r["worst_shift"]
            divider.append({"segments": r["segments"], "shift": s,
                            "vout_only_a": pvt.divider_vout_error(s, 1),
                            "vout_all": pvt.divider_vout_error(s, 3)})
    comparison = None
    if args.compare_to:
        old = json.loads((args.compare_to / "summary.json").read_text())
        comparison = {"against": args.compare_to.name,
                      "rows": pvt.compare_m2(old["mc_rollup"],
                                             [{"device": k[0], "segments": k[1], **v} for k, v in agg.items() if k[2] == "j1"])}
    envs = {k: v["environment"] for k, v in reports.items()}
    pin = sim_pdk["open_pdks_commit"]
    pdk_worker = {k: worker_pdk(v.get("remote"), pin) for k, v in envs.items()}
    if comparison:
        comparison["pdk"] = (f"PDK reported by this run's workers -- det: {pdk_worker['det']}. MC: {pdk_worker['mc']}. "
                             "A record's `pdk` / `pdk_submitter` provenance names the submitter's install, not the "
                             "workers'.")
    summary.update(
        tolerance=tol_info, devices=[d["schematic_device"] for d in matrix["devices"]], controls=controls,
        det=det, det_points=len(det_pts), mc={"n": mcm["n"], "seed": mcm["seed"], "sigma_ratio_max": mcm["sigma_ratio_max"]},
        mc_points=len(groups), mc_stats=mc_rows,
        mc_rollup=[{"device": k[0], "segments": k[1], "mode": k[2], **v} for k, v in sorted(agg.items()) if k[2] == "j1"],
        mc_detail_tt27=[r for r in mc_rows if r["process"] == "tt_mm" and r["temp"] == "27C" and r["mode"] in ("j1", "noj") and
                        (r["mode"] == "j1" or r["segments"] == 1)],
        comparison=comparison, qualification=quals, control_check=control_check, divider=divider,
        recommendation={d["schematic_device"]: pvt.recommendation(quals, d["schematic_device"]) for d in matrix["devices"]},
        limitations=matrix["limitations_declared_up_front"] + [
            "klt reports resistor mismatch activity as 'not independently verified' for sky130; the nonzero unsplit sigma above is the evidence the draws are live.",
            "Seeds are klt-derived per sample from the base seed; the same seed is reused at every process/temperature point, so cross-corner comparisons share the derivation scheme but not necessarily draw values.",
        ],
        provenance={
            "git_sha": git_sha, "git_dirty_tooling": git_dirty, "klt": klt_ver, "backend": args.backend,
            "ngspice_det": f"{envs['det'].get('engine')} {envs['det'].get('engine_version')}",
            "ngspice_mc": f"{envs['mc'].get('engine')} {envs['mc'].get('engine_version')}",
            "remote_det": envs["det"].get("remote"), "remote_mc": envs["mc"].get("remote"),
            "pdk_submitter": f"sky130A open_pdks {pdk_commit} (pin {pin})",
            "pdk_worker_det": pdk_worker["det"], "pdk_worker_mc": pdk_worker["mc"],
            "models_lib_sha256_det": envs["det"].get("models_lib_sha256"),
            "models_lib_sha256_mc": envs["mc"].get("models_lib_sha256"),
            "joint_source": matrix["tool_pins"]["joint_source_record"],
            "mc_seed": mcm["seed"], "mc_n": mcm["n"], "matrix": args.matrix.name,
        },
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "record.md").write_text(render(summary))
    (args.out_root / "LATEST").write_text(record_id + "\n")
    print((out / "record.md").read_text().split("## Verdict")[-1][:800])
    return decision.exit_code


if __name__ == "__main__":
    sys.exit(main())

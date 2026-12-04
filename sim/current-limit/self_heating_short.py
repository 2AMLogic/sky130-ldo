#!/usr/bin/env python3
"""Coupled electro-thermal held-short campaign: pass-current cycling through a
self-heating short, and VOUT recovery after the fault is removed (issue #909).

Market asks to observe the pass current through heating and cooling with the
short held under conditions that reach shutdown, then verify VOUT recovery
after fault removal (PR #810 EE finding F2 / market finding F2). Neither the
2 ms short of sim/current-limit (imposed device temperature) nor the comparator
staircase of sim/thermal (imposed temperature, 1 mA) couples the dissipation
back into the sensor temperature. This campaign does, on the production DUT:

* ELECTRICAL: the current-limit bench's own fixture (design/ldo_3v3in_1v8out
  via sim/current-limit/testbench/tb_current_limit.sch: M_PASS, TS_CMP,
  M_TSHUT, the VFORCE/RFORCE switchable short, the 36 Ohm rated load), run as
  a staircase of independent `tran ... uic` segments at fixed temperatures
  (ngspice has no time-varying TEMP). Every heating-grid point shares the
  ambient held-short seed. Every cooling-grid point shares the tripped-edge
  seed. Rising and falling bisections use the latest conducting and tripped
  endpoints respectively. Each request names its measured seed. Release
  segments open the forcing branch with EN high to grade the output at 36 Ω.
* THERMAL (sim/bin/_self_heating_short.py): a single-node RC,
  C_th dT/dt = P_pass(T) - (T - Ta)/theta, driven by each segment's measured
  pass dissipation (pass voltage drop x delivered current) and integrated
  along the measured branches. Every thermal parameter is an assembly value
  (theta_JA, ambient: DR-008's illustrative 85 C / 90 C/W reference, and a
  200 C/W small-package assembly that meets (A) but exceeds (B)) or a stated
  ASSUMPTION (heat capacity 0.4 mJ/K for a 1 mm^2 die; the sensor tracks the
  pass device: one temperature). The time axis follows the measured P(T); the
  heat-capacity sensitivity is a pure re-integration.

Routes. `--backend batch` (default) submits each round's points to the Spot
batch fleet through `klt sim --batch-set` and never falls back to local
ngspice; points are append-only records under <record>/points/ and
`--resume <record>` continues an interrupted run. `--backend local` runs the
same loop with local `klt sim` for exactly ONE process corner (host rule).

Usage:
  python3 sim/current-limit/self_heating_short.py [--processes tt,ss,ff,sf,fs] [--tag TAG]
  python3 sim/current-limit/self_heating_short.py --resume sim/current-limit/diagnostics/<record>
  python3 sim/current-limit/self_heating_short.py --backend local --processes ss
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import datetime as dt
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
sys.path.insert(0, str(REPO_ROOT / "sim" / "bin"))
import _self_heating_short as shs  # noqa: E402
import batch_dropout  # noqa: E402
from _batch_backend import spiceinit_lines  # noqa: E402
from _corner_model import XSCHEMRC_FILE, detect_solver_diagnostic  # noqa: E402
from _klt_sim import WorkerPdkStamp, assert_klt_read_the_pinned_pdk, klt_binary  # noqa: E402
from _pdk_env import git_state, load_pin, netlist_body, resolve_pdk, tool_versions  # noqa: E402
from _record_common import write_new_text  # noqa: E402
from _thermal_staircase import THERMAL_EXTRA_MARKERS, THERMAL_PROGRESS_RE  # noqa: E402
from xschem_exprs import eval_xschem_exprs  # noqa: E402

SCHEMATIC = HERE / "testbench" / "tb_current_limit.sch"
DIAG_DIR = HERE / "diagnostics"
# The light-load staircase the fault-state crossings are read against.
STAIRCASE = REPO_ROOT / "sim" / "thermal" / "hysteresis" / "20261105-202028-97cd9a9e-qual-15corner" / "result.json"
PROCESSES = ["tt", "ss", "ff", "sf", "fs"]
CONDITION_KEYS = (
    "VSUP", "RLOAD_OHM", "VOUT_LO", "VOUT_HI", "TA_C", "THETA_REF_C_PER_W", "THETA_TRIP_C_PER_W", "DIE_AREA_MM2",
    "DIE_THICKNESS_UM", "SILICON_VOLUMETRIC_HEAT_J_CM3K", "C_TH_J_PER_K", "TSTEP", "T_SHORT_US", "EN_EDGE_US",
    "SEG_START_US",
    "START_WIN_US", "PRE_WIN_US", "SEG_HOLD_US", "HOLD_WIN_US", "SEG_RELEASE_US", "REC_WIN_US", "SETTLE_DK",
    "GRID_STEP_C", "GRID_TOP_C", "COOL_STEP_C", "COOL_SPAN_C", "BISECT_TOL_C", "RELEASE_TRIPPED_OFFSET_C",
    "RELEASED_COOL_SPAN_C",
    "INTERRUPTION_FRACTION", "REAPPLY_FRACTION",
)
# The klt the campaign submits with. Default: the `klt` on PATH. The fleet runner image
# may sit on an older minor than the host client; klt refuses that skew before simulating
# (batch_runner_version_mismatch), and the sanctioned route is a throwaway pinned client,
# e.g. --klt "uvx --from klayout-tools==0.9.* klt" (host rules; klt sim.md "Runner/client skew").
KLT_CMD: list[str] = []

INPUT_FILES = (
    SCHEMATIC,
    REPO_ROOT / "design" / "ldo_3v3in_1v8out.sch",
    REPO_ROOT / "design" / "ldo_3v3in_1v8out.sym",
    REPO_ROOT / "sim" / "spiceinit",
    REPO_ROOT / "sim" / "bin" / "_self_heating_short.py",
    Path(__file__).resolve(),
)


def klt_cmd(usage: str) -> list[str]:
    return KLT_CMD or [klt_binary(usage)]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def netlist_body_for_coupling(pdk, nl: Path) -> tuple[list[str], int]:
    """Netlist the bench with `klt netlist` (never raw xschem on this host).
    The IC_SEED `.nodeset` card stays in the snapshot; `request_netlist` drops
    it per segment (the seed travels as `options.nodeset`)."""
    nl.mkdir(parents=True, exist_ok=True)
    dest = nl / (SCHEMATIC.stem + ".spice")
    proc = subprocess.run(
        [*klt_cmd("netlist the testbench"), "netlist", str(SCHEMATIC), "-o", str(dest), "--rcfile",
         str(XSCHEMRC_FILE), "--pdk-root", str(pdk.root), "--pdk", pdk.variant],
        capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
    )
    if proc.returncode != 0 or not dest.is_file():
        raise RuntimeError(f"klt netlist failed (rc {proc.returncode})\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}")
    text, n_expr = eval_xschem_exprs("\n".join(netlist_body(dest, eval_exprs=False)) + "\n")
    return shs.instrument_pass_drain(text.splitlines()), n_expr


# ---- point records -----------------------------------------------------------

def point_path(out: Path, proc: str, pid: str) -> Path:
    return out / "points" / f"{proc}__{pid}.json"


def load_points(out: Path) -> dict[tuple[str, str], dict]:
    pts = {}
    for f in sorted((out / "points").glob("*.json")):
        d = json.loads(f.read_text())
        pts[(d["process"], shs.point_id(d["kind"], d["temp_c"], d["mode"]))] = d
    return pts


def chain_of(points: dict, proc: str) -> dict:
    return {pid: p for (pr, pid), p in points.items() if pr == proc}


def validate_processes(procs: list[str]) -> list[str]:
    if not procs:
        raise ValueError("select at least one process corner")
    unknown = sorted(set(procs) - set(PROCESSES))
    if unknown:
        raise ValueError(f"unknown process corner(s) {unknown}")
    return list(dict.fromkeys(procs))


def recorded_campaign(out: Path, requested: list[str] | None, backend: str, points: dict) -> tuple[list[str], str]:
    """Recover the campaign scope and check each retained point before resume or publication."""
    manifest = out / "campaign.json"
    campaign = json.loads(manifest.read_text()) if manifest.is_file() else {}
    procs = campaign.get("processes")
    backends = set()
    if "backend" in campaign:
        if campaign["backend"] not in ("batch", "local"):
            raise ValueError("invalid backend in campaign.json")
        backends.add(campaign["backend"])

    # Only the batch route writes response envelopes. Its first round also
    # preserves every requested start, even when capacity was refused.
    first = out / "responses" / "round01.json"
    if first.is_file():
        envelope = json.loads(first.read_text())
        starts = [Path(r["request"]).stem for r in envelope.get("requests", [])]
        if starts and len(starts) == envelope.get("request_count") and all(s.endswith("_start") for s in starts):
            backends.add("batch")
            if procs is None:
                procs = [s.removesuffix("_start") for s in starts]
    if procs is None:
        raise ValueError("original process selection unavailable in this record; start a new campaign")
    procs = validate_processes(procs)
    if requested is not None and set(validate_processes(requested)) != set(procs):
        raise ValueError(f"requested process corners differ from the recorded selection {procs}")

    for (proc, pid), point in points.items():
        if proc not in procs:
            raise ValueError("record contains points outside its original process selection")
        remote = point.get("remote")
        if not isinstance(remote, dict) or "job_id" not in remote:
            raise ValueError(f"missing backend evidence for {proc}/{pid}")
        job = remote["job_id"]
        if job is None:
            backends.add("local")
        elif isinstance(job, str) and job.strip():
            backends.add("batch")
        else:
            raise ValueError(f"invalid remote job ID for {proc}/{pid}")
    if backends != {backend}:
        observed = ", ".join(sorted(backends)) or "unknown"
        raise ValueError(f"requested backend {backend!r} conflicts with recorded backend evidence ({observed}); "
                         "start a new campaign")
    return procs, backends.pop()


def request_archive(out: Path, backend: str) -> dict[tuple, list[Path]]:
    # Batch request names repeat across bisections and retries. The job ID in
    # the response identifies the actual round. Local requests name one point.
    archives: dict[tuple, list[Path]] = {}
    if backend == "batch":
        for response in (out / "responses").glob("round*.json"):
            for row in json.loads(response.read_text()).get("requests", []):
                path = out / "requests" / response.stem / Path(row["request"]).name
                job_ids = {row.get("job_id"), *(row.get("job_ids") or [])}
                for job_id in job_ids - {None}:
                    archives.setdefault((path.stem, job_id), []).append(path)
    else:
        for path in (out / "requests").glob("round*/*.json"):
            archives.setdefault((path.stem, None), []).append(path)
    return archives


def request_model(pdk) -> dict:
    return {"pdk": pdk.variant, "lib": str(pdk.lib_file.relative_to(pdk.dir))}


def check_retained_points(out: Path, points: dict, body: list[str], nodes: list[str], pdk, pin, backend: str) -> None:
    """Verify each point's electrical inputs and the executed PDK for batch measurements."""
    if not points:
        return
    try:
        archives = request_archive(out, backend)
        model = request_model(pdk)
        init = spiceinit_lines()
        by_request: dict[Path, list[dict]] = {}
        for (proc, pid), point in points.items():
            remote = point["remote"]
            if backend == "batch":
                problem = WorkerPdkStamp(remote).pin_problem(pin["open_pdks_commit"])
                if problem:
                    raise ValueError(f"{proc}/{pid}: {problem}")
            matches = archives.get((point.get("klt_request"), remote["job_id"]), [])
            if len(matches) != 1:
                raise ValueError(f"{proc}/{pid} lacks an unambiguous saved request")
            by_request.setdefault(matches[0], []).append(point)

        for path, group in by_request.items():
            request = json.loads(path.read_text())
            deck = path.with_suffix(".spice")
            kind = group[0]["kind"]
            current_deck = "\n".join(shs.request_netlist(body, kind, shs.VSUP)) + "\n"
            if Path(request["netlist"]).name != deck.name or deck.read_text() != current_deck:
                raise ValueError(f"{deck.name} stimulus differs from the current {kind} deck")
            temps = request["corners"]["temperature_c"]
            for point in group:
                proc = point["process"]
                if point["kind"] != kind or point["temp_c"] not in temps:
                    raise ValueError(f"{path.name} does not cover its retained point")
                rules = None
                if kind != "start":
                    seed = points[proc, point["seed_point"]]["seed"]
                    rules = [shs.nodeset_rule(proc, seed)]
                # The original scratch path, other temperatures in the job and
                # scheduling timeouts do not change this point's simulation.
                expected = shs.build_request(request["netlist"], kind, shs.VSUP, [proc], temps, nodes,
                                             model, init, request["batch"]["capacity_wait_s"], rules,
                                             timeout_s=request["options"]["timeout_s"])
                if request != expected:
                    raise ValueError(f"{path.name} differs from the current {kind} simulation request")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"cannot verify retained measurement: {exc}; start a new campaign") from exc


def append_jsonl(path: Path, obj: dict) -> None:
    with path.open("a") as fh:  # append-only log: lines are never rewritten
        fh.write(json.dumps(obj, sort_keys=True) + "\n")


def worker_pdk_evidence(remote: dict) -> dict:
    """The executed worker's PDK stamp, verbatim from klt's
    `environment.remote.worker_environment` (issue #795)."""
    worker = remote.get("worker_environment")
    worker = worker if isinstance(worker, dict) else {}
    stamp = worker.get("pdk")
    stamp = stamp if isinstance(stamp, dict) else {}
    comparison = worker.get("pdk_stamp_comparison")
    comparison = comparison if isinstance(comparison, dict) else {}
    return {
        "pdk": {"stamp_scope": stamp.get("stamp_scope"), "stamp_text": stamp.get("stamp_text")},
        "pdk_stamp_comparison": {"status": comparison.get("status")},
    }


def log_diagnostic(log_ref, report_dir: Path) -> str | None:
    """The #171 solver-diagnostic gate over a corner's engine log, with the
    staircase's wider net (`THERMAL_EXTRA_MARKERS`) as the fallback."""
    if not (isinstance(log_ref, str) and log_ref):
        return "engine log not retained (artifacts.log absent)"
    lp = Path(log_ref) if Path(log_ref).is_absolute() else report_dir / log_ref
    try:
        raw = lp.read_text(errors="replace")
    except OSError as exc:
        return f"engine log unreadable: {exc}"
    scrubbed = "\n".join(ln for ln in (THERMAL_PROGRESS_RE.sub("", x).rstrip()
                                       for x in raw.replace("\r", "\n").splitlines()) if ln)
    return detect_solver_diagnostic(scrubbed) or next(
        (ln.strip() for ln in scrubbed.splitlines() if any(m in ln for m in THERMAL_EXTRA_MARKERS)), None)


def ingest_report(out: Path, report_dir: Path, report: dict, job: dict, nodes: list[str], pdk, pin,
                  backend: str = "batch") -> tuple[int, list[str]]:
    """Record each successful point of one request; return (n_recorded, [failure strings]).
    A batch report must be one finished, compatible remote job; a local one is the
    single-corner debug route and carries no `environment.remote`."""
    if backend == "batch":
        problem = batch_dropout.remote_completion_problem(report)
        if problem:
            return 0, [f"{job['name']}: {problem}"]
    assert_klt_read_the_pinned_pdk(report, pdk, pin, False, backend=backend)
    remote = (report.get("environment") or {}).get("remote") or {}
    by_t = {float(c["temperature_c"]): c for c in report.get("corners", []) if isinstance(c, dict)}
    n, fails = 0, []
    for temp, seed_id in zip(job["temps"], job["seeds"]):
        pid = shs.point_id(job["kind"], temp, job["mode"])
        if point_path(out, job["proc"], pid).exists():
            n += 1  # append-only: a recorded point is never rewritten
            continue
        rc = by_t.get(float(temp))
        if rc is None:
            fails.append(f"{job['name']} {temp:g}C: corner missing from response")
            continue
        reasons = batch_dropout.corner_diagnostic_problems(rc)
        if rc.get("status") not in ("pass", "fail"):
            reasons.append(f"klt corner status {rc.get('status')!r}")
        vals, vr = shs.extract_values(rc.get("measurements") or [], job["kind"], nodes)
        reasons += vr
        diag = log_diagnostic((rc.get("artifacts") or {}).get("log"), report_dir)
        if diag:
            reasons.append(f"engine diagnostic: {diag}")
        if job["seeds"][0] and rc.get("nodeset") is None:
            reasons.append("seed was dispatched but the corner reports no nodeset")
        if reasons:
            fails.append(f"{job['name']} {temp:g}C: " + "; ".join(reasons))
            continue
        rec = {
            "process": job["proc"], "kind": job["kind"], "temp_c": float(temp), "mode": job["mode"],
            "seed_point": seed_id or None, "seed": shs.seed_from_values(vals, nodes), "values": vals,
            "derived": shs.summarize(job["kind"], vals), "solver_diagnostic": None,
            "klt_request": job["name"], "klt_corner_id": rc.get("corner_id"),
            "remote": {
                **{k: remote.get(k) for k in ("provider", "job_id", "state", "runner_compatibility")},
                "worker_environment": worker_pdk_evidence(remote),
            },
        }
        (out / "points").mkdir(exist_ok=True)
        write_new_text(point_path(out, job["proc"], pid), json.dumps(rec, indent=2) + "\n")
        n += 1
    return n, fails


# ---- the campaign loop -------------------------------------------------------

def plan_round(points: dict, procs: list[str], modes: set[str]) -> list[dict]:
    """Every pending point of every corner, grouped into requests: one request
    per (kind, process, mode, seed) -- one nodeset rule and the temperatures
    that process needs from that seed. A pure function of the recorded points,
    so a resumed run asks for the same requests."""
    jobs: dict[tuple, dict] = {}
    for proc in procs:
        chain = chain_of(points, proc)
        p = shs.plan_chain(chain, shs.TA_C)
        pend = list(p["pending"])
        if not pend:
            pend += shs.release_plan(p["summary"], chain, modes)
            pend += shs.released_cool_plan(chain, modes)
        for kind, temp, mode, seed in pend:
            if (proc, shs.point_id(kind, temp, mode)) in points:
                continue  # already recorded (a resumed run)
            key = (kind, proc, mode, seed)
            job = jobs.setdefault(key, {"name": f"{proc}_{kind}" + (f"_{mode}" if mode else ""),
                                        "kind": kind, "proc": proc, "mode": mode, "seed": seed,
                                        "temps": [], "seeds": []})
            job["temps"].append(temp)
            job["seeds"].append(seed)
    # Two assemblies can release on the same branch from different seeds.
    names = [job["name"] for job in jobs.values()]
    for job in jobs.values():
        if names.count(job["name"]) > 1:
            job["name"] += f"_from_{job['seed']}"
    return [jobs[k] for k in sorted(jobs)]


def write_request(rdir: Path, out: Path, rnd: int, job: dict, body: list[str], nodes: list[str], points: dict,
                  model: dict, init: list[str], args) -> Path:
    name = job["name"]
    nl = rdir / f"{name}.spice"
    nl.write_text("\n".join(shs.request_netlist(body, job["kind"], shs.VSUP)) + "\n")
    rules = None
    if job["seed"]:
        rules = [shs.nodeset_rule(job["proc"], chain_of(points, job["proc"])[job["seed"]]["seed"])]
    req = shs.build_request(nl, job["kind"], shs.VSUP, [job["proc"]], job["temps"], nodes, model, init,
                            args.capacity_wait_s, rules, timeout_s=args.timeout_s)
    rp = rdir / f"{name}.json"
    rp.write_text(json.dumps(req, indent=2) + "\n")
    keep = out / "requests" / f"round{rnd:02d}"
    keep.mkdir(parents=True, exist_ok=True)
    for src in (rp, nl):  # append-only: a name already kept is the same re-requested file
        dest = keep / src.name
        if not dest.exists():
            shutil.copy(src, dest)
        elif _portable(dest) != _portable(src):
            raise SystemExit(f"{dest} exists with other content; evidence is append-only, start a new record")
    return rp


def _portable(path: Path) -> str:
    """A request's text with the scratch directory of one invocation erased, so
    a resumed run's re-request of the same point compares equal to the kept one."""
    text = path.read_text()
    return re.sub(r'"[^"]*?/selfheat-(?:batch|local)-[^/]+/', '"/selfheat-SCRATCH/', text)


def run_batch(args, pdk, pin, git, rec_id: str, out: Path, body: list[str], nodes: list[str], procs: list[str]) -> int:
    (out / "points").mkdir(exist_ok=True)
    work = None
    model = request_model(pdk)
    init = spiceinit_lines()
    klt = klt_cmd("run batch PVT grids")
    modes = {c["mode"] for c in shs.CASES.values()}
    failed_pts: set = set()
    refused = False
    # a resumed run continues the round numbering: every response envelope and
    # request directory is append-only evidence
    previous_rounds = [int(f.stem[5:]) for folder in ("requests", "responses")
                       for f in (out / folder).glob("round*") if f.stem[5:].isdigit()]
    rnd = max(previous_rounds, default=0)
    first_round = rnd + 1
    while True:
        points = load_points(out)
        check_retained_points(out, points, body, nodes, pdk, pin, "batch")
        jobs = [j for j in plan_round(points, procs, modes) if j["temps"]]
        for j in jobs:  # a point that failed this invocation is never retried in-process
            keep = [(t, s) for t, s in zip(j["temps"], j["seeds"])
                    if (j["proc"], shs.point_id(j["kind"], t, j["mode"])) not in failed_pts]
            j["temps"], j["seeds"] = [t for t, _ in keep], [s for _, s in keep]
        jobs = [j for j in jobs if j["temps"]]
        if not jobs:
            break
        rnd += 1
        if args.max_rounds and rnd - first_round >= args.max_rounds:
            print(f"stopping at --max-rounds {args.max_rounds}", file=sys.stderr)
            break
        if work is None:
            work = Path(tempfile.mkdtemp(prefix="selfheat-batch-"))
        rdir = work / f"round{rnd:02d}"
        rdir.mkdir()
        reqs = [(j["name"], write_request(rdir, out, rnd, j, body, nodes, points, model, init, args), j) for j in jobs]
        print(f"[round {rnd}] {len(reqs)} request(s), {sum(len(r[2]['temps']) for r in reqs)} point(s)", flush=True)
        cmd = [*klt, "sim", "--batch-set", *[str(r[1]) for r in reqs], "--max-in-flight", str(args.max_in_flight),
               "--capacity-retries", str(args.capacity_retries), "-o", str(rdir / "out"),
               "--format", "json", "--wait-for-capacity", str(args.capacity_wait_s)]
        env = dict(os.environ, PDK_ROOT=str(pdk.root))
        proc_ = subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        try:
            env_json = json.loads(proc_.stdout)
        except json.JSONDecodeError:
            append_jsonl(out / "failures.jsonl", {"round": rnd, "error": "klt sim --batch-set produced no JSON",
                                                   "rc": proc_.returncode, "stderr": proc_.stderr[-1500:]})
            print(f"klt sim --batch-set failed (rc {proc_.returncode}); NOT falling back to local", file=sys.stderr)
            return 2
        (out / "responses").mkdir(exist_ok=True)
        write_new_text(out / "responses" / f"round{rnd:02d}.json", json.dumps(env_json, indent=1) + "\n")
        by_req = {Path(e["request"]).stem: e for e in env_json.get("requests", [])}
        for name, rp, j in reqs:
            e = by_req.get(name)
            err = (e or {}).get("error")
            code = (err or {}).get("code") if isinstance(err, dict) else None
            if e is None or err or not e.get("report"):
                refused = refused or (code in ("batch_no_capacity", "batch_concurrency_cap"))
                append_jsonl(out / "refusals.jsonl", {"round": rnd, "request": name, "code": code,
                                                      "error": err, "job_ids": (e or {}).get("job_ids")})
                for t in j["temps"]:
                    failed_pts.add((j["proc"], shs.point_id(j["kind"], t, j["mode"])))
                continue
            rpt = Path(e["report"])
            n, fails = ingest_report(out, rpt.parent, json.loads(rpt.read_text()), j, nodes, pdk, pin)
            for t in j["temps"]:
                if not point_path(out, j["proc"], shs.point_id(j["kind"], t, j["mode"])).exists():
                    failed_pts.add((j["proc"], shs.point_id(j["kind"], t, j["mode"])))
            print(f"  {name}: {n}/{len(j['temps'])} recorded", flush=True)
            for f in fails:
                append_jsonl(out / "failures.jsonl", {"round": rnd, "failure": f})
                print(f"  FAIL {f}", file=sys.stderr)
        if refused:
            print("capacity refusal(s) recorded in refusals.jsonl; stopping (no local fallback); "
                  f"re-run with --resume {out}", file=sys.stderr)
            return 3
    if work is not None:
        shutil.rmtree(work, ignore_errors=True)
    return finish(args, pdk, pin, git, rec_id, out, body, nodes, procs)


def run_local(args, pdk, pin, git, rec_id: str, out: Path, body: list[str], nodes: list[str], proc: str) -> int:
    """The same loop through local `klt sim`, for exactly one corner."""
    (out / "points").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="selfheat-local-"))
    model = request_model(pdk)
    init = spiceinit_lines()
    klt = klt_cmd("run one corner locally")
    modes = {c["mode"] for c in shs.CASES.values()}
    rnd = 0
    try:
        while True:
            points = load_points(out)
            jobs = [j for j in plan_round(points, [proc], modes) if j["temps"]]
            if not jobs:
                break
            rnd += 1
            if args.max_rounds and rnd > args.max_rounds:
                print(f"stopping at --max-rounds {args.max_rounds}", file=sys.stderr)
                break
            for j in jobs:
                # one request per temperature so each point record names its own request
                for temp, seed in zip(j["temps"], j["seeds"]):
                    one = {**j, "name": f"{j['name']}_{temp:g}C", "temps": [temp], "seeds": [seed]}
                    rp = write_request(work, out, rnd, one, body, nodes, points, model, init, args)
                    od = work / f"{one['name']}.out"
                    p = subprocess.run([*klt, "sim", str(rp), "--backend", "local", "-o", str(od), "--format", "json"],
                                       capture_output=True, text=True, env=dict(os.environ, PDK_ROOT=str(pdk.root)),
                                       stdin=subprocess.DEVNULL, timeout=None)
                    try:
                        report = json.loads(p.stdout)
                    except json.JSONDecodeError:
                        print(f"{one['name']}: klt sim produced no JSON (rc {p.returncode})\n{p.stderr[-800:]}",
                              file=sys.stderr)
                        return 2
                    n, fails = ingest_report(out, od, report, one, nodes, pdk, pin, backend="local")
                    print(f"  {one['name']}: recorded={n}", flush=True)
                    for f in fails:
                        append_jsonl(out / "failures.jsonl", {"round": rnd, "failure": f})
                        print(f"  FAIL {f}", file=sys.stderr)
                    if fails or n != 1:
                        return finish(args, pdk, pin, git, rec_id, out, body, nodes, [proc])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return finish(args, pdk, pin, git, rec_id, out, body, nodes, [proc])


# ---- result assembly ---------------------------------------------------------

def assemble(points: dict, procs: list[str]) -> dict:
    """Per corner: the electrical summary and, per case, the trace verdict."""
    per_corner: dict = {}
    for proc in procs:
        chain = chain_of(points, proc)
        p = shs.plan_chain(chain, shs.TA_C)
        entry: dict = {"phase": p["phase"]}
        if not p["pending"]:
            s = p["summary"]
            entry["electrical"] = {k: v for k, v in s.items() if k not in ("heat_grid_tripped", "cool_grid_tripped")}
            entry["heat_grid_tripped"] = s["heat_grid_tripped"]
            entry["cool_grid_tripped"] = s.get("cool_grid_tripped", {})
            start = chain[shs.point_id("start", shs.TA_C)]
            entry["cases"] = {}
            for case, c in shs.CASES.items():
                tr = shs.build_trace(s, c, start, recorded_points=chain)
                entry["cases"][case] = {"verdict": tr["verdict"], "events": tr["events"], "trace": tr["samples"]}
        else:
            entry["summary"] = p["summary"]
        released = [p for (pr, _), p in points.items()
                    if pr == proc and p["kind"] == "release" and p["mode"] == "cool"]
        entry["released_cool_recovered_c"] = sorted(p["temp_c"] for p in released
                                                     if p["derived"]["release"]["inside_window"])
        entry["released_cool_held_c"] = sorted(p["temp_c"] for p in released
                                                if not p["derived"]["release"]["inside_window"])
        per_corner[proc] = entry
    return per_corner


def staircase_reference() -> dict:
    """Light-load trip/reset brackets at 3.63 V from the staircase record."""
    if not STAIRCASE.is_file():
        return {}
    d = json.loads(STAIRCASE.read_text())
    out = {}
    for proc in PROCESSES:
        c = (d.get("corners") or {}).get(f"{proc}_3.63V")
        if c:
            out[proc] = {"record": d["record_id"], "t_trip_bracket_c": c["t_trip_rising_c"]["bracket"],
                         "t_reset_bracket_c": c["t_reset_falling_c"]["bracket"]}
    return out


def finish(args, pdk, pin, git, rec_id, out, body, nodes, procs) -> int:
    points = load_points(out)
    procs, backend = recorded_campaign(out, procs, args.backend, points)
    check_retained_points(out, points, body, nodes, pdk, pin, backend)
    per_corner = assemble(points, procs)
    modes = {c["mode"] for c in shs.CASES.values()}
    complete = not plan_round(points, procs, modes)
    result = {
        "record_id": rec_id, "issue": 909, "backend": backend,
        "conditions": {k: getattr(shs, k) for k in CONDITION_KEYS},
        "cases": shs.CASES,
        "processes": procs, "corners": per_corner,
        "light_load_staircase": staircase_reference(),
        "n_points": len(points),
        "jobs": sorted({p["remote"].get("job_id") for p in points.values() if p["remote"].get("job_id")}),
        "worker_pdk": sorted({json.dumps(p["remote"]["worker_environment"], sort_keys=True)
                              for p in points.values() if backend == "batch"}),
        "complete": complete,
        "tools": tool_versions(),
        "pdk": {"variant": pdk.variant, "installed_commit": pdk.installed_commit,
                "pinned_commit": pin["open_pdks_commit"], "lib": str(pdk.lib_file)},
        "repo": git, "command": "python3 sim/current-limit/self_heating_short.py " + " ".join(sys.argv[1:]),
        "inputs": {str(f.relative_to(REPO_ROOT)): sha256_file(f) for f in INPUT_FILES},
        "netlist_sha256": hashlib.sha256(("\n".join(body) + "\n").encode()).hexdigest(),
        "seed_nodes": nodes,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    # Publish the completion marker last. Stage on the same filesystem so a
    # crash leaves either a whole file or a retryable, unmarked directory.
    if complete:
        dest = out
    else:
        incomplete = out / "incomplete"
        incomplete.mkdir(exist_ok=True)
        dest = Path(tempfile.mkdtemp(prefix="attempt-", dir=incomplete))
    with tempfile.TemporaryDirectory(dir=out) as staging:
        stage = Path(staging)
        for proc, corner in per_corner.items():
            for case, cc in corner.get("cases", {}).items():
                (stage / f"trace_{proc}_{case}.csv").write_text(trace_csv(shs.resample(cc["trace"])) + "\n")
        (stage / "record.md").write_text(render_record(result, points))
        marker = stage / "result.json"
        marker.write_text(json.dumps(result, indent=2) + "\n")
        directory = os.open(dest, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            if (dest / "result.json").exists():
                raise FileExistsError(f"{dest} already contains a published result")
            for artifact in sorted(stage.iterdir()):
                if artifact != marker:
                    artifact.replace(dest / artifact.name)
            marker.replace(dest / marker.name)
        finally:
            os.close(directory)
    return 0 if complete else 1


def trace_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["t_s", "en_v", "t_pass_c", "t_sensor_c", "p_pass_w", "i_pass_a", "ts_cmp_v", "vout_v", "fault", "phase"])
    for r in rows:
        w.writerow([f"{r['t_s']:.6e}", f"{r['en_v']:.3f}", f"{r['t_c']:.4f}", f"{r['t_c']:.4f}", f"{r['p_w']:.6e}",
                    f"{r['i_a']:.6e}", f"{r['ts_cmp_v']:.6e}", f"{r['vout_v']:.6e}", r["fault"], r["phase"]])
    return buf.getvalue()


def _f(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


def _version_token(line) -> str:
    """`ngspice-47` from ngspice's three-line `-v` banner (first line kept by
    tool_versions); None when the banner is unreadable."""
    m = re.search(r"ngspice-\d+", line or "")
    return m.group(0) if m else (line or "—")


def render_record(r: dict, points: dict) -> str:
    c = r["conditions"]
    # mm^2 x um -> cm^3 is 1e-2 x 1e-4; J/K -> mJ/K is 1e3
    die_c = c["DIE_AREA_MM2"] * 1e-2 * c["DIE_THICKNESS_UM"] * 1e-4 * c["SILICON_VOLUMETRIC_HEAT_J_CM3K"] * 1e3
    t = {**r["tools"], "ngspice": _version_token(r["tools"].get("ngspice"))}
    L = [
        f"# Record {r['record_id']} — self-heating held short (issue #909)",
        "",
        "- **Experiment**: coupled electro-thermal held-short campaign on the production DUT "
        "(`design/ldo_3v3in_1v8out.sch`) through the current-limit bench's fixture "
        "(`sim/current-limit/testbench/tb_current_limit.sch`): pass-current cycling through heating, "
        "interruption, cooling and reapplication with the short held, and VOUT recovery after the "
        "fault is removed. Evidence for #805 / PR #810 (the DR-008(B) sustained-short estimate). "
        "No spec row is graded or changed here; the released-output window is the ratified Output row.",
        f"- **Backend**: `{r['backend']}` (`klt sim`); {r['n_points']} point record(s) under `points/`",
        f"- **PDK**: {r['pdk']['variant']} @ open_pdks `{r['pdk']['pinned_commit']}` (the sim/pdk.json pin; "
        f"submitter-resolved install `{r['pdk']['installed_commit']}`); models `{r['pdk']['lib']}`",
        (f"- **Executed worker PDK**: {len(r['worker_pdk'])} distinct stamp(s) across the point records "
         "(each point keeps its own `remote.worker_environment`)" if r["backend"] == "batch"
         else "- **Execution**: local ngspice with the pinned PDK."),
        f"- **Tools**: ngspice {t.get('ngspice')} / xschem {t.get('xschem')} (declared baseline {t.get('declared')}); "
        f"{'on baseline' if t.get('on_baseline') else 'DRIFTED (recorded, not gated)'}",
        f"- **Repo state**: `{r['repo']['sha']}` on `{r['repo']['branch']}`"
        f"{' (working tree dirty at run time)' if r['repo']['dirty'] else ''}",
        "- **Inputs (sha256)**: " + ", ".join(f"`{k}` `{v[:16]}…`" for k, v in r["inputs"].items()),
        f"- **Netlist body sha256**: `{r['netlist_sha256']}` ({len(r['seed_nodes'])} seed nodes)",
        f"- **Command**: `{r['command']}`",
        f"- **Complete**: {r['complete']}",
        "",
        "## Conditions stated before grading",
        "",
        "| Quantity | Value | Source |",
        "|---|---|---|",
        f"| Input | {c['VSUP']} V (Vin_max) | ratified Input row |",
        f"| Load after release | {c['RLOAD_OHM']:g} Ω (~50 mA at 1.8 V) | ratified Load row ceiling; the bench's own load |",
        f"| VOUT window | {c['VOUT_LO']}–{c['VOUT_HI']} V throughout {c['REC_WIN_US'][0]/1000:g}–{c['REC_WIN_US'][1]/1000:g} ms "
        "after release (0.5 ms settling dwell first) | ratified Output row |",
        "| Comparator trip | TS_CMP < VIN/2 (window average) | sim/thermal staircase predicate |",
        f"| Current interruption | settled pass current < {c['INTERRUPTION_FRACTION']:.0%} of the untripped clamp current at that temperature | stated |",
        f"| Current reapplication | settled pass current > {c['REAPPLY_FRACTION']:.0%} of it | stated |",
        f"| Ambient | {c['TA_C']:g} °C | ASSUMED: DR-008(B)'s illustrative value; no ambient is ratified |",
        f"| Thermal resistance | {c['THETA_REF_C_PER_W']:g} °C/W (reference) / {c['THETA_TRIP_C_PER_W']:g} °C/W (trip case) "
        "| ASSEMBLY: DR-008(B)'s illustrative value / a small-package value that meets DR-008(A) at 85 °C and exceeds (B) |",
        f"| Heat capacity | {c['C_TH_J_PER_K']*1e3:g} mJ/K; τ = θ·C = {c['THETA_REF_C_PER_W']*c['C_TH_J_PER_K']*1e3:g} ms "
        f"(reference) / {c['THETA_TRIP_C_PER_W']*c['C_TH_J_PER_K']*1e3:g} ms (trip) | ASSUMED: a {c['DIE_AREA_MM2']:g} mm² × "
        f"{c['DIE_THICKNESS_UM']:g} µm silicon die ({c['SILICON_VOLUMETRIC_HEAT_J_CM3K']} J/(cm³·K)) is {die_c:.2f} mJ/K; "
        "a 10× sensitivity is re-integrated |",
        "| Sensor coupling | ONE temperature: the sensor tracks the pass device (isothermal die) | ASSUMED; see limits |",
        f"| Equilibrium identified | within {c['SETTLE_DK']} K of the heat-balance point P(T) = (T−Ta)/θ of the measured curve | stated |",
        f"| Temperature sampling | heating grid {c['GRID_STEP_C']:g} °C steps to {c['GRID_TOP_C']:g} °C, cooling grid "
        f"{c['COOL_STEP_C']:g} °C steps, both crossings bisected to {c['BISECT_TOL_C']:g} °C | stated |",
        "",
        "## Method",
        "",
        "ngspice has no time-varying temperature, so the coupling is a staircase of independent "
        "`tran … uic` segments at fixed temperatures. Each coarse heating point uses the ambient "
        "start seed. Each coarse cooling point uses the same tripped-edge seed. The rising "
        "bisection uses the latest conducting endpoint and the falling bisection uses the latest "
        "tripped endpoint. klt applies the recorded end voltages through `options.nodeset`. "
        "After sampling, Python integrates C_th·dT/dt = P_pass(T) − (T−Ta)/θ. Only pass-device "
        "heat enters this model. A 0 V source between the XM_PASS drain and VOUT measures the "
        "delivered current. Its product with VIN−VOUT is averaged over the settled window "
        "and the resulting power is interpolated between "
        "sampled temperatures. The held-short current, TS_CMP and VOUT follow the measured "
        "values on the same branch. The die temperature is held within a segment (zero-order hold); the "
        "electrical state settles inside each 300 µs segment, more than 100× faster than the "
        "shortest thermal time constant (36 ms). After release the trace carries the release "
        "segment's window dissipation from the release instant (the recovery transient's own "
        "current is not resolved) and the segment's measured VOUT instants. Every trace column "
        "shares the one time axis: EN (low at t = 0, the bench's 100 µs edge, then asserted "
        "throughout the fault and the release), pass and sensor temperature (one node), pass "
        "dissipation and current, the comparator output, VOUT and the fault state. Rows at the "
        "same timestamp show successive states in order, including clamp reapplication immediately "
        "before fault release.",
        "",
        "Per corner: `start` (cold start at Ta, EN edge at 100 µs, the LDO regulating the 36 Ω load with the "
        "fault switch open, the short lands at 1.0 ms and is held), a heating grid under the held short seeded from "
        "that state, bisection of the rising trip, a cooling grid seeded from the tripped edge, "
        "bisection of the falling reset (the current reapplication), then `release` segments "
        "(forcing branch open at t = 0, EN high) at the temperatures the cases call for, plus a "
        "released cooling grid sharing the tripped-release seed, showing where the output comes back once the "
        "fault is gone.",
        "",
    ]
    L += render_results(r, points)
    L += render_limits()
    if "render_commit" in r:
        L += ["", f"The traces were regenerated from the {r['n_points']} recorded points "
              f"with commit `{r['render_commit']}`."]
    L += ["", f"- **Timestamp**: {r['timestamp']}",
          "- Written by `sim/current-limit/self_heating_short.py`. Append-only: never edit this file — "
          "a correction is a new record directory (see sim/README.md).", ""]
    return "\n".join(L)


def render_results(r: dict, points: dict) -> list[str]:
    ll = r.get("light_load_staircase") or {}
    ta = r["conditions"]["TA_C"]
    L = ["## Results", ""]
    for proc, c in r["corners"].items():
        e = c.get("electrical")
        L += [f"### {proc} / {r['conditions']['VSUP']} V", ""]
        if not e:
            L += [f"Electrical campaign phase: **{c['phase']}** — no complete crossing pair recorded.", ""]
            continue
        heat, cool = dict(e["heat_curve"]), dict(e["cool_curve"])
        heat_i = dict(e["heat_current_curve"])
        s = ll.get(proc, {})
        start = points[(proc, shs.point_id("start", ta))]["derived"]
        L.append(f"- Held-short pass current at {ta:g} °C: {1e3*start['i_delivered_a']:.1f} mA "
                 f"({1e3*start['p_pass_w']:.1f} mW).")
        if 125.0 in heat:
            L.append(f"- Conducting branch at 125 °C: {1e3*heat_i[125.0]:.1f} mA ({1e3*heat[125.0]:.1f} mW).")
        for crossing in ("trip", "reset"):
            temp = e[f"t_{crossing}_c"]
            if crossing == "reset" and e["t_trip_c"] is None:
                L.append("- The reset sweep requires a measured trip edge.")
            elif temp is None:
                L.append(f"- Held-short {crossing} is inconclusive over the sampled grid.")
            else:
                L.append(f"- Held-short {crossing}: **{temp:.2f} °C** (bracket {e[f't_{crossing}_bracket_c']}).")
        if e["t_reset_c"] is not None:
            L.append(f"- Hysteresis: {e['t_trip_c']-e['t_reset_c']:.2f} °C.")
        if e["t_trip_c"] is not None and heat_i:
            L.append(f"- Clamp current at the last untripped heating sample was {1e3*heat_i[max(heat_i)]:.1f} mA.")
        if cool:
            L.append(f"- Tripped-state pass dissipation: {1e6*min(cool.values()):.3f}–{1e6*max(cool.values()):.3f} µW.")
        recovered, held = c["released_cool_recovered_c"], c["released_cool_held_c"]
        if recovered:
            L.append(f"- Released cooling grid: VOUT recovered by {max(recovered):g} °C.")
        if held:
            L.append(f"- Released cooling grid: VOUT remained outside the window down to {min(held):g} °C.")
        L += [
            f"- Light-load staircase (≈1 mA, imposed temperature; record {s.get('record', '—')}) at this corner: "
            f"trip bracket {s.get('t_trip_bracket_c', '—')} °C, reset bracket {s.get('t_reset_bracket_c', '—')} °C",
            "",
            "| Case | θ_JA (°C/W) | C_th | Outcome | Peak / valley (°C) | Period (s) | Release | VOUT after release |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for case, cc in c["cases"].items():
            v, cas = cc["verdict"], r["cases"][case]
            rel = v.get("release") or {}
            outcome = v["outcome"]
            pv = (f"{v['peak_t_c']:.2f} / {_f(v.get('valley_t_c'), 2)}" if v.get("tripped") else f"{v['peak_t_c']:.2f} / —")
            L.append(f"| {case} | {cas['theta_c_per_w']:g} | {cas['cth_j_per_k']*1e3:g} mJ/K | {outcome} | {pv} | "
                     f"{_f(v.get('period_s'), 4)} | {_f(rel.get('t_c'), 2)} °C ({rel.get('mode', '—')}) | "
                     + ("**PASS** " if rel.get("inside_window") else ("**FAIL** " if rel else "— "))
                     + (f"{rel['vout_min_v']:.4f}–{rel['vout_max_v']:.4f} V" if rel else "") + " |")
        L += ["", "Event sequence per case (common time axis; traces in `trace_<proc>_<case>.csv`):", ""]
        for case, cc in c["cases"].items():
            ev = [f"{x['event']} @ {x['t_s']*1e3:.2f} ms" + (f" / {x['t_c']:.1f} °C" if "t_c" in x else "")
                  + (f" (cycle {x['cycle']})" if "cycle" in x else "") for x in cc["events"]]
            L.append(f"- `{case}`: " + " → ".join(ev))
        L.append("")
    return L


def render_limits() -> list[str]:
    return [
        "## Limits and what is still needed",
        "",
        "- **Model extrapolation above 125 °C.** Every sampled temperature above DR-004's characterized "
        "125 °C axis — most of each trajectory — runs the pinned BSIM models in extrapolation, the "
        "same caveat the thermal staircase records carry. The fault-state trip and reset "
        "temperatures and the clamp dissipation above 125 °C are not confirmed against silicon.",
        "- **Heat capacity and sensor coupling are assumptions.** The time axis scales linearly with "
        "the assumed 0.4 mJ/K (the 10× case shows it); whether the die trips at all depends only on "
        "θ_JA, Ta and the measured P(T). The single-temperature model has the sensor track the pass "
        "device; a sensor that runs cooler than the pass device trips later, at a higher pass "
        "temperature, so each peak pass temperature here is a lower bound.",
        "- **Pre-fault state.** The LDO regulates the 36 Ω load itself before the short (the fault "
        "switch is open, 1 TΩ), so XM_PASS delivers the load current at the fault edge, and the "
        "die is taken to be at the ambient when the short lands (first-trip times start from "
        "Ta, not from a load-heated die). A die pre-heated by the rated-load dissipation would start about 8 K "
        "warmer at 90 °C/W.",
        "- **Zero-order hold.** The die temperature is constant within each segment; the electrical "
        "state is settled before it is read (span witnesses in every point record).",
        "- **Measured high-temperature device and assembly data still needed** to bound the fault "
        "temperature and the restart margin: (1) the pass-device current–temperature characteristic "
        "under the clamp from 125 °C to the trip region on real silicon — the DR-008(B) extrapolation "
        "and this campaign both extend the BSIM models there; (2) the thermal-shutdown trip and reset "
        "temperatures under current limiting, with local comparator offset samples (paired "
        "trip/reset differences); (3) the assembly's transient thermal impedance (θ_JA(t), the "
        "die/package time constant) and the pass-to-sensor thermal coupling of the real die; (4) the "
        "output recovery time after a thermal trip at the rated load over temperature.",
        "- **Links**: #805 and PR #810 (DR-008 sustained-short estimate: ≈148.24 °C predicted at "
        "85 °C / 90 °C/W from the November ss/3.63 V short-current record), #908 (the "
        "imposed-temperature output-restart campaign), the light-load staircase record "
        "`sim/thermal/hysteresis/20261105-202028-97cd9a9e-qual-15corner` quoted above, and the "
        "2 ms imposed-temperature short `sim/current-limit/records/20261122-220637-f1d875fa`.",
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=("batch", "local"), default="batch")
    ap.add_argument("--processes", help="comma list; defaults to the recorded corners on resume, all five for a new run")
    ap.add_argument("--resume", type=Path, default=None, help="existing record dir to continue (batch)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--max-in-flight", type=int, default=4)
    ap.add_argument("--capacity-retries", type=int, default=2)
    ap.add_argument("--capacity-wait-s", type=int, default=600, help="--wait-for-capacity on every batch submit")
    ap.add_argument("--timeout-s", type=int, default=900)
    ap.add_argument("--max-rounds", type=int, default=0, help="stop after N rounds (0 = no cap); development only")
    ap.add_argument("--klt", default="", help='klt command to netlist and submit with, e.g. "uvx --from klayout-tools==0.9.* klt"')
    args = ap.parse_args()
    global KLT_CMD
    KLT_CMD = shlex.split(args.klt) if args.klt else []
    requested = None
    if args.processes is not None:
        requested = [p.strip() for p in args.processes.split(",") if p.strip()]
    try:
        if args.resume:
            if (args.resume / "result.json").exists():
                ap.error(f"{args.resume} is already complete; evidence is append-only, start a new record")
            procs, _ = recorded_campaign(args.resume, requested, args.backend, load_points(args.resume))
        else:
            procs = validate_processes(PROCESSES if requested is None else requested)
    except ValueError as exc:
        ap.error(str(exc))
    if args.backend == "local" and len(procs) != 1:
        raise SystemExit("--backend local is for exactly one corner (--processes ss); grids go to the batch fleet")
    if args.resume and args.backend != "batch":
        raise SystemExit("--resume applies to the batch route")

    pin = load_pin()
    pdk = resolve_pdk(pin)
    git = git_state()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    rec_id = f"{stamp}-{git['sha']}-self-heating-short" + (f"-{args.tag}" if args.tag else "")
    if args.resume:
        out = args.resume
        rec_id = out.name
    else:
        out = args.out or (DIAG_DIR / rec_id)
        out.mkdir(parents=True, exist_ok=False)  # append-only: never reuse a record directory
        write_new_text(out / "campaign.json", json.dumps({"processes": procs, "backend": args.backend}, indent=2) + "\n")

    with tempfile.TemporaryDirectory(prefix="selfheat-nl-") as nl:
        body, _ = netlist_body_for_coupling(pdk, Path(nl))
        if args.resume:
            if (out / "netlist.spice").read_text() != "\n".join(body) + "\n":
                raise SystemExit("netlist differs from the record being resumed; start a new record")
        else:
            (out / "netlist.spice").write_text("\n".join(body) + "\n")
    nodes = shs.seed_nodes(body)
    try:
        if args.backend == "batch":
            return run_batch(args, pdk, pin, git, rec_id, out, body, nodes, procs)
        return run_local(args, pdk, pin, git, rec_id, out, body, nodes, procs[0])
    except ValueError as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())

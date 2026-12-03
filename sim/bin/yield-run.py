#!/usr/bin/env python3
"""Yield/statistical-capability runner for sky130-ldo, via `klt yield`
(issue #203).

`klt yield` is a *derived* analysis of an already-committed `klt sim --format json`
Monte Carlo response (`sim/<experiment>/klt-responses/<source-record-id>.json`):
it runs **no** simulation and touches **no** PDK. This run's tool version and host
cover only the yield arithmetic; simulation provenance is quoted from the source
campaign's record.

Usage
-----
    sim/bin/yield-run.py \\
        sim/mc-output-accuracy/klt-responses/20260925-131502-808cece.json

Limits and yield target
-----------------------
`klt yield` applies an explicit spec-limits document (which wins over any limits
on the samples). By default this runner derives it from the experiment's
`experiment.json` (`mc_measurements[].limits`, the single ratified source -- see
`CLAUDE.md`, "The spec is a gate"); `--limits <file>` overrides it. Derived
limits omit `target_yield` because `spec/target-spec.md` ratifies no yield/sigma
target, so `klt yield` reports `status: "reported"`. A `status: "fail"` payload
(when an explicit `target_yield` is not supported) is recorded verbatim, not
suppressed.

Inputs, outputs, and hashing
----------------------------
Each run reads a committed `sim/<experiment>/klt-responses/<source-record-id>.json`
and mints a new `<yield-record-id>` (append-only; existing records are never
edited or deleted). Its outputs -- the limits document, `klt yield` report,
record JSON and, with `--negative-control`, the derived sample-set document --
are staged and stored via `klt artifact put` under `sim/<experiment>/...`, not
committed in the experiment checkout. Only `sim/<experiment>/records/<yield-record-id>.md`
and `manifests/artifacts/<experiment>-<yield-record-id>.manifest.json` are
committed; follow the Markdown summary's `artifact manifest` path to retrieve
the exact limits or any other object a run minted (convention: `sim/README.md`,
"Evidence bytes go to the artifact store", issue #436).

In nominal mode, `klt yield` runs against the staged limits copy from inside
`klt-responses/`, so its `samples` field names the source response by bare
filename -- the committed file `klt signoff` resolves report-relative and hashes
(docs/cli/signoff.md, "`klt yield` evidence and content hashing").

Negative control (`--negative-control`, issue #211)
---------------------------------------------------
`--negative-control sim/<experiment>/klt-responses/<control-record-id>.json`
pairs the nominal campaign with a seeded, known-bad variant's committed response
(`mc-run.py`, defect declared in its `experiment.json` `netlist_patch`) so
`klt yield` checks for a statistically distinguishable drop in yield
(docs/cli/yield.md, "Negative control"). Because `klt sim` cannot attach a
`negative_control` block to its own response (2AMLogic/klayout-tools#2563) and
committed responses are append-only, this runner extracts both campaigns'
samples (`extract_sim_report_samples`, cross-checked against direct analysis of
the nominal response) into a derived sample-set document listed in the yield
run's artifact manifest and runs `klt yield` against that. Because `klt signoff`
hashes the artifact `samples` names, with `--negative-control` the hashed input
is that derived sample-set document rather than the nominal campaign response;
the record states which is which and pins both.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The repo's one content-digest contract (issue #589). APPENDED, never
# inserted ahead of sim/bin: layout/bin is a sibling tree of hyphenless helper
# modules, and keeping it behind sim/bin means none of them can shadow this
# tree's (its former `_record_common` is `_layout_record_common`, #829).
sys.path.append(str(Path(__file__).resolve().parents[2] / "layout" / "bin"))

from _corner_model import HarnessError, REPO_ROOT  # noqa: E402
from _digest import sha256_file_prefixed  # noqa: E402
from _klt_sim import klt_binary as _shared_klt_binary  # noqa: E402
from _record_common import (  # noqa: E402
    copy_new,
    git,
    reserve_record_id,
    write_new_text,
)
from _yield_negative_control import (  # noqa: E402, F401  (re-exported: yield_run.<name> is a public surface)
    build_sample_set,
    campaign_summary,
    cross_check_nominal as _cross_check_nominal,
    extract_sim_report_samples,
    negative_control_description,
    prepare_negative_control,
)
from _yield_report import render_record  # noqa: E402

import _evidence_store  # noqa: E402


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------


def klt_binary() -> str:
    return _shared_klt_binary("run a yield analysis", error_cls=HarnessError)


def klt_version(exe: str) -> str:
    try:
        out = subprocess.run(
            [exe, "--version"], capture_output=True, text=True, timeout=60, check=True
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""
    # `klt --version` prints "klt <version>"; keep just the version so callers
    # can label it themselves without doubling the program name.
    parts = out.split()
    return parts[-1] if parts else ""


def native_extension_version(exe: str) -> str:
    """Version of `klt_yield_native`, the Rust extension that does the
    statistics, as installed in the interpreter that runs `klt`.

    `klt yield` refuses to run without it and it is not published as a wheel
    (it needs a repo checkout plus a Rust toolchain -- see
    docs/cli/yield.md#building-the-native-extension), so which build is
    installed is real provenance for the numbers below, and it appears in no
    field of the report itself. Resolved generically: a console script's
    first line is a `#!<interpreter>` shebang, so ask that interpreter. Any
    failure returns "" rather than raising -- this is provenance decoration,
    not a precondition.
    """
    try:
        first = Path(exe).read_text(errors="replace").splitlines()[0]
    except (OSError, IndexError):
        return ""
    if not first.startswith("#!"):
        return ""
    interpreter = first[2:].strip().split()[0]
    try:
        return subprocess.run(
            [
                interpreter,
                "-c",
                "import importlib.metadata as m; print(m.version('klt-yield-native'))",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


# --------------------------------------------------------------------------
# input resolution
# --------------------------------------------------------------------------


def resolve_samples(path: Path) -> tuple[Path, Path, str]:
    """(experiment dir, resolved samples path, source record id).

    The samples document must be an experiment's own committed
    `klt-responses/<source-record-id>.json`: that is what makes this analysis
    citable evidence about *this* repo's campaign rather than about a file
    someone had lying around.
    """
    samples = path.resolve()
    if not samples.is_file():
        raise HarnessError(f"samples document not found: {samples}")
    if samples.parent.name != "klt-responses":
        raise HarnessError(
            f"{samples} is not under a `klt-responses/` directory -- this runner "
            "analyses an experiment's own committed klt sim response (see the "
            "module docstring)"
        )
    exp_dir = samples.parent.parent
    if not (exp_dir / "experiment.json").is_file():
        raise HarnessError(f"no experiment.json in {exp_dir}")
    return exp_dir, samples, samples.stem


# --------------------------------------------------------------------------
# negative control: sample extraction + derived sample-set document (#211)
# --------------------------------------------------------------------------


def cross_check_nominal(
    report: dict,
    nominal_response: Path,
    exp_dir: Path,
    source_record_id: str,
    exe: str,
    responses_dir: Path,
    limits_rel: str,
    args: argparse.Namespace,
) -> dict:
    """Assert the derived sample-set document's nominal leg is faithful.

    Delegates to `_yield_negative_control.cross_check_nominal`, binding this
    module's `run_klt_yield` so callers and tests patching `yield_run.subprocess`
    keep working unchanged.
    """
    return _cross_check_nominal(
        report,
        nominal_response,
        exp_dir,
        source_record_id,
        exe,
        responses_dir,
        limits_rel,
        args,
        run_klt_yield_fn=run_klt_yield,
    )


def derive_limits(exp: dict, args: argparse.Namespace) -> dict:
    """Build the `klt yield` spec-limits document from `experiment.json`.

    Single-sourced from `mc_measurements[].limits` -- the same block
    `mc-run.py` puts into the `klt sim` request, so the yield analysis is held
    to exactly the window the campaign was requested against. `target_yield`
    is never synthesised: this repo's spec ratifies none, and a limits file is
    not a place to invent one.
    """
    measurements: dict[str, dict] = {}
    for m in exp.get("mc_measurements") or []:
        limits = {
            k: v
            for k, v in (m.get("limits") or {}).items()
            if k in ("min", "max", "exclusive_min", "exclusive_max") and v is not None
        }
        if not ({"min", "max"} & set(limits)):
            continue
        measurements[m["name"]] = limits
    if not measurements:
        raise HarnessError(
            "experiment.json declares no mc_measurements[].limits with a min or "
            "max, so no spec-limits document can be derived -- pass --limits "
            "explicitly"
        )
    doc: dict = {
        "comment": [
            "Spec-limits document for `klt yield`, derived by sim/bin/yield-run.py",
            "from this experiment's own experiment.json (mc_measurements[].limits) --",
            "the same ratified window the klt sim campaign was requested against.",
            "",
            "No `target_yield` is declared: spec/target-spec.md ratifies no yield or",
            "sigma target for this block, and a ratified row that carries no number",
            "is left open rather than invented (CLAUDE.md, 'The spec is a gate').",
            "`klt yield` therefore reports rather than grades the estimates -- see",
            "the record this file was minted alongside.",
        ],
        "measurements": measurements,
    }
    if args.confidence is not None:
        doc["confidence"] = args.confidence
    if args.target_ci_halfwidth is not None:
        doc["target_ci_halfwidth"] = args.target_ci_halfwidth
    if args.min_samples is not None:
        doc["min_samples"] = args.min_samples
    return doc


def load_source_record(exp_dir: Path, source_record_id: str) -> dict:
    record = exp_dir / "records" / f"{source_record_id}.json"
    if not record.is_file():
        raise HarnessError(
            f"no summary record for the source campaign at {record} -- a yield "
            "analysis cites the campaign's record, not just its raw response"
        )
    return json.loads(record.read_text())


# --------------------------------------------------------------------------
# the run
# --------------------------------------------------------------------------


def run_klt_yield(
    exe: str,
    responses_dir: Path,
    samples_name: str,
    limits_rel: str,
    args: argparse.Namespace,
) -> tuple[list[str], str, dict, int]:
    """Invoke `klt yield` from inside `klt-responses/`.

    Returns (command, raw stdout, parsed payload, exit code). The cwd matters: the
    report records `samples` exactly as invoked, and `klt signoff` resolves
    that path relative to the report's own directory first.
    """
    cmd = [exe, "yield", samples_name, "--limits", limits_rel]
    if args.confidence is not None:
        cmd += ["--confidence", str(args.confidence)]
    if args.target_ci_halfwidth is not None:
        cmd += ["--target-ci-halfwidth", str(args.target_ci_halfwidth)]
    if args.min_samples is not None:
        cmd += ["--min-samples", str(args.min_samples)]
    for name in args.measurement:
        cmd += ["--measurement", name]
    cmd += ["--format", "json"]

    proc = subprocess.run(
        cmd, cwd=str(responses_dir), capture_output=True, text=True, timeout=None
    )
    if not proc.stdout.strip():
        raise HarnessError(
            "klt yield produced no stdout\n"
            f"  cmd: {' '.join(cmd)}\n"
            f"  cwd: {responses_dir}\n"
            f"  rc: {proc.returncode}\n"
            f"  stderr: {proc.stderr.strip()}"
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise HarnessError(
            f"klt yield produced non-JSON stdout ({exc})\n  stdout: {proc.stdout[:2000]}"
        ) from exc
    if "error" in payload:
        raise HarnessError(
            "klt yield refused to run: "
            f"{payload['error'].get('message', json.dumps(payload['error']))}"
        )
    return cmd, proc.stdout, payload, proc.returncode


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="yield-run.py",
        description=(
            "Mint a `klt yield` evidence record over an existing, committed "
            "`klt sim` Monte Carlo response (no simulation is run)."
        ),
    )
    p.add_argument("samples", help="path to sim/<experiment>/klt-responses/<source-record-id>.json")
    p.add_argument(
        "--limits",
        default="",
        help=(
            "path to an explicit `klt yield` spec-limits document (default: "
            "derive from experiment.json's mc_measurements[].limits); the "
            "limits used are listed in the yield run's artifact manifest"
        ),
    )
    p.add_argument("--confidence", type=float, default=None, help="klt yield --confidence")
    p.add_argument(
        "--target-ci-halfwidth", type=float, default=None, help="klt yield --target-ci-halfwidth"
    )
    p.add_argument("--min-samples", type=int, default=None, help="klt yield --min-samples")
    p.add_argument(
        "--measurement",
        action="append",
        default=[],
        help="restrict to this measurement (repeatable)",
    )
    p.add_argument(
        "--negative-control",
        default="",
        help=(
            "path to a seeded, known-bad campaign's committed "
            "sim/<experiment>/klt-responses/<control-record-id>.json "
            "(docs/cli/yield.md#negative-control); switches the analysed input "
            "to a derived sample-set document listed in the yield run's "
            "artifact manifest (see the module docstring)"
        ),
    )
    p.add_argument(
        "--negative-control-description",
        default="",
        help=(
            "override the `negative_control.description` echoed into the report. "
            "Default: built from the degraded campaign's own experiment.json "
            "`netlist_patch` and record, so it cannot drift from the defect that ran"
        ),
    )
    p.add_argument("--record-id", default="", help="override the minted record id (testing)")
    p.add_argument("--supersedes", default="", help="record id this run supersedes")
    p.add_argument("--author", default="", help="record author (default: git user.email)")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        exp_dir, samples, source_record_id = resolve_samples(Path(args.samples))
        exp = json.loads((exp_dir / "experiment.json").read_text())
        source_record = load_source_record(exp_dir, source_record_id)

        if args.limits:
            limits_src: Path | None = Path(args.limits).resolve()
            if not limits_src.is_file():
                raise HarnessError(f"--limits document not found: {limits_src}")
            limits_doc = json.loads(limits_src.read_text())
        else:
            limits_src = None
            limits_doc = derive_limits(exp, args)

        now = datetime.now(timezone.utc)
        sha = git(REPO_ROOT, "rev-parse", "--short", "HEAD") or "unknown"
        record_id = args.record_id or f"{now.strftime('%Y%m%d-%H%M%S')}-{sha}"

        # Source responses are read from the committed responses dir; this
        # run's own outputs are staged and stored in the artifact store, never
        # committed (issue #436). Fail closed before any work.
        try:
            store = _evidence_store.EvidenceRun(
                REPO_ROOT, exp_dir.name, record_id, _evidence_store.preflight()
            )
        except _evidence_store.EvidenceStoreError as err:
            raise HarnessError(str(err)) from err
        responses_dir = exp_dir / "klt-responses"
        records_dir = exp_dir / "records"
        limits_path = store.stage / "klt-requests" / f"{record_id}.yield-limits.json"
        report_path = store.stage / "klt-responses" / f"{record_id}.yield.json"
        record_json = store.stage / "records" / f"{record_id}.json"
        record_md = records_dir / f"{record_id}.md"
        sample_set_path = store.stage / "klt-responses" / f"{record_id}.samples.json"
        lab = lambda p: store.uri_label(Path(p).relative_to(store.stage).as_posix())  # noqa: E731
        # Atomic claim before any evidence is written (issue #310).
        reserve_record_id(REPO_ROOT / "sim" / "build", exp_dir.name, record_id, HarnessError)
        for path in (record_md, store.manifest_path):
            if path.exists():
                raise HarnessError(
                    f"{path} already exists -- sim/ evidence is append-only; a "
                    "re-run mints a new record id (see sim/README.md)"
                )

        limits_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        record_json.parent.mkdir(parents=True, exist_ok=True)
        if limits_src is not None:
            copy_new(limits_src, limits_path)
        else:
            with limits_path.open("x") as fh:
                json.dump(limits_doc, fh, indent=2)
                fh.write("\n")

        rel = lambda p: str(Path(p).resolve().relative_to(REPO_ROOT))  # noqa: E731

        # ---------------------------------------------------------------
        # negative control (#211): bring the known-bad variant's own samples
        # alongside the nominal's in a derived sample-set document (stored,
        # not committed), because `klt sim` cannot express one on its own
        # response.
        # ---------------------------------------------------------------
        negative_control = None
        analysed_name = samples.name
        if args.negative_control:
            negative_control, sample_set = prepare_negative_control(
                Path(args.negative_control),
                exp_dir=exp_dir,
                samples=samples,
                source_record_id=source_record_id,
                limits_doc=limits_doc,
                description_override=args.negative_control_description,
                rel=rel,
                resolve_samples_fn=resolve_samples,
                load_source_record_fn=load_source_record,
            )
            with sample_set_path.open("w") as fh:
                json.dump(sample_set, fh, indent=2)
                fh.write("\n")
            analysed_name = str(sample_set_path)

        exe = klt_binary()
        limits_rel = str(limits_path)
        cmd, raw_stdout, report, exit_code = run_klt_yield(
            exe, responses_dir, analysed_name, limits_rel, args
        )
        write_new_text(report_path, raw_stdout if raw_stdout.endswith("\n") else raw_stdout + "\n")

        if negative_control is not None:
            negative_control["nominal_statistics_cross_check"] = cross_check_nominal(
                report, samples, exp_dir, source_record_id, exe, responses_dir, limits_rel, args
            )

        klt_ver = klt_version(exe)
        native_ver = native_extension_version(exe)
        record = {
            "record_id": record_id,
            "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "author": args.author or git(REPO_ROOT, "config", "user.email") or "unknown",
            "supersedes": args.supersedes,
            "evidence_kind": "yield",
            "evidence_kind_note": (
                "a derived analysis of an already-committed klt sim Monte Carlo "
                "response; no simulation, no PDK access, no new samples"
            ),
            "experiment": {
                "slug": exp["slug"],
                "title": exp["title"],
                "claim": exp["claim"],
                "provenance": exp.get("provenance", ""),
                "provenance_source": exp.get("provenance_source", ""),
            },
            "source_campaign": campaign_summary(
                exp_dir, samples, source_record_id, source_record, rel
            ),
            "negative_control": negative_control,
            "analysed_document": {
                "file": lab(sample_set_path) if negative_control else rel(samples),
                "sha256": sha256_file_prefixed(sample_set_path if negative_control else samples),
                "kind": "derived sample-set document" if negative_control else "klt sim response",
                "note": (
                    (
                        "This is the artifact `klt yield`'s own `samples` field names, "
                        "and therefore the artifact `klt signoff` hashes for a citation "
                        "of the report beside it (docs/cli/signoff.md, '`klt yield` "
                        "evidence and content hashing'). It is a document this runner "
                        "derived -- the nominal campaign's own per-sample values plus "
                        "the negative control's -- because `klt sim` cannot express a "
                        "negative_control on its own response "
                        "(2AMLogic/klayout-tools#2563). The nominal campaign response "
                        "it was built from is pinned under `source_campaign` and its "
                        "statistics are cross-checked against a direct analysis of it. "
                        "This document is stored, not committed: its sha256 is in this "
                        "yield run's artifact manifest (the `artifact manifest` path)."
                    )
                    if negative_control
                    else (
                        "The nominal campaign response, analysed directly -- the "
                        "artifact `klt signoff` hashes for a citation of the report "
                        "beside it."
                    )
                ),
            },
            "limits": {
                "file": lab(limits_path),
                "origin": (
                    f"explicit --limits document ({limits_src})"
                    if limits_src is not None
                    else "derived from experiment.json's mc_measurements[].limits"
                ),
                "document": limits_doc,
                "note": (
                    "The spec-limits document wins over whatever limits the samples "
                    "document carried (docs/cli/yield.md), so it is the explicit "
                    "statement of what this analysis holds the design to. No "
                    "target_yield is declared -- spec/target-spec.md ratifies none "
                    "for this block -- so klt yield reports the estimates rather "
                    "than grading them."
                ),
            },
            "command": [
                Path(cmd[0]).name,
                *[
                    lab(a) if a.startswith(str(store.stage)) else a
                    for a in cmd[1:]
                ],
            ],
            "command_cwd": rel(responses_dir),
            "exit_code": exit_code,
            "klt_version": klt_ver,
            "klt_yield_native_version": native_ver,
            "tools": {
                "klt": klt_ver,
                "klt_yield_native": native_ver,
                "python": platform.python_version(),
                "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
            },
            "git": {
                "sha": sha,
                "branch": git(REPO_ROOT, "rev-parse", "--abbrev-ref", "HEAD"),
                "dirty": bool(git(REPO_ROOT, "status", "--porcelain")),
            },
            "klt_yield_report": report,
            "overall_status": report.get("status"),
            "links": {},
        }
        record["tools_line"] = "; ".join(
            filter(
                None,
                [
                    f"klt {record['klt_version']}" if record["klt_version"] else "",
                    (
                        f"klt_yield_native {record['klt_yield_native_version']}"
                        if record["klt_yield_native_version"]
                        else "klt_yield_native (version not resolvable)"
                    ),
                    record["tools"]["platform"],
                    f"python {record['tools']['python']}",
                ],
            )
        )
        record["links"] = {
            "klt yield report (raw)": lab(report_path),
            "klt yield spec-limits": lab(limits_path),
            "source klt sim response (samples)": rel(samples),
            "source campaign record": rel(exp_dir / "records" / f"{source_record_id}.md"),
            "machine-readable record": lab(record_json),
            "artifact manifest": store.manifest_rel(),
            "experiment manifest": rel(exp_dir / "experiment.json"),
        }
        if negative_control is not None:
            record["links"]["analysed sample-set document (what klt signoff hashes)"] = lab(
                sample_set_path
            )
            record["links"]["negative-control campaign record"] = negative_control["record"]
            record["links"]["negative-control klt sim response"] = negative_control["response"]
            record["links"]["negative-control experiment manifest"] = negative_control[
                "experiment_manifest"
            ]

        with record_json.open("x") as fh:
            json.dump(record, fh, indent=2, sort_keys=True)
            fh.write("\n")
        try:
            entries = store.commit()
        except _evidence_store.EvidenceStoreError as err:
            raise HarnessError(f"evidence not stored, nothing committed: {err}") from err
        records_dir.mkdir(parents=True, exist_ok=True)
        summary = _evidence_store.render_summary(entries, store.manifest_rel())
        write_new_text(record_md, render_record(record) + "\n\n" + "\n".join(summary) + "\n")

        print(f"stored {len(entries)} object(s); manifest {store.manifest_rel()}")
        print(f"wrote {rel(record_md)}")
        print(f"klt yield status: {report.get('status')}")
        for m in report.get("measurements") or []:
            nc = m.get("negative_control")
            if nc:
                print(f"negative control ({m['name']}): {nc.get('verdict')}")
        return 0
    except HarnessError as exc:
        print(f"yield-run.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

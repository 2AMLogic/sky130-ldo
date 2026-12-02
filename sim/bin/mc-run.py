#!/usr/bin/env python3
"""Monte Carlo (mismatch) runner for sky130-ldo, via `klt sim`'s native
`request.monte_carlo` support.

Netlists an xschem testbench (same convention as `corner-run.py`), wraps it
into a `klt sim` request that selects sky130A's per-instance mismatch
section (`tt_mm` -- see docs/cli/sim.md "Corner axes" in
2AMLogic/klayout-tools), re-runs it `--n` times with a fresh seeded
per-instance AGAUSS draw each time, and writes an append-only evidence
record under sim/<experiment-slug>/, in the same record-format family as
corner-run.py's PVT records (see sim/README.md).

Why `klt sim` instead of a bespoke MC loop (issue #19's Addendum, "two real
implementation options"): `klt sim`'s `monte_carlo` field already implements
a documented, reproducible seed contract (SHA-256-derived per-sample seeds,
never Python's salted `hash()`), per-measurement statistics (mean/stddev/
quantiles/sigma-window), and a per-family mismatch-activity report that
verifies which device families actually got per-instance variation instead
of assuming it -- reimplementing that in `corner-run.py` would duplicate
already-tested upstream machinery for no benefit. `corner-run.py` itself is
untouched; this is a separate script layered on top of the same PDK/git/
netlisting plumbing, imported directly.

Usage
-----
    sim/bin/mc-run.py sim/mc-output-accuracy --n 200 --seed 20260817

The runner never edits or deletes an existing record: it refuses to start if
the record id it would mint already exists on disk. Unlike corner-run.py's
per-corner .log evidence, an MC run's raw klt sim request/response JSON
*is* the append-only evidence (it fully pins reproducibility via the seed
contract) -- per-sample ngspice logs are not kept by default (`--keep-logs`
opts in), to avoid committing hundreds of near-duplicate log files for one
run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _klt_sim import (
    assert_klt_read_the_pinned_pdk as _shared_assert_pdk,
    klt_binary as _shared_klt_binary,
    run_klt_sim as _shared_run_klt_sim,
)
from _record_common import (
    build_input_fingerprint,
    mc_input_sections,
    reserve_record_id,
    write_new_text,
)
from _mc_report import (  # noqa: F401  (re-exported: mc_run.<name> is a public surface)
    fmt_or_na,
    nominal_vs_spread,
    render_execution_backend,
    render_nominal_vs_spread,
    render_record,
)
from _corner_model import BUILD_DIR, HarnessError, REPO_ROOT
from _pdk_env import (
    default_author,
    git_state,
    load_pin,
    netlist_body,
    netlist_with_xschem,
    resolve_pdk,
    tool_versions,
)

import _evidence_store


# --------------------------------------------------------------------------
# experiment manifest (MC-flavored: no PVT corners/quick_subset, instead a
# single mismatch-enabled corner point plus a monte_carlo/analysis/
# measurements block that maps ~1:1 onto a klt sim request)
# --------------------------------------------------------------------------


def load_mc_experiment(path: Path) -> dict:
    exp_dir = path.resolve()
    manifest = exp_dir / "experiment.json"
    if not manifest.is_file():
        raise HarnessError(f"no experiment.json in {exp_dir}")
    raw = json.loads(manifest.read_text())
    for key in ("slug", "claim", "schematic", "mc_corner", "mc_analysis", "mc_measurements"):
        if key not in raw:
            raise HarnessError(f"{manifest}: missing required key {key!r}")
    schematic = (exp_dir / raw["schematic"]).resolve()
    if not schematic.is_file():
        raise HarnessError(f"{manifest}: schematic not found: {schematic}")
    validate_netlist_patch(raw.get("netlist_patch"), manifest)
    raw["_dir"] = exp_dir
    raw["_schematic"] = schematic
    return raw


def assert_klt_read_the_pinned_pdk(
    response: dict, pdk, pin: dict, allow_mismatch: bool, *, backend: str | None = None
) -> None:
    """Check `klt sim`'s OWN provenance names the PDK this harness pinned
    (issue #211). The implementation is shared with `corner-run.py --backend
    batch` and lives in `_klt_sim.py`; see its docstring."""
    _shared_assert_pdk(response, pdk, pin, allow_mismatch, error_cls=HarnessError, backend=backend)


# --------------------------------------------------------------------------
# deliberate netlist degradation (`netlist_patch`, issue #211)
# --------------------------------------------------------------------------


def validate_netlist_patch(patch, manifest: Path) -> None:
    """Shape-check an optional `netlist_patch` block before anything runs.

    A patch is only ever *declared* by an experiment manifest, never passed on
    the command line, so the defect a record was produced with is committed
    alongside the record instead of living in someone's shell history.
    """
    if patch is None:
        return
    if not isinstance(patch, dict):
        raise HarnessError(f"{manifest}: netlist_patch must be an object")
    for key in ("purpose", "rationale", "substitutions"):
        if not patch.get(key):
            raise HarnessError(f"{manifest}: netlist_patch is missing {key!r}")
    subs = patch["substitutions"]
    if not isinstance(subs, list):
        raise HarnessError(f"{manifest}: netlist_patch.substitutions must be an array")
    for i, sub in enumerate(subs):
        if not isinstance(sub, dict):
            raise HarnessError(f"{manifest}: netlist_patch.substitutions[{i}] must be an object")
        for key in ("match", "replace"):
            if not isinstance(sub.get(key), str) or not sub[key]:
                raise HarnessError(
                    f"{manifest}: netlist_patch.substitutions[{i}].{key} must be a "
                    "non-empty string"
                )
        if sub["match"] == sub["replace"]:
            raise HarnessError(
                f"{manifest}: netlist_patch.substitutions[{i}] is a no-op "
                "(match == replace) -- a declared defect that changes nothing is "
                "worse than no defect at all"
            )
        if not isinstance(sub.get("count"), int) or sub["count"] < 1:
            raise HarnessError(
                f"{manifest}: netlist_patch.substitutions[{i}].count must be a "
                "positive integer -- the number of occurrences the patch asserts it "
                "will replace, so the patch fails loudly instead of silently "
                "becoming a no-op when the netlist it targets changes"
            )


def apply_netlist_patch(text: str, patch: dict | None) -> tuple[str, dict | None]:
    """Apply an experiment's declared `netlist_patch` to the netlisted deck.

    Why this exists (issue #211): a `klt yield` negative control needs a
    *seeded, known-bad variant* of a campaign -- a design deliberately broken
    in one stated way, whose yield the same statistics must then reject. The
    two obvious ways to build one both make the evidence worse:

    * editing `design/` breaks the single source of truth for the design under
      test, and
    * freezing a whole degraded copy of the design schematic under the control
      experiment leaves a 60-device duplicate that silently rots away from the
      real design (the exact drift `sim/mc-ic-screen-*`'s FROZEN COPY headers
      have to warn about in prose).

    So the defect is declared instead, as an exact-string substitution with an
    asserted occurrence count, applied to the netlisted deck after xschem and
    before `klt sim`. The count assertion is the whole point: if the design
    moves under the patch, the substitution no longer matches its stated
    number of occurrences and the run *refuses to start* rather than quietly
    sampling an undegraded circuit and reporting it as a negative control.
    The patched deck is what gets committed as this record's netlist snapshot,
    so the evidence is the deck that actually ran.

    Returns `(patched_text, applied_report)`; `applied_report` is `None` when
    the experiment declares no patch.
    """
    if patch is None:
        return text, None
    before_sha = hashlib.sha256(text.encode()).hexdigest()
    applied = []
    for i, sub in enumerate(patch["substitutions"]):
        found = text.count(sub["match"])
        if found != sub["count"]:
            raise HarnessError(
                f"netlist_patch.substitutions[{i}] asserts {sub['count']} "
                f"occurrence(s) of its `match` string but the netlisted deck has "
                f"{found}\n"
                f"  match: {sub['match']!r}\n"
                "  the design this patch degrades has changed -- re-derive the "
                "patch against the current netlist (and re-check that the defect "
                "still means what the manifest's rationale says it means) rather "
                "than loosening the count"
            )
        text = text.replace(sub["match"], sub["replace"])
        applied.append({"match": sub["match"], "replace": sub["replace"], "count": found})
    after_sha = hashlib.sha256(text.encode()).hexdigest()
    if after_sha == before_sha:
        raise HarnessError(
            "netlist_patch applied but the deck is byte-identical afterwards -- "
            "refusing to record an undegraded deck as a patched one"
        )
    return text, {
        "purpose": patch["purpose"],
        "rationale": patch["rationale"],
        "substitutions": applied,
        "netlist_sha256_before": f"sha256:{before_sha}",
        "netlist_sha256_after": f"sha256:{after_sha}",
    }


def klt_binary() -> str:
    return _shared_klt_binary("run Monte Carlo experiments", error_cls=HarnessError)


def build_klt_netlist(exp: dict, netlist: Path) -> list[str]:
    """The klt-sim-ready circuit body: corner-run.py's netlist_body() plus a
    default `.param vsup=...` (klt's `alter` only *modifies* a `.param` the
    body already defines; a bare `'vsup'` source reference alone is not
    enough) and an explicit `.save all` (the schematic's own per-source
    `.save i(...)` lines otherwise restrict ngspice's saved-vector set,
    silently dropping v(vout) -- the same reason corner-run.py's own deck
    always opens with `save all`).
    """
    body = netlist_body(netlist)
    vsup_default = exp["mc_corner"].get("vsup")
    prefix = [".save all"]
    if vsup_default is not None:
        prefix = [f".param vsup={vsup_default}"] + prefix
    return prefix + body


def build_klt_request(
    exp: dict,
    pdk,
    netlist_path: Path,
    n: int,
    seed: int,
    vary: str,
    k_sigma: float,
    timeout_s: int,
    keep_artifacts: bool,
) -> dict:
    corner = exp["mc_corner"]
    return {
        "netlist": str(netlist_path),
        "engine": "ngspice",
        "models": {
            "pdk": pdk.variant,
            "lib": str(pdk.lib_file.relative_to(pdk.dir)),
        },
        "corners": {
            "process": [corner["process"]],
            "temperature_c": [corner.get("temperature_c", 27)],
        },
        "monte_carlo": {"n": n, "seed": seed, "vary": vary, "k_sigma": k_sigma},
        "analysis": dict(exp["mc_analysis"]),
        "measurements": [dict(m) for m in exp["mc_measurements"]],
        "options": {"timeout_s": timeout_s, "keep_artifacts": keep_artifacts},
    }


def run_klt_sim(
    request_path: Path,
    outdir: Path,
    backend: str,
    max_workers: int,
    pdk_root: Path | None = None,
) -> dict:
    """Invoke `klt sim`, pinning the PDK root this harness resolved.

    `PDK_ROOT` is passed explicitly (issue #211) because the request's
    `models.lib` is a *relative* path (`libs.tech/combined/sky130.lib.spice`),
    so `klt` resolves the root itself if nothing says otherwise -- and its own
    search order is not this harness's. Measured on a host with two installs:
    `resolve_pdk()` verified `~/.volare` against sim/pdk.json's pin and the
    record said `matches_pin: true`, while `klt sim` silently read
    `~/.ciel` (a different open_pdks build whose
    `libs.tech/combined/continuous/models_fet.spice` -- the FET cards the
    mismatch draws come from -- is NOT byte-identical to the pinned root's).
    A record that names the pinned commit while the simulation read a
    different one is a false provenance claim, and for a negative control it
    is worse than that: the control's samples and the nominal's would differ
    by the model build as well as by the declared defect.
    """
    response, _meta = _shared_run_klt_sim(
        request_path,
        outdir,
        backend,
        pdk_root,
        klt_exe=klt_binary(),
        error_cls=HarnessError,
        extra_args=(
            ("--max-workers", str(max_workers)) if backend == "local-parallel"
            # batch fleet is vCPU-budgeted: wait with backoff for capacity
            # instead of failing the submit on a burst (host rule, #552).
            else ("--wait-for-capacity", "600") if backend == "batch"
            else ()
        ),
        require_corners=False,
    )
    return response


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Monte Carlo (mismatch) runner for sky130-ldo via `klt sim` (see sim/README.md)"
    )
    p.add_argument("experiment", help="path to sim/<experiment-slug>/")
    p.add_argument("--n", type=int, help="samples (default: manifest monte_carlo_defaults.n)")
    p.add_argument("--seed", type=int, required=True, help="base seed (recorded verbatim; required)")
    p.add_argument("--vary", default="", help="default: manifest monte_carlo_defaults.vary")
    p.add_argument("--k-sigma", type=float, default=None, help="default: manifest monte_carlo_defaults.k_sigma")
    p.add_argument(
        "--backend",
        default="local-parallel",
        choices=["local", "local-parallel", "remote", "batch"],
        help=(
            "klt sim execution backend. `local`/`local-parallel` run ngspice on this "
            "machine; `remote`/`batch` hand the expanded sample grid to klt's own "
            "remote/EC2-batch backends (see docs/cli/sim.md in 2AMLogic/klayout-tools). "
            "A shared dispatch host that forbids hand-launched local ngspice grids "
            "needs `--backend batch` here — the local-parallel default is a local grid."
        ),
    )
    p.add_argument("--max-workers", type=int, default=8)
    p.add_argument("--timeout", type=int, default=180, help="per-sample ngspice timeout (s)")
    p.add_argument("--keep-logs", action="store_true", help="keep klt's per-sample logs (options.keep_artifacts)")
    p.add_argument("--supersedes", default="", help="record id this run supersedes")
    p.add_argument("--author", default="", help="record author (default: git user.email)")
    p.add_argument(
        "--allow-pdk-mismatch",
        action="store_true",
        help="run even if the installed PDK differs from the sim/pdk.json pin",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="netlist and print the klt sim request, run nothing, write nothing",
    )
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    pin = load_pin()
    pdk = resolve_pdk(pin)

    if not pdk.matches_pin and not args.allow_pdk_mismatch:
        raise HarnessError(
            f"installed PDK {pdk.variant} is open_pdks {pdk.installed_commit}, "
            f"but sim/pdk.json pins {pin['open_pdks_commit']}\n"
            f"  install the pin: {pin['install_command']}\n"
            f"  or re-run with --allow-pdk-mismatch (the record will say so)"
        )

    exp = load_mc_experiment(Path(args.experiment))
    defaults = exp.get("monte_carlo_defaults", {})
    n = args.n or defaults.get("n")
    vary = args.vary or defaults.get("vary", "mismatch")
    k_sigma = args.k_sigma if args.k_sigma is not None else defaults.get("k_sigma", 3)
    if not n:
        raise HarnessError("--n not given and no monte_carlo_defaults.n in experiment.json")

    klt_binary()  # fail fast if klt is missing

    git_info = git_state()
    now = datetime.now(timezone.utc)
    record_id = f"{now:%Y%m%d}-{now:%H%M%S}-{git_info['sha']}"

    records_dir = exp["_dir"] / "records"
    snapshots_dir = exp["_dir"] / "netlist-snapshots"
    requests_dir = exp["_dir"] / "klt-requests"
    responses_dir = exp["_dir"] / "klt-responses"
    record_md = records_dir / f"{record_id}.md"
    record_json = records_dir / f"{record_id}.json"
    snapshot = snapshots_dir / f"{record_id}.spice"
    request_file = requests_dir / f"{record_id}.json"
    response_file = responses_dir / f"{record_id}.json"

    if not args.dry_run:
        # Atomic claim BEFORE any scratch dir/evidence is written (issue #310).
        reserve_record_id(BUILD_DIR, exp["_dir"].name, record_id, HarnessError)
        for path in (record_md, record_json, snapshot, request_file, response_file):
            if path.exists():
                raise HarnessError(
                    f"{path} already exists — sim/ is append-only, refusing to overwrite"
                )

    store = None
    if not args.dry_run:
        # Fail closed BEFORE simulating: new evidence bytes go to the artifact
        # store, never into git (issue #436).
        try:
            store = _evidence_store.EvidenceRun(
                REPO_ROOT, exp["_dir"].name, record_id, _evidence_store.preflight()
            )
        except _evidence_store.EvidenceStoreError as err:
            raise HarnessError(str(err)) from err

    run_dir = BUILD_DIR / exp["slug"] / record_id
    if args.dry_run:
        # dry-run holds no reservation, so keep its scratch off any real run's dir
        run_dir = BUILD_DIR / exp["slug"] / f"{record_id}.dry-{os.getpid()}"
    run_dir.mkdir(parents=True, exist_ok=True)

    netlist = netlist_with_xschem(exp["_schematic"], run_dir, pdk)
    body = build_klt_netlist(exp, netlist)
    prepped_netlist_text = "\n".join(body) + "\n"
    prepped_netlist_text, patch_report = apply_netlist_patch(
        prepped_netlist_text, exp.get("netlist_patch")
    )

    print(f"experiment      : {exp['slug']}")
    print(f"record id       : {record_id}")
    print(f"PDK             : {pdk.dir} (open_pdks {pdk.installed_commit})")
    print(f"testbench       : {exp['_schematic'].relative_to(REPO_ROOT)}")
    print(f"MC samples      : {n} (vary={vary}, seed={args.seed}, k_sigma={k_sigma})")
    print(f"backend         : {args.backend}")
    if patch_report:
        print(
            f"netlist patch   : {patch_report['purpose']} — "
            f"{len(patch_report['substitutions'])} substitution(s) applied "
            "(DELIBERATELY DEGRADED DECK)"
        )
        for sub in patch_report["substitutions"]:
            print(f"  - {sub['match']}")
            print(f"  + {sub['replace']}")

    if args.dry_run:
        scratch_netlist = run_dir / "mc_body.spice"
        scratch_netlist.write_text(prepped_netlist_text)
        req = build_klt_request(
            exp, pdk, scratch_netlist, n, args.seed, vary, k_sigma, args.timeout, args.keep_logs
        )
        print("\n-- klt sim request (dry run) --")
        print(json.dumps(req, indent=2))
        print("\n(dry run: klt sim not invoked, nothing written under sim/<experiment>/)")
        return 0

    snapshot_rel = f"netlist-snapshots/{record_id}.spice"
    request_rel = f"klt-requests/{record_id}.json"
    response_rel = f"klt-responses/{record_id}.json"
    snapshot_staged = store.stage_text(snapshot_rel, prepped_netlist_text)

    request = build_klt_request(
        exp, pdk, snapshot_staged.resolve(), n, args.seed, vary, k_sigma, args.timeout, args.keep_logs
    )
    request_file = store.stage_text(request_rel, json.dumps(request, indent=2, sort_keys=True) + "\n")

    klt_outdir = run_dir / "klt-out"
    response = run_klt_sim(
        request_file, klt_outdir, args.backend, args.max_workers, pdk_root=pdk.root
    )

    assert_klt_read_the_pinned_pdk(response, pdk, pin, args.allow_pdk_mismatch, backend=args.backend)

    store.stage_text(response_rel, json.dumps(response, indent=2, sort_keys=True) + "\n")

    overall_pass = response.get("status") == "pass"

    record = {
        "record_id": record_id,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": args.author or default_author(),
        "supersedes": args.supersedes,
        "experiment": {
            "slug": exp["slug"],
            "title": exp.get("title", exp["slug"]),
            "claim": exp["claim"],
            "provenance": exp.get("provenance", "schematic"),
            "provenance_source": exp.get(
                "provenance_source", str(exp["_schematic"].relative_to(REPO_ROOT))
            ),
        },
        "pdk": {
            "root": str(pdk.root),
            "variant": pdk.variant,
            "installed_commit": pdk.installed_commit,
            "pinned_commit": pin["open_pdks_commit"],
            "matches_pin": pdk.matches_pin,
            "lib_file": str(pdk.lib_file),
        },
        "tools": tool_versions(),
        # Versioned fingerprint of the effective experiment inputs (issue
        # #237). No solver section: the klt backend is not shown to consume
        # sim/spiceinit, so it is not claimed as an MC input.
        "input_fingerprint": build_input_fingerprint("mc", mc_input_sections(exp)),
        "klt_version": response.get("provenance", {}).get("klt_version", "unknown"),
        "backend": args.backend,
        "git": git_info,
        "mc_corner": exp["mc_corner"],
        "netlist_patch": patch_report,
        "monte_carlo_request": request["monte_carlo"],
        "klt_request": request,
        "klt_response": response,
        "overall_pass": overall_pass,
        "links": {
            "testbench": str(exp["_schematic"].relative_to(REPO_ROOT)),
            "manifest": str((exp["_dir"] / "experiment.json").relative_to(REPO_ROOT)),
            "netlist_snapshot": store.uri_label(snapshot_rel),
            "klt_request": store.uri_label(request_rel),
            "klt_response": store.uri_label(response_rel),
            "json": store.uri_label(f"records/{record_id}.json"),
            "artifact_manifest": store.manifest_rel(),
            "record": str(record_md.relative_to(REPO_ROOT)),
        },
    }

    store.stage_text(f"records/{record_id}.json", json.dumps(record, indent=2, sort_keys=True) + "\n")
    try:
        entries = store.commit()
    except _evidence_store.EvidenceStoreError as err:
        raise HarnessError(f"evidence not stored, nothing committed: {err}") from err
    records_dir.mkdir(parents=True, exist_ok=True)
    summary = _evidence_store.render_summary(entries, store.manifest_rel())
    write_new_text(record_md, render_record(record) + "\n\n" + "\n".join(summary) + "\n")

    print()
    print(f"record   : {record_md.relative_to(REPO_ROOT)}")
    print(f"manifest : {store.manifest_rel()}")
    print(f"overall  : {'PASS' if overall_pass else 'FAIL'}")
    return 0 if overall_pass else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except HarnessError as err:
        print(f"mc-run: error: {err}", file=sys.stderr)
        sys.exit(1)

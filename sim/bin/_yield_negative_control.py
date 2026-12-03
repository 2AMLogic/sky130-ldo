"""Negative-control sample-set extraction and nominal cross-check for
`sim/bin/yield-run.py` (issues #211, #888).

Extracted from `yield-run.py`: the `--negative-control` pipeline (sample
extraction, description formatting, derived sample-set document construction,
nominal faithfulness cross-check, and negative-control campaign setup) plus
the shared `campaign_summary()` provenance builder used for both
`source_campaign` and `negative_control`.

Standard library plus `_corner_model` and `_digest` only -- no `subprocess`,
`_evidence_store`, `_klt_sim`, or `yield-run.py` imports. `yield-run.py`
re-exports the public helpers and wraps `cross_check_nominal` with its own
`run_klt_yield` so existing callers and tests resolve unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

from _corner_model import HarnessError, REPO_ROOT

# Append layout/bin behind sim/bin (never insert ahead of it) so `_digest`
# resolves even when this module is imported standalone without `yield-run.py`.
_LAYOUT_BIN = str(REPO_ROOT / "layout" / "bin")
if _LAYOUT_BIN not in sys.path:
    sys.path.append(_LAYOUT_BIN)

from _digest import sha256_file_prefixed  # noqa: E402

_UNSET: Any = object()


def extract_sim_report_samples(report: dict, name: str, where: str) -> dict:
    """Per-sample values for one measurement of a `klt sim` MC response.

    Deliberately the same rule `klt yield` applies when it reads a sim report
    itself (see `_measurements_from_sim_report` in klayout_tools/
    yield_analysis.py, and docs/cli/yield.md's "klt sim Monte Carlo report"
    section): only corners carrying a non-null `monte_carlo` block contribute
    -- a deterministic PVT corner is not a draw from any distribution -- a
    `null` value counts into `errored` rather than being analysed, and
    `source_corners` names the originating corners with `klt sim`'s
    `/mc<sample-index>` suffix stripped.

    This runner only needs it because `klt sim` cannot express a
    `negative_control` on its own response (see the module docstring): the two
    campaigns' samples have to be brought into one sample-set document, which
    means reading the values out of each response. Nothing is recomputed or
    reordered -- and `main()` asserts the derived document reproduces the
    sim-report path's own statistics, so a divergence between this function and
    the tool's reader surfaces as a failed assertion instead of a quiet
    difference in a committed number.
    """
    corners = report.get("corners")
    if not isinstance(corners, list) or not corners:
        raise HarnessError(f"{where}: no 'corners' array -- is this a klt sim response?")
    mc_corners = [c for c in corners if isinstance(c, dict) and c.get("monte_carlo") is not None]
    if not mc_corners:
        raise HarnessError(
            f"{where}: no corner carries a 'monte_carlo' block, so it declares no "
            "Monte Carlo samples"
        )
    samples: list[float] = []
    errored = 0
    source_corners: list[str] = []
    unit = None
    for entry in report.get("measurements") or []:
        if isinstance(entry, dict) and entry.get("name") == name:
            unit = entry.get("unit")
            break
    found_measurement = False
    for corner in mc_corners:
        corner_id = corner.get("corner_id")
        if isinstance(corner_id, str):
            origin = corner_id.rsplit("/mc", 1)[0]
            if origin not in source_corners:
                source_corners.append(origin)
        for m in corner.get("measurements") or []:
            if not isinstance(m, dict) or m.get("name") != name:
                continue
            found_measurement = True
            value = m.get("value")
            if value is None:
                errored += 1
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HarnessError(
                    f"{where}: measurement {name!r} has a non-numeric value in corner "
                    f"{corner_id!r}"
                )
            else:
                samples.append(float(value))
    if not found_measurement:
        raise HarnessError(
            f"{where}: no Monte Carlo corner reports a measurement named {name!r} -- "
            "the nominal and the negative-control campaign must measure the same thing"
        )
    return {
        "samples": samples,
        "errored": errored,
        "source_corners": source_corners,
        "unit": unit,
    }


def negative_control_description(exp: dict, record: dict, record_id: str) -> str:
    """The `negative_control.description` klt yield echoes back.

    Built from the degraded campaign's own committed manifest/record rather
    than from a flag, so the description cannot drift from the defect that
    actually ran. `--negative-control-description` overrides it.
    """
    patch = record.get("netlist_patch") or {}
    subs = "; ".join(
        f"`{s['match']}` -> `{s['replace']}`" for s in patch.get("substitutions") or []
    )
    mc = (record.get("klt_request") or {}).get("monte_carlo") or {}
    parts = [
        f"seeded known-bad variant `{exp.get('slug', '?')}` record {record_id}",
        f"N={mc.get('n')}, vary={mc.get('vary')}, seed={mc.get('seed')}",
    ]
    if subs:
        parts.append(f"declared netlist_patch: {subs}")
    if patch.get("rationale"):
        parts.append(f"rationale: {patch['rationale']}")
    return " | ".join(str(p) for p in parts)


def build_sample_set(
    nominal: dict,
    control: dict,
    limits_doc: dict,
    description: str,
    provenance: dict,
) -> dict:
    """The derived sample-set document `klt yield` is run against.

    One entry per measurement the limits document names, carrying the nominal
    campaign's own extracted samples plus the negative control's. Limits are
    carried too even though the `--limits` document wins over them -- a
    sample-set document that states no limits at all is harder to read in
    isolation than one that agrees with the file beside it.
    """
    measurements = []
    for name in limits_doc["measurements"]:
        if name not in nominal:
            raise HarnessError(
                f"the nominal campaign reports no measurement named {name!r}, but the "
                "spec-limits document names it"
            )
        if name not in control:
            raise HarnessError(
                f"the negative-control campaign reports no measurement named {name!r} "
                "-- a control that does not measure the same thing cannot be compared "
                "against the nominal"
            )
        entry = {
            "name": name,
            "samples": nominal[name]["samples"],
            "errored": nominal[name]["errored"],
            "source_corners": nominal[name]["source_corners"],
            "limits": limits_doc["measurements"][name],
            "negative_control": {
                "samples": control[name]["samples"],
                "errored": control[name]["errored"],
                "description": description,
            },
        }
        if nominal[name].get("unit"):
            entry["unit"] = nominal[name]["unit"]
        measurements.append(entry)
    return {
        "comment": [
            "Sample-set document for `klt yield`, derived by sim/bin/yield-run.py.",
            "",
            "APPEND-ONLY EVIDENCE, not a scratch file: `klt signoff` hashes the",
            "artifact a yield citation's `samples` field names, so this document is",
            "what a citation of the report beside it is pinned to.",
            "",
            "WHY THIS SHAPE. `klt yield` reads a `negative_control` from either input",
            "shape it accepts, but `klt sim` has no request-side field for one and",
            "never emits one on its response rollup, so a klt sim response can carry a",
            "negative control only if a committed response is hand-edited -- which",
            "sim/README.md's append-only discipline forbids. Filed upstream as",
            "2AMLogic/klayout-tools#2563. So the two campaigns' own per-sample values",
            "are brought together here instead.",
            "",
            "NOTHING HERE IS A NEW MEASUREMENT. Every number below is copied out of a",
            "committed klt sim response, by the same rule klt yield applies to a sim",
            "report itself; the record minted alongside this file asserts that the",
            "nominal leg reproduces the sim-report path's own statistics.",
        ],
        "provenance": provenance,
        "measurements": measurements,
    }


def campaign_summary(
    exp_dir: Path,
    samples: Path,
    record_id: str,
    record: dict,
    rel: Callable[[Path], str],
    *,
    engine_version: Any = _UNSET,
) -> dict:
    """Shared 10-field campaign-provenance dict for `source_campaign` and
    `negative_control`.

    When `engine_version` is omitted, it is read from
    `record["klt_response"]["environment"]["engine_version"]`. Passing an
    explicit value (including `None`) overrides that lookup verbatim so an
    absent engine version in a control response still emits `null` even if its
    source record carries one.
    """
    mc = (record.get("klt_request") or {}).get("monte_carlo") or {}
    pdk = record.get("pdk") or {}
    tools = record.get("tools") or {}
    resolved_engine_version = (
        ((record.get("klt_response") or {}).get("environment") or {}).get("engine_version")
        if engine_version is _UNSET
        else engine_version
    )
    return {
        "record_id": record_id,
        "record": rel(exp_dir / "records" / f"{record_id}.md"),
        "response": rel(samples),
        "response_sha256": sha256_file_prefixed(samples),
        "netlist_snapshot": rel(exp_dir / "netlist-snapshots" / f"{record_id}.spice"),
        "status": str((record.get("klt_response") or {}).get("status", "unknown")),
        "statistical_convention": (
            f"N={mc.get('n')} Monte Carlo samples, vary=`{mc.get('vary')}`, "
            f"seed=`{mc.get('seed')}`, k_sigma={mc.get('k_sigma')}"
        ),
        "pdk": f"{pdk.get('variant')} @ open_pdks `{pdk.get('installed_commit')}`",
        "tools": "; ".join(f"{k}={v}" for k, v in sorted(tools.items()) if v),
        "engine_version": resolved_engine_version,
    }


def prepare_negative_control(
    negative_control_path: Path,
    *,
    exp_dir: Path,
    samples: Path,
    source_record_id: str,
    limits_doc: dict,
    description_override: str,
    rel: Callable[[Path], str],
    resolve_samples_fn: Callable[[Path], tuple[Path, Path, str]],
    load_source_record_fn: Callable[[Path, str], dict],
) -> tuple[dict, dict]:
    """Load, validate, and pair a `--negative-control` campaign with the nominal
    samples, returning `(negative_control, sample_set)`.
    """
    nc_exp_dir, nc_samples, nc_record_id = resolve_samples_fn(negative_control_path)
    if nc_samples == samples:
        raise HarnessError(
            "--negative-control names the same response as the nominal samples "
            "document -- a campaign cannot be its own negative control"
        )
    nc_exp = json.loads((nc_exp_dir / "experiment.json").read_text())
    nc_record = load_source_record_fn(nc_exp_dir, nc_record_id)
    if not nc_exp.get("netlist_patch") and not nc_record.get("netlist_patch"):
        raise HarnessError(
            f"{nc_exp_dir / 'experiment.json'} declares no `netlist_patch`, and "
            "neither does its record -- refusing to present an undeclared "
            "campaign as a seeded, known-bad variant. A negative control has to "
            "say what was deliberately broken (see mc-run.py's netlist_patch)"
        )
    nominal_report = json.loads(samples.read_text())
    control_report = json.loads(nc_samples.read_text())
    nominal_by_name = {
        name: extract_sim_report_samples(nominal_report, name, f"nominal {samples.name}")
        for name in limits_doc["measurements"]
    }
    control_by_name = {
        name: extract_sim_report_samples(
            control_report, name, f"negative control {nc_samples.name}"
        )
        for name in limits_doc["measurements"]
    }
    description = description_override or negative_control_description(
        nc_exp, nc_record, nc_record_id
    )
    nc_summary = campaign_summary(
        nc_exp_dir,
        nc_samples,
        nc_record_id,
        nc_record,
        rel,
        engine_version=(control_report.get("environment") or {}).get("engine_version"),
    )
    negative_control = {
        "experiment_slug": nc_exp.get("slug"),
        "experiment_manifest": rel(nc_exp_dir / "experiment.json"),
        **nc_summary,
        "netlist_patch": nc_record.get("netlist_patch"),
        "description": description,
        "backend": nc_record.get("backend"),
        "sample_counts": {
            name: {
                "n": len(control_by_name[name]["samples"]),
                "errored": control_by_name[name]["errored"],
            }
            for name in control_by_name
        },
    }
    sample_set = build_sample_set(
        nominal_by_name,
        control_by_name,
        limits_doc,
        description,
        {
            "nominal": {
                "response": rel(samples),
                "sha256": sha256_file_prefixed(samples),
                "record": rel(exp_dir / "records" / f"{source_record_id}.md"),
                "engine_version": (
                    (nominal_report.get("environment") or {}).get("engine_version")
                ),
            },
            "negative_control": {
                "response": negative_control["response"],
                "sha256": negative_control["response_sha256"],
                "record": negative_control["record"],
                "engine_version": negative_control["engine_version"],
                "netlist_patch": negative_control["netlist_patch"],
            },
        },
    )
    return negative_control, sample_set


def cross_check_nominal(
    report: dict,
    nominal_response: Path,
    exp_dir: Path,
    source_record_id: str,
    exe: str,
    responses_dir: Path,
    limits_rel: str,
    args: argparse.Namespace,
    *,
    run_klt_yield_fn: Callable[
        [str, Path, str, str, argparse.Namespace], tuple[list[str], str, dict, int]
    ],
) -> dict:
    """Assert the derived sample-set document's nominal leg is faithful.

    The negative-control path hands `klt yield` a document this runner built,
    rather than the campaign response the tool would have read itself, so the
    obvious failure mode is a silently wrong extraction -- a committed
    statistic that no longer describes the committed samples. So the same
    `klt yield` is run a second time directly over the nominal response (the
    pre-#211 input shape, no negative control) and the two runs' nominal
    `distribution` and `yield.empirical` blocks are required to be identical.
    Not "close": identical, because both are the same arithmetic over the same
    values, and any difference at all means the extraction moved a number.

    That second run mints no artifact -- it is a check, not evidence -- but
    what it found is recorded, so the assertion is auditable after the fact
    rather than only having been made once at run time.
    """
    _, raw_stdout, direct, _ = run_klt_yield_fn(
        exe, responses_dir, nominal_response.name, limits_rel, args
    )
    del raw_stdout
    by_name = {m["name"]: m for m in direct.get("measurements") or []}
    checked = {}
    for m in report.get("measurements") or []:
        name = m["name"]
        if name not in by_name:
            raise HarnessError(
                f"nominal cross-check: the direct analysis of {nominal_response.name} "
                f"reports no measurement {name!r}"
            )
        other = by_name[name]
        for field in ("distribution", "capability", "sample_size"):
            if m.get(field) != other.get(field):
                raise HarnessError(
                    "nominal cross-check FAILED: the derived sample-set document's "
                    f"{field!r} for {name!r} differs from a direct `klt yield` over "
                    f"{nominal_response.name}\n"
                    f"  derived: {json.dumps(m.get(field), sort_keys=True)}\n"
                    f"  direct : {json.dumps(other.get(field), sort_keys=True)}\n"
                    "  the nominal samples were not carried across faithfully -- fix "
                    "the extraction, do not record this"
                )
        mine = (m.get("yield") or {}).get("empirical")
        theirs = (other.get("yield") or {}).get("empirical")
        if mine != theirs:
            raise HarnessError(
                "nominal cross-check FAILED: the derived sample-set document's "
                f"empirical yield for {name!r} differs from a direct `klt yield` over "
                f"{nominal_response.name}\n"
                f"  derived: {json.dumps(mine, sort_keys=True)}\n"
                f"  direct : {json.dumps(theirs, sort_keys=True)}"
            )
        checked[name] = {
            "n": m.get("n"),
            "errored": m.get("errored"),
            "distribution_identical": True,
            "capability_identical": True,
            "sample_size_identical": True,
            "empirical_yield_identical": True,
        }
    return {
        "method": (
            "`klt yield` was run a second time directly over the nominal campaign "
            f"response ({nominal_response.name}, the pre-#211 sim-report input shape, "
            "no negative control) and its nominal distribution/capability/sample-size/"
            "empirical-yield blocks were required to be byte-equal to the derived "
            "sample-set document's. This check mints no artifact; a mismatch aborts "
            "the run instead of being recorded"
        ),
        "nominal_response": str(nominal_response.name),
        "nominal_record": str(
            (exp_dir / "records" / f"{source_record_id}.md").relative_to(REPO_ROOT)
        ),
        "verdict": "identical",
        "measurements": checked,
    }

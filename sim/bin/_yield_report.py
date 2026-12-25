"""Markdown evidence-record rendering for `sim/bin/yield-run.py` (issue #876).

Extracted verbatim from `yield-run.py`: the pure formatting layer that turns
a yield record dict into `records/<id>.md` -- yield confidence intervals,
per-measurement statistics and negative-control verdicts, negative-control
provenance, and the record body. No subprocess, filesystem or PDK calls; the
only external dependencies are Python's `json` module and the shared footer in
`_record_common`.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import json

from _record_common import render_record_footer


def fmt_yield(block: dict) -> str:
    ci = block["confidence_interval"]
    return (
        f"{block['estimate'] * 100:.4f}% "
        f"(CI {ci['low'] * 100:.4f}%-{ci['high'] * 100:.4f}% "
        f"@ {block['confidence'] * 100:g}% confidence, n={block['n']}, "
        f"method `{block['method']}`)"
    )


def render_measurement(m: dict) -> list[str]:
    lines: list[str] = []
    limits = m.get("limits") or {}
    bound = ", ".join(
        f"{k}={limits[k]}" for k in ("min", "max", "target_yield") if limits.get(k) is not None
    )
    unit = f" {m['unit']}" if m.get("unit") else ""
    lines.append(f"  - `{m['name']}`{unit} (limits: {bound or 'none'}): **{m['status'].upper()}**")
    lines.append(
        f"    - n={m['n']} (errored={m.get('errored', 0)}, "
        f"failed_unmeasurable={m.get('failed_unmeasurable', 0)}); "
        f"source corners: {', '.join(m.get('source_corners') or []) or '(none recorded)'}"
    )

    y = m.get("yield") or {}
    if y.get("empirical"):
        lines.append(f"    - empirical yield: {fmt_yield(y['empirical'])}")
    if y.get("normal"):
        lines.append(f"    - normal-fit yield: {fmt_yield(y['normal'])}")
    if y.get("variance_reduced"):
        lines.append(f"    - variance-reduced yield: {fmt_yield(y['variance_reduced'])}")

    d = m.get("distribution") or {}
    if d:
        lines.append(
            f"    - distribution (`{d.get('model')}`): mean={d.get('mean'):.6g}, "
            f"stddev={d.get('stddev'):.6g}, min={d.get('min'):.6g}, "
            f"max={d.get('max'):.6g}, median={d.get('median'):.6g}, "
            f"skewness={d.get('skewness'):.4g}, "
            f"excess_kurtosis={d.get('excess_kurtosis'):.4g}"
        )
        norm = d.get("normality") or {}
        if norm:
            lines.append(
                f"    - normality (`{norm.get('test')}`): **{norm.get('verdict')}** "
                f"(statistic={norm.get('statistic'):.6g} vs critical "
                f"{norm.get('critical_value')} at significance {norm.get('significance')})"
            )

    c = m.get("capability") or {}
    if c:
        cpk_ci = c.get("cpk_confidence_interval") or {}
        sts_ci = c.get("sigma_to_spec_confidence_interval") or {}
        lines.append(
            f"    - capability: Cp={c.get('cp'):.6g}, Cpk={c.get('cpk'):.6g} "
            f"(CI {cpk_ci.get('low'):.6g}-{cpk_ci.get('high'):.6g}), "
            f"sigma-to-spec={c.get('sigma_to_spec'):.6g}sigma "
            f"(CI {sts_ci.get('low'):.6g}-{sts_ci.get('high'):.6g}); "
            f"limiting side: {c.get('limiting_side')}"
        )

    s = m.get("sample_size") or {}
    if s:
        required_for_target = s.get("required_n_for_target")
        lines.append(
            f"    - sample size: **{s.get('verdict')}** "
            f"(n={s.get('n')}, observed CI half-width="
            f"{s.get('observed_ci_halfwidth'):.6g} vs target "
            f"{s.get('target_ci_halfwidth')}, required_n={s.get('required_n')}"
            + (
                f", required_n_for_target={required_for_target}"
                if required_for_target is not None
                else ""
            )
            + f", method `{s.get('method')}`)"
        )

    sampling = m.get("sampling") or {}
    if sampling:
        lines.append(f"    - sampling strategy: `{sampling.get('strategy')}`")

    nc = m.get("negative_control")
    if not nc:
        lines.append("    - negative control: **none declared**")
    else:
        lines.append(f"    - negative control: **{str(nc.get('verdict')).upper()}**")
        lines.append(
            f"      - what was degraded: {nc.get('description') or '(no description given)'}"
        )
        nc_y = (nc.get("yield") or {}).get("empirical") or {}
        if nc_y:
            lines.append(
                f"      - the control's own empirical yield: {fmt_yield(nc_y)} "
                f"— against the nominal's {nc.get('nominal_empirical_estimate', float('nan')) * 100:.4f}%"
            )
        nc_norm = (nc.get("yield") or {}).get("normal") or {}
        if nc_norm:
            lines.append(f"      - the control's own normal-fit yield: {fmt_yield(nc_norm)}")
        nc_dist = nc.get("distribution") or {}
        if nc_dist:
            lines.append(
                f"      - the control's own distribution: mean={nc_dist.get('mean'):.6g}, "
                f"stddev={nc_dist.get('stddev'):.6g}, min={nc_dist.get('min'):.6g}, "
                f"max={nc_dist.get('max'):.6g}"
            )
        lines.append(
            f"      - n={nc.get('n')} (errored={nc.get('errored', 0)}, "
            f"failed_unmeasurable={nc.get('failed_unmeasurable', 0)})"
        )
        lines.append(
            "      - How to read the verdict (docs/cli/yield.md#negative-control): "
            "`detected` means the control's exact (Clopper-Pearson) yield interval "
            "does not overlap the nominal's — a gap too large to be sampling noise, "
            "not merely a lower point estimate. `not_detected` means the intervals "
            "overlap (or the control is not even lower), i.e. this statistic, at "
            "this sample count, cannot tell this deliberate defect from the nominal "
            "design."
        )
    lines.append(
        f"    - analytic cross-check: "
        f"{'present' if m.get('analytic_cross_check') else '**none declared**'}"
    )
    for warning in m.get("warnings") or []:
        lines.append(f"    - warning: {warning}")
    return lines


def render_negative_control_provenance(r: dict) -> list[str]:
    """The `- **Negative control**:` / `- **Analysed document**:` bullets.

    Separated from the per-measurement `negative_control` *verdict* that
    `render_measurement` prints: this block is where the control's samples came
    from and what was deliberately broken to produce them, which is provenance,
    not a result.
    """
    nc = r.get("negative_control")
    doc = r.get("analysed_document") or {}
    lines: list[str] = []
    if nc:
        lines.append(
            "- **Negative control** (the seeded, known-bad variant this analysis is "
            "checked against — issue #211):"
        )
        lines.append(f"  - Experiment: `{nc['experiment_slug']}` (`{nc['experiment_manifest']}`)")
        lines.append(f"  - Record: `{nc['record_id']}` (`{nc['record']}`)")
        lines.append(f"  - Samples document: `{nc['response']}`")
        lines.append(f"  - Samples document sha256: `{nc['response_sha256']}`")
        lines.append(f"  - Netlist snapshot (the DEGRADED deck): `{nc['netlist_snapshot']}`")
        patch = nc.get("netlist_patch") or {}
        if patch:
            lines.append(f"  - What was deliberately broken: {patch.get('rationale')}")
            for sub in patch.get("substitutions") or []:
                lines.append(
                    f"    - declared substitution ({sub['count']} occurrence(s), "
                    f"asserted): `{sub['match']}` → `{sub['replace']}`"
                )
            lines.append(
                f"    - deck sha256 before the patch `{patch.get('netlist_sha256_before')}` → "
                f"after `{patch.get('netlist_sha256_after')}`"
            )
        lines.append(
            f"  - As that record reports it: {nc['statistical_convention']}; aggregate "
            f"status **{str(nc['status']).upper()}** (a FAIL there is the intended "
            f"result — the control exists to be rejected)"
        )
        lines.append(f"  - PDK it ran on: {nc['pdk']}")
        lines.append(f"  - Execution backend: `{nc.get('backend')}`")
        lines.append(f"  - Tools that produced the control's samples: {nc['tools']}")
        if nc.get("engine_version") is not None:
            lines.append(
                f"  - Simulation engine version `klt sim` recorded for the control's "
                f"samples: `{nc['engine_version']}`"
            )
        check = nc.get("nominal_statistics_cross_check") or {}
        if check:
            lines.append(
                f"  - Nominal-leg faithfulness check: **{str(check.get('verdict')).upper()}** "
                f"— {check.get('method')}"
            )
    if doc:
        lines.append(
            f"- **Analysed document** ({doc.get('kind')}) — `{doc.get('file')}`, sha256 "
            f"`{doc.get('sha256')}`"
        )
        lines.append(f"  - {doc.get('note')}")
    return lines


def render_record(record: dict) -> str:
    r = record
    report = r["klt_yield_report"]
    src = r["source_campaign"]

    lines = [f"# Record {r['record_id']}", ""]
    lines.append(f"- **Record ID**: {r['record_id']}")
    lines.append(f"- **Experiment**: `{r['experiment']['slug']}` — {r['experiment']['title']}")
    lines.append(f"- **Evidence kind**: `klt yield` report ({r['evidence_kind_note']})")
    lines.append(f"- **Claim**: {r['experiment']['claim']}")
    lines.append(
        f"- **Netlist provenance**: {r['experiment']['provenance']} "
        f"(`{r['experiment']['provenance_source']}`) — inherited from the source "
        f"campaign; this record adds no simulation of its own"
    )
    lines.append("- **Source campaign** (the samples this analysis re-reads):")
    lines.append(f"  - Record: `{src['record_id']}` (`{src['record']}`)")
    lines.append(f"  - Samples document: `{src['response']}`")
    lines.append(f"  - Samples document sha256: `{src['response_sha256']}`")
    lines.append(f"  - Netlist snapshot: `{src['netlist_snapshot']}`")
    lines.append(
        f"  - As that record reports it: {src['statistical_convention']}; "
        f"aggregate status **{src['status'].upper()}**"
    )
    lines.append(f"  - PDK it ran on: {src['pdk']}")
    lines.append(f"  - Tools that produced the samples: {src['tools']}")
    if src.get("engine_version") is not None:
        lines.append(
            f"  - Simulation engine version `klt sim` recorded for those samples: "
            f"`{src['engine_version']}`"
        )
    lines.extend(render_negative_control_provenance(r))
    lines.append("- **Spec limits**:")
    lines.append(f"  - File: `{r['limits']['file']}`")
    lines.append(f"  - Origin: {r['limits']['origin']}")
    lines.append(
        f"  - Measurements: `"
        f"{json.dumps(r['limits']['document'].get('measurements'), sort_keys=True)}`"
    )
    lines.append(f"  - {r['limits']['note']}")
    lines.append(f"- **Tools**: {r['tools_line']}")
    lines.append(
        f"- **Repo state**: `{r['git']['sha']}` on `{r['git']['branch']}`"
        + (" (working tree dirty at run time)" if r["git"]["dirty"] else " (clean working tree)")
    )
    lines.append(f"- **Command**: `{' '.join(r['command'])}` (run from `{r['command_cwd']}`)")
    lines.append(
        f"- **Statistical convention**: confidence={report.get('confidence')}, "
        f"target_ci_halfwidth={report.get('target_ci_halfwidth')}, "
        f"min_samples={report.get('min_samples')} — no new sampling; "
        f"the draw is the source campaign's"
    )
    lines.append("- **Result**:")
    lines.append(
        f"  - klt yield payload status: **{str(report.get('status')).upper()}** "
        f"({report.get('measurement_count')} measurement(s) analysed); exit code "
        f"{r['exit_code']}"
    )
    for m in report.get("measurements") or []:
        lines.extend(render_measurement(m))
    for warning in report.get("warnings") or []:
        lines.append(f"  - run-level warning: {warning}")
    lines.append(f"  - **Overall: {str(report.get('status')).upper()}**")
    lines.append("- **Links**:")
    for label, target in r["links"].items():
        lines.append(f"  - {label}: `{target}`")
    lines.extend(render_record_footer(r, "yield-run.py"))
    return "\n".join(lines)

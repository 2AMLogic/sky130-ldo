"""Markdown evidence-record rendering for `sim/bin/corner-run.py` (issue #827).

Extracted verbatim from `corner-run.py`: the pure formatting layer that turns
a corner record dict into `records/<id>.md` -- the batch-execution and adapter
provenance blocks, the COUT/ESR window-grid verdict and the record body. No
subprocess, filesystem or PDK calls; the inputs are the record dict and the
batch allowlist / adapter shapes it describes.

`corner-run.py` re-exports every public name below, so `corner_run.<name>`
keeps resolving for the `load_corner_run_module()` consumers unchanged.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import json

import batch_iq as biq
import batch_load_regulation as bld
from _batch_allowlist import BATCH_ALLOWLIST
from _batch_adapters import cold_start_step, endpoint_deck, endpoint_module
from _corner_model import Experiment, fmt_temp
from _klt_sim import WorkerPdkStamp
from _record_common import render_record_footer, render_record_header


def cold_start_adapter_info(exp: Experiment) -> dict:
    """Provenance of the issue #374 adapter for a batch record / dry run."""
    allowed = BATCH_ALLOWLIST[exp.slug]
    step = cold_start_step(exp)
    return {
        "name": "cold-start-crossing",
        "issue": 374,
        "step": step["name"],
        "analysis": f"{step['analysis']['kind']} {step['analysis']['args']}",
        "cards": [m["spice"] for m in step["measurements"] if "spice" in m],
        "graded": [m.name for m in exp.measurements],
        "validated_manifest_sections": dict(allowed["manifest_sections"]),
        "validated_stimulus": list(allowed["stimulus"]),
    }


def endpoint_adapter_info(exp: Experiment) -> dict:
    """Provenance of the issue #379 adapter for a batch record / dry run."""
    allowed = BATCH_ALLOWLIST[exp.slug]
    endpoints = endpoint_deck(exp)
    mod = endpoint_module(exp)
    name, issue = {
        biq: ("iq-endpoints", 213), bld: ("load-regulation-endpoints", 381),
    }.get(mod, ("line-regulation-endpoints", 379))
    return {
        "name": name,
        "issue": issue,
        "endpoints": [
            {
                "step": e.step_name, "vin": e.vin, "iload": e.iload,
                "analysis": f"tran {e.tran_args}",
                "sources": endpoint_module(exp).endpoint_source_lines(e),
                "cards": [text for _, _, text in e.cards],
            }
            for e in endpoints
        ],
        "graded": [{"name": m.name, "expr": m.expr} for m in exp.measurements],
        "validated_manifest_sections": dict(allowed["manifest_sections"]),
        "validated_baseline_stimulus": list(allowed["stimulus"]),
    }


def _vin_label(vin) -> str:
    """A fixed VIN literal gets a unit; the load-regulation corner-supply
    parameter (`'vsup'`) is shown as is."""
    return str(vin) if str(vin).startswith("'") else f"{vin} V"


def render_batch_execution(record: dict) -> list[str]:
    """Requested vs klt-reported execution environment of a batch record."""
    ex = record["execution"]
    lines = [
        f"- **Execution backend**: requested `{ex['requested_backend']}` via `klt sim` "
        f"({len(ex['requests'])} request(s), one per fixed supply value unless `--quick`, "
        "and one per COUT/ESR window-grid leg where the manifest declares a grid); "
        "ngspice ran **on the remote executor, not this machine** and no local ngspice "
        "exit code exists for these corners"
    ]
    for rq in ex["requests"]:
        remote = rq.get("remote") or {}
        detail = ", ".join(
            f"{k}=`{remote[k]}`"
            for k in ("provider", "job_id", "instance_type", "lifecycle", "region", "elapsed_seconds")
            if remote.get(k) is not None
        )
        lines.append(
            f"  - request `{rq['key']}` ({rq['supply_v']:g} V, {rq['n_points']} point(s)): "
            f"reported backend `{rq.get('reported_backend') or 'not reported'}`, "
            f"engine {rq.get('engine') or '?'} {rq.get('engine_version') or '?'}, "
            f"klt {rq.get('klt_version') or '?'}, job `{rq.get('job_id') or 'not reported'}`"
            + (f" ({detail})" if detail else "")
        )
        lines.append(
            f"    - submitter klt provenance.pdk.version `{rq.get('pdk_version') or 'not reported'}` — "
            + ("names" if rq.get("klt_pdk_names_pin") else "**does NOT name**")
            + " the pinned open_pdks commit"
        )
        lines.append(f"    - {WorkerPdkStamp(remote).describe()}")
        if rq.get("launch_retries"):
            lines.append(
                f"    - resubmitted {rq['launch_retries']} time(s) after klt's launch timeout "
                "(`--batch-launch-retries`); results are from the last submission only"
            )
    if ex.get("adapter") and ex["adapter"].get("name") in (
        "line-regulation-endpoints", "load-regulation-endpoints", "iq-endpoints",
    ):
        ad = ex["adapter"]
        lines.append(
            f"- **Batch adapter**: `{ad['name']}` (issue #{ad['issue']}): one single-step "
            "`analysis_steps` request per supply group x endpoint ("
            + "; ".join(
                f"`{e['step']}` = `tran {e['analysis'].split(' ', 1)[1]}` at VIN {_vin_label(e['vin'])}, "
                f"I_LOAD {e['iload']}"
                for e in ad["endpoints"]
            )
            + "); each request's netlist carries that endpoint's complete VIN / EN-PWL / load "
            "state, EN's high level equal to VIN; raw endpoint values come back as "
            "`tran<N>.<card>` and the slopes/deltas, windows and bounds are graded locally "
            "(offline translation checks do not establish local/fleet numerical equivalence)"
        )
    elif ex.get("adapter") and ex["adapter"].get("name") == "loop-gain-ac-leg-grid":
        ad = ex["adapter"]
        lines.append(
            f"- **Batch adapter**: `{ad['name']}` (issue #{ad['issue']}): one `analysis_steps` "
            "request per supply group x ESR group ("
            + "; ".join(f"`{g['key']}` = `{g['hesr_line']}`, {len(g['legs'])} legs" for g in ad["esr_groups"])
            + f"), each leg an `op` + `ac` step pair (`{ad['analysis']}`), the `HESR` gain rewritten "
            "in the request netlist and C_out / R_load carried as step `alter`s; cards "
            + ", ".join(f"`{c}`" for c in ad["cards"])
            + f"; `{'`, `'.join(ad['ngspice_init_extra'])}` is sent as an extra `options.ngspice_init` "
            "line; PM / GM / fc / dcgain / vout_seed are graded locally from the returned step cards "
            "with the manifest's own expressions and bounds (a `not_reached` crossing is a FAIL, "
            "never a pass)"
        )
    elif ex.get("adapter"):
        ad = ex["adapter"]
        if "waveform_signal" in ad:
            # issue #336 startup: scalar per-leg tran requests with waveforms
            lines.append(
                f"- **Batch adapter**: `{ad['name']}` (issue #{ad['issue']}): one scalar "
                f"`tran` request per supply x leg running `{ad['analysis']}`, cards "
                + ", ".join(f"`{c}`" for c in ad["cards"])
                + f"; the `{ad['waveform_signal']}` trace comes back as each corner's "
                "waveform artifact (`options.waveforms`), is rebuilt locally as "
                "`<corner>.<leg>.trace.dat` and graded by `ramp_monotonicity.py` at "
                f"tolerance {ad['ramp_tolerance_v']} V (strict, unchanged); a missing or "
                "unusable artifact is an INVALID condition, never a pass"
            )
        else:
            lines.append(
                f"- **Batch adapter**: `{ad['name']}` (issue #{ad['issue']}): one `analysis_steps` "
                f"step `{ad['step']}` running `{ad['analysis']}` (no operating-point solve), cards "
                + ", ".join(f"`{c}`" for c in ad["cards"])
                + "; stimulus sent verbatim in the request netlist and checked against the "
                "validated lines; graded locally with the manifest's own bounds"
            )
    lines.append(
        f"- **ngspice init settings**: `{record['tools'].get('spiceinit_file', 'sim/spiceinit')}` "
        f"(sha256 `{record['tools'].get('spiceinit_sha256', '?')}`) sent as the request's "
        "`options.ngspice_init` lines (empty lines dropped, order kept)"
    )
    return lines


def render_window_grid(g: dict) -> list[str]:
    """Markdown block for a record's COUT/ESR window-grid verdict (issue #313)."""

    def eng(v: float) -> str:
        return f"{v:g}"

    out = [
        "- **COUT/ESR window grid** (separate from the PVT matrix above): "
        + ("COMPLETE" if g["complete"] else "INCOMPLETE")
        + f" -- {g['conditions_passing']}/{g['conditions_expected']} declared "
        "(corner x COUT x ESR x direction) conditions present, finite and passing; "
        f"grid verdict **{'PASS' if g['pass'] else 'FAIL'}**.",
        "  - Declared legs (COUT F / ESR ohm): "
        + ", ".join(f"`{x['id']}` ({eng(x['cout_f'])} / {eng(x['esr_ohm'])})" for x in g["legs"])
        + "; directions: "
        + ", ".join(g["directions"])
        + ".",
        f"  - {g['coverage_note']}",
        f"  - {g['sampling_statement']}",
    ]
    if not g["pass"]:
        out.append(
            f"  - A missing leg, an unparsable/NaN value or any failed condition makes the "
            f"grid FAIL: {g['n_failing_or_missing']} condition(s) failed or are missing"
            + (
                f" (first {len(g['failures'])} itemised; the rest are in the JSON record's "
                "per-corner measurements)"
                if g["failures_truncated"]
                else ""
            )
            + "."
        )
        for f in g["failures"][:20]:
            val = "n/a" if f["value"] is None else f"{f['value']:.6g}"
            out.append(
                f"    - {f['corner_id']} (process {f['process']}, {fmt_temp(f['temperature_c'])} C, "
                f"{f['supply_v']:.2f} V) COUT={eng(f['cout_f'])} F ESR={eng(f['esr_ohm'])} ohm "
                f"{f['direction']}: `{f['measurement']}` {f['status']} ({val}"
                + (f"; {f['reason']}" if f["reason"] else "")
                + ")"
            )
    return out


def render_record(record: dict) -> str:
    r = record
    tools = r["tools"]
    tools_line = f"{tools['ngspice']}; {tools['xschem']}; {tools['platform']}"
    lines = render_record_header(r, tools_line)

    # issue #190: the deck is not the whole ngspice input. Name the
    # `.spiceinit` that was in force, so the record says which solver
    # configuration produced these numbers. `.get()` because records minted
    # before #190 have no such field.
    if tools.get("declared"):
        decl = ", ".join(f"{t} {v}" for t, v in tools["declared"].items())
        lines.append(
            f"- **toolchain baseline** (`sim/pdk.json` tools): {decl} — "
            + ("recorded ON baseline" if tools.get("on_baseline") else "recorded on DRIFTED tools")
        )
    if r.get("backend") == "batch":
        lines.extend(render_batch_execution(r))
    elif tools.get("spiceinit_sha256"):
        lines.append(
            f"- **ngspice init settings**: `{tools.get('spiceinit_file', 'sim/spiceinit')}` "
            f"(sha256 `{tools['spiceinit_sha256']}`), copied into the run directory as "
            "`.spiceinit` and read by ngspice alongside each deck; it selects the linear "
            "solver, so reproducing a corner by hand requires it (each corner log embeds "
            "its own copy)"
        )

    matrix = r["matrix"]
    lines.append("- **Corner matrix run**:")
    lines.append(f"  - Process: {', '.join(matrix['process'])}")
    lines.append(
        "  - Temperature: " + ", ".join(f"{fmt_temp(t)} °C" for t in matrix["temperature_c"])
    )
    lines.append("  - Supply: " + ", ".join(f"{v:.2f} V" for v in matrix["supply_v"]))
    lines.append(f"  - {matrix['n_points']} corner point(s) executed")
    axes_product = (
        len(matrix["process"]) * len(matrix["temperature_c"]) * len(matrix["supply_v"])
    )
    if matrix["n_points"] != axes_product:
        lines.append(
            "  - Explicit point list (not the full cross product of the axes above): "
            + ", ".join(f"`{p}`" for p in matrix["point_ids"])
        )
    if matrix["is_subset"]:
        lines.append(f"  - **Subset of the full PVT matrix.** Reason: {matrix['subset_reason']}")
    else:
        lines.append(
            "  - Full PVT matrix declared in `experiment.json` "
            "(−40/27/125 °C × supply corners × process corners)"
        )
    lines.append(f"- **Statistical convention**: {r['experiment']['statistical_convention']}")
    if r.get("window_grid"):
        lines.extend(render_window_grid(r["window_grid"]))

    lines.append("- **Result**:")
    for res in r["corners"]:
        parts = []
        for c in res["measurements"]:
            value = "n/a" if c["value"] is None else f"{c['value']:.6g}{c['unit']}"
            parts.append(f"{c['name']}={value}")
        verdict = "PASS" if res["pass"] else "FAIL"
        detail = "; ".join(parts)
        why = ""
        fails = [c["reason"] for c in res["measurements"] if not c["pass"] and c["reason"]]
        if res.get("solver_diagnostic"):
            fails.append(f"solver diagnostic: {res['solver_diagnostic']}")
        if res.get("execution") == "batch":
            # remote result: no local ngspice exit code exists to report
            fails.extend(res.get("batch_reasons") or [])
        elif res["timed_out"]:
            fails.append(
                "ngspice TIMED OUT — the harness killed it after "
                f"--timeout {res.get('timeout_s', '?')}s"
            )
        elif res.get("killed_by_signal") is not None:
            fails.append(
                f"ngspice was KILLED BY {res['killed_by_signal_name']} "
                f"(exit {res['ngspice_exit']}) after {res.get('elapsed_s', '?')}s — a signal "
                "from OUTSIDE the harness, not a harness timeout; investigate the machine "
                "(OOM killer, session reaper, operator), not --timeout"
            )
        elif res["ngspice_exit"] != 0:
            fails.append(f"ngspice exit {res['ngspice_exit']} (clean nonzero exit, no signal)")
        if fails:
            why = f" — {'; '.join(fails)}"
        lines.append(f"  - {res['corner_id']}: {verdict} ({detail}){why}")
    if r.get("ramp_monotonicity_settings"):
        cfg = r["ramp_monotonicity_settings"]
        lines.append(
            "- **Ramp-monotonicity checker settings** (issue #309; `sim/README.md`, "
            f"\"Startup ramp monotonicity\"): `{json.dumps(cfg, sort_keys=True)}`. Raw "
            "`<corner>.<leg>.trace.dat` files (time, V(VOUT)) are retained beside the "
            "per-corner logs; per-leg sha256, drawdown, worst interval and sampling "
            "resolution are in the machine-readable record."
        )
        for res in r["corners"]:
            for leg in res.get("ramp_monotonicity") or []:
                iv = leg.get("worst_interval_s")
                lines.append(
                    f"  - {res['corner_id']} leg `{leg['leg']}`: {leg['status']}, drawdown "
                    f"{'n/a' if leg['max_drawdown_v'] is None else format(leg['max_drawdown_v'], '.6g') + ' V'}"
                    + (f", worst interval {iv[0]:.6g}-{iv[1]:.6g} s" if iv else "")
                    + ", worst sample gap "
                    + ("n/a" if leg["resolution_s"] is None else f"{leg['resolution_s']:.3g} s")
                )
    for sc in r["spread_checks"]:
        verdict = "PASS" if sc["pass"] else "FAIL"
        lines.append(
            f"  - corner-sensitivity check on `{sc['measurement']}`: {verdict} "
            f"(observed spread {sc['observed_spread']:.6g} over {sc['n']} points, "
            f"required ≥ {sc['min_spread']:g})"
            + (f" — {sc['reason']}" if sc["reason"] else "")
        )
    lines.append(f"  - **Overall: {'PASS' if r['overall_pass'] else 'FAIL'}**")

    lines.append("- **Links**:")
    lines.append(f"  - Testbench: `{r['links']['testbench']}`")
    lines.append(f"  - Netlist snapshot: `{r['links']['netlist_snapshot']}`")
    lines.append(f"  - Raw per-corner logs: `{r['links']['corners_dir']}`")
    for key, path in (r["links"].get("klt_requests") or {}).items():
        lines.append(f"  - klt sim request `{key}`: `{path}`")
    for key, path in (r["links"].get("klt_responses") or {}).items():
        lines.append(f"  - klt sim response `{key}` (raw): `{path}`")
    for key, path in (r["links"].get("request_netlists") or {}).items():
        lines.append(f"  - Request netlist `{key}`: `{path}`")
    lines.append(f"  - Machine-readable record: `{r['links']['json']}`")
    lines.append(f"  - Experiment manifest: `{r['links']['manifest']}`")
    lines.extend(render_record_footer(r, "corner-run.py"))
    return "\n".join(lines)

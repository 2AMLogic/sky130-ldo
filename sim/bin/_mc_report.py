"""Markdown evidence-record rendering for `sim/bin/mc-run.py` (issue #880).

Extracted verbatim from `mc-run.py`: the pure formatting and statistical
decomposition layer that turns a Monte Carlo record dict into `records/<id>.md`
-- nominal-vs-spread decomposition, execution-backend provenance, value
formatting, and the record body. No subprocess, filesystem or PDK calls; the
only external dependencies are Python's `statistics` module and the shared
record header/footer and `WorkerPdkStamp` in `_record_common`.

`mc-run.py` re-exports every public name below, so `mc_run.<name>` keeps
resolving for the CLI call site and test callers unchanged.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import statistics

from _record_common import (
    WorkerPdkStamp,
    render_record_footer,
    render_record_header,
)


def nominal_vs_spread(values: list, limits: dict) -> dict | None:
    """Split one measurement's per-sample values into the in-window
    subpopulation and everything else, so a record can say *why* it failed.

    A statistical (Monte Carlo) row can miss its window two very different
    ways, and the aggregate `k pass / m fail` count cannot tell them apart:

    * **Spread** — the population is one distribution, centred where it
      should be (or not), whose tails simply reach past the window. Then the
      out-of-window samples sit *contiguous* with the in-window tail, a
      fraction of a sigma beyond the edge, and sizing devices for matching
      (or re-centring the nominal point) is the lever that moves them.
    * **A second mode** — most samples regulate and a minority land somewhere
      else entirely, many sigma away with an empty gap in between. Matching
      is then the wrong lever: no plausible sizing change closes a gap that
      is orders of magnitude wider than the distribution's own width.

    Returns `None` when the split is not computable (no two-sided window, or
    fewer than two in-window samples to take a stddev from).
    """
    lo, hi = limits.get("min"), limits.get("max")
    if lo is None or hi is None:
        return None
    vals = [v for v in values if v is not None]
    inside = [v for v in vals if lo <= v <= hi]
    outside = [v for v in vals if not (lo <= v <= hi)]
    if len(inside) < 2:
        return None
    mean = statistics.fmean(inside)
    sd = statistics.stdev(inside)
    centre = (lo + hi) / 2.0
    out = {
        "n_valued": len(vals),
        "n_inside": len(inside),
        "n_outside": len(outside),
        "inside_mean": mean,
        "inside_stddev": sd,
        "window_centre": centre,
        "centre_offset": mean - centre,
        "centre_offset_frac": (mean - centre) / centre if centre else None,
        # How far the *window* edge is from the in-window subpopulation, in
        # that subpopulation's own sigma: the yield this distribution alone
        # would give if nothing else were going on.
        "edge_sigma": (min(mean - lo, hi - mean) / sd) if sd > 0 else None,
        # How far the nearest out-of-window sample is *past* the window edge,
        # in the same sigma. Small (order 1) => contiguous tail => spread.
        # Large => a separate mode => a different mechanism.
        "gap_sigma": None,
        "outside_min": min(outside) if outside else None,
        "outside_max": max(outside) if outside else None,
    }
    if outside and sd > 0:
        out["gap_sigma"] = min((lo - v) if v < lo else (v - hi) for v in outside) / sd
    return out


def render_nominal_vs_spread(nvs: dict) -> list[str]:
    """The `- Nominal-vs-spread decomposition` bullets for one measurement."""
    pct = (
        f"{nvs['centre_offset_frac'] * 100:+.3f} %"
        if nvs["centre_offset_frac"] is not None
        else "n/a"
    )
    lines = [
        "    - Nominal-vs-spread decomposition (computed by `mc-run.py` from the "
        "per-sample values in the klt response — see that function's docstring for "
        "how to read it):"
    ]
    lines.append(
        f"      - in-window subpopulation: n={nvs['n_inside']} of {nvs['n_valued']} "
        f"valued samples, mean={nvs['inside_mean']:.6g}, stddev={nvs['inside_stddev']:.6g}"
    )
    lines.append(
        f"      - nominal (centring) error: mean is {nvs['centre_offset']:+.6g} from the "
        f"window centre {nvs['window_centre']:.6g} ({pct} of centre)"
    )
    if nvs["edge_sigma"] is not None:
        lines.append(
            f"      - spread vs the window: the nearer window edge is "
            f"{nvs['edge_sigma']:.3g}σ from that subpopulation's mean"
        )
    if nvs["n_outside"]:
        gap = (
            f"{nvs['gap_sigma']:.4g}σ past the window edge"
            if nvs["gap_sigma"] is not None
            else "n/a"
        )
        verdict = (
            "contiguous with the in-window tail — reads as **spread** (matching/centring)"
            if nvs["gap_sigma"] is not None and nvs["gap_sigma"] <= 3
            else "**not** contiguous with the in-window tail — reads as a **separate mode**, "
            "i.e. a different mechanism than matching spread"
        )
        lines.append(
            f"      - out-of-window samples: n={nvs['n_outside']}, "
            f"min={nvs['outside_min']:.6g}, max={nvs['outside_max']:.6g}; "
            f"nearest is {gap} — {verdict}"
        )
    else:
        lines.append("      - out-of-window samples: none")
    return lines


def render_execution_backend(record: dict) -> list[str]:
    """`- **Execution backend**: ...` — where the samples actually ran.

    The `- **Tools**:` line above reports *this* machine's toolchain, which is
    the toolchain that ran the samples only for the `local`/`local-parallel`
    backends. On `remote`/`batch` the samples run on someone else's host with
    its own ngspice build, so the record must say so verbatim (and name the
    engine version klt reports from there) rather than letting the local
    version stand as the provenance of a number it did not produce.
    """
    r = record
    backend = r.get("backend", "local-parallel")
    env = (r.get("klt_response") or {}).get("environment") or {}
    engine = env.get("engine", "?")
    engine_version = env.get("engine_version", "?")
    lines = [
        f"- **Execution backend**: `{backend}` — samples executed by "
        f"{engine} {engine_version} as reported by `klt sim`"
        + (
            " (this machine)"
            if backend in ("local", "local-parallel")
            else " **on the remote executor, not this machine**"
        )
    ]
    remote = env.get("remote") if isinstance(env.get("remote"), dict) else {}
    if remote:
        detail = ", ".join(
            f"{k}=`{remote[k]}`"
            for k in ("provider", "job_id", "instance_type", "lifecycle", "region", "elapsed_seconds")
            if remote.get(k) is not None
        )
        lines.append(f"  - Remote job: {detail}")
    if backend in ("remote", "batch"):
        provenance = (r.get("klt_response") or {}).get("provenance") or {}
        version = (provenance.get("pdk") or {}).get("version") or "unavailable"
        lines.append(f"  - submitter klt provenance.pdk.version `{version}`")
        lines.append(f"  - {WorkerPdkStamp(remote).describe()}")
    return lines


def fmt_or_na(value, label: str) -> str:
    """`label=<6sig>` for a real number, `label=n/a` for a missing one."""
    return f"{label}=n/a" if value is None else f"{label}={value:.6g}"


def render_record(record: dict) -> str:
    r = record
    resp = r["klt_response"]
    tools = r["tools"]
    tools_line = (
        f"{tools['ngspice']}; {tools['xschem']}; klt {r['klt_version']}; {tools['platform']}"
        f"; klt sim backend `{r.get('backend', 'local-parallel')}`"
    )
    lines = render_record_header(r, tools_line)
    lines.extend(render_execution_backend(r))

    corner = r["mc_corner"]
    lines.append("- **Corner matrix run**:")
    lines.append(
        f"  - Single mismatch-enabled point (not a PVT sweep — see Statistical "
        f"convention below): process `{corner['process']}`, {corner.get('temperature_c', 27)} °C"
        + (f", vsup default {corner['vsup']} V" if corner.get("vsup") is not None else "")
    )
    lines.append(
        "  - **Not the full PVT matrix** — a Monte Carlo mismatch run samples device "
        "variation at one representative process/temperature/supply point per run, "
        "orthogonal to the PVT axis corner-run.py sweeps; see `sim/README.md`."
    )
    patch = r.get("netlist_patch")
    if patch:
        lines.append(
            f"- **Deliberate netlist degradation** (`netlist_patch`, purpose "
            f"`{patch['purpose']}`): **this record's deck is intentionally broken.** "
            "It is not a claim about the design as designed; it exists so a "
            "statistic can be shown to reject a known-bad variant."
        )
        lines.append(f"  - Rationale: {patch['rationale']}")
        for sub in patch["substitutions"]:
            lines.append(
                f"  - Substitution ({sub['count']} occurrence(s), asserted): "
                f"`{sub['match']}` → `{sub['replace']}`"
            )
        lines.append(
            f"  - Netlisted deck sha256 before the patch: "
            f"`{patch['netlist_sha256_before']}`; after (what ran, and what the "
            f"netlist snapshot below contains): `{patch['netlist_sha256_after']}`"
        )
    mc = r["monte_carlo_request"]
    lines.append(
        f"- **Statistical convention**: N={mc['n']} Monte Carlo samples, "
        f"vary=`{mc['vary']}`, seed=`{mc['seed']}` (klt sim's SHA-256-derived, "
        f"reproducible seed contract — same seed reproduces the same sample "
        f"sequence), k_sigma={mc['k_sigma']} (mean ± k·stddev limit-window check)"
    )

    lines.append("- **Result**:")
    lines.append(f"  - klt sim aggregate status: **{resp['status'].upper()}** "
                  f"({resp['passed']} pass / {resp['failed']} fail / {resp['errored']} error "
                  f"of {resp['corner_count']} samples)")
    for meas in resp.get("measurements", []):
        mcstat = meas.get("monte_carlo") or {}
        limits = meas.get("limits") or {}
        lim_str = ", ".join(
            f"{k}={v:g}" for k, v in (("min", limits.get("min")), ("max", limits.get("max"))) if v is not None
        )
        lines.append(
            f"  - `{meas['name']}` ({meas['unit']}, limits: {lim_str or 'none'}): "
            f"**{meas['status'].upper()}**"
        )
        if mcstat:
            # Every statistic here can legitimately be absent, and a missing one
            # must not cost the whole record (the raw klt response is already on
            # disk by the time this renders, but the .md/.json record is not):
            # `stddev` is `null` for a single-sample run, and `sigma_window`'s
            # `margin` is `null` for an **unbounded** measurement -- a `.meas`
            # card declared with no `limits`, i.e. a diagnostic node dump that
            # klt still computes a distribution for but has no window to take a
            # margin against (added by sim/mc-ic-screen-*'s node dumps, #164).
            # Same convention as the `worst_case` line below.
            lines.append(
                f"    - n={mcstat['n']} (errored={mcstat['errored']}), "
                + ", ".join(
                    fmt_or_na(mcstat.get(k), k) for k in ("mean", "stddev", "min", "max")
                )
            )
            q = mcstat.get("quantiles") or {}
            if q:
                lines.append(
                    "    - quantiles: " + ", ".join(fmt_or_na(v, k) for k, v in q.items())
                )
            sw = mcstat.get("sigma_window")
            if sw:
                margin = (
                    "margin n/a — measurement declared with no limits, so there is no "
                    "window to take a margin against"
                    if sw.get("margin") is None
                    else f"margin {sw['margin']:.6g}"
                )
                edge = ", ".join(
                    "n/a" if sw.get(k) is None else f"{sw[k]:.6g}" for k in ("low", "high")
                )
                lines.append(
                    f"    - sigma_window (k={sw['k']:g}): [{edge}] "
                    f"— **{str(sw.get('status')).upper()}** ({margin})"
                )
        per_sample = [
            m["value"]
            for c in resp.get("corners", [])
            for m in c.get("measurements", [])
            if m.get("name") == meas["name"]
        ]
        nvs = nominal_vs_spread(per_sample, limits)
        if nvs:
            lines.extend(render_nominal_vs_spread(nvs))
        wc = meas.get("worst_case") or {}
        if wc:
            # An errored sample has no value/margin at all -- klt reports it as the
            # worst case with `null` fields. Render that honestly instead of
            # crashing the record writer (a crash loses the whole record even
            # though the raw klt response has already been written to disk).
            lines.append(
                f"    - worst single sample: `{wc['corner_id']}` "
                + fmt_or_na(wc.get("value"), "value")
                + " "
                + fmt_or_na(wc.get("margin"), "margin")
                + (
                    " — this sample **errored** (no measurement produced); see the raw "
                    "klt response for its diagnostics"
                    if wc.get("value") is None
                    else ""
                )
            )

    fam = (resp.get("environment", {}).get("monte_carlo") or {}).get("family_mismatch") or []
    if fam:
        lines.append("  - Per-family mismatch-activity report (klt sim, from the netlist's own "
                      "device instances):")
        for f in fam:
            active = "unconfirmed" if f["active"] is None else ("ACTIVE" if f["active"] else "inactive")
            lines.append(f"    - `{f['family']}`: {active} — {f['note']}")

    lines.append(f"  - **Overall: {resp['status'].upper()}**")

    lines.append("- **Links**:")
    lines.append(f"  - Testbench: `{r['links']['testbench']}`")
    lines.append(f"  - Netlist snapshot (klt-sim-ready): `{r['links']['netlist_snapshot']}`")
    lines.append(f"  - klt sim request: `{r['links']['klt_request']}`")
    lines.append(f"  - klt sim response (raw, full per-sample data): `{r['links']['klt_response']}`")
    lines.append(f"  - Machine-readable record: `{r['links']['json']}`")
    lines.append(f"  - Experiment manifest: `{r['links']['manifest']}`")
    lines.extend(render_record_footer(r, "mc-run.py"))
    return "\n".join(lines)

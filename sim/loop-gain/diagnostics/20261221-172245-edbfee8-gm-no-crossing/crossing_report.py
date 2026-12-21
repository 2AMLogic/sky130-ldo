#!/usr/bin/env python3
"""Issue #1011 -- recompute this record's numbers from its committed files.

Reads `campaign.json` and, per leg, the fleet's `report.json` and the
`complex_vectors.json` sidecar (complex `v(xldo.fb)` and `v(xldo.lg_den)` of the AC
sweep), forms the loop gain `T = v(fb) / v(lg_den)`, and classifies it with the
#360 extractor (`crossing_extract.py`, reused unedited). Writes `results.json`
and `tables.md` into the directory it is given. Pure python, no simulator.

A leg is `graded` only when klt's own `gain_margin_db` exists on the production
sweep: that is the existing rule. Every other leg is `unresolved`. Nothing here
turns a missing gain margin into a number, an infinity or a pass.

    python3 -I crossing_report.py                 # a fresh, uncommitted run directory
    python3 -I crossing_report.py "$copy"         # a scratch copy of a committed record
"""

from __future__ import annotations

import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXTRACTOR = HERE.parent / "20261011-170000-3a48429-missing-crossing" / "crossing_extract.py"
NUM, DEN = "v(xldo.fb)", "v(xldo.lg_den)"
# Half-widths, in degrees about the negative real axis, of the sectors reported.
SECTORS_DEG = (45, 30, 20, 10)
# The control that differs from a subject leg in ESR alone.
TWIN_ESR = "10m"
HF_FROM_HZ = 1e6
SIG_DIGITS = 9


def load_extractor(path=EXTRACTOR):
    spec = importlib.util.spec_from_file_location("crossing_extract_360", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def read_sidecar(data, num=NUM, den=DEN):
    """`(freq, re, im)` of `T = num / den` from a klt `complex_vectors.json` object.

    Raises ValueError rather than return a partial or non-finite response.
    """
    freq = data.get("frequency_hz")
    if not isinstance(freq, list) or len(freq) < 3:
        raise ValueError("frequency_hz is missing or shorter than 3 points")
    if not all(_finite(f) and f > 0 for f in freq):
        raise ValueError("frequency_hz has a non-finite or non-positive sample")
    if any(a >= b for a, b in zip(freq, freq[1:], strict=False)):
        raise ValueError("frequency_hz is not strictly increasing")
    vectors = {str(k).lower(): v for k, v in (data.get("data") or {}).items()}
    cols = []
    for name in (num, den):
        vec = vectors.get(name.lower())
        if not isinstance(vec, dict):
            raise ValueError(f"vector {name} is missing")
        re_, im_ = vec.get("real"), vec.get("imag")
        if not (isinstance(re_, list) and isinstance(im_, list)):
            raise ValueError(f"vector {name} has no real/imag arrays")
        if not len(re_) == len(im_) == len(freq):
            raise ValueError(f"vector {name} does not match the frequency grid")
        if not all(_finite(x) for x in re_ + im_):
            raise ValueError(f"vector {name} has a non-finite sample")
        cols.append([complex(r, i) for r, i in zip(re_, im_, strict=True)])
    if any(d == 0 for d in cols[1]):
        raise ValueError(f"denominator {den} is zero at a sample")
    t = [n / d for n, d in zip(*cols, strict=True)]
    return list(freq), [z.real for z in t], [z.imag for z in t]


def truncate(freq, re_, im_, f_max):
    """The samples at or below `f_max` (with a relative float tolerance)."""
    n = sum(1 for f in freq if f <= f_max * (1 + 1e-9))
    return freq[:n], re_[:n], im_[:n]


def axis_angle_deg(re_, im_):
    """Angle between T and the negative real axis, 0..180 deg; independent of unwrapping."""
    return 180.0 - abs(math.degrees(math.atan2(im_, re_)))


def quantities(freq, re_, im_, ce):
    """Measured quantities a reviewer needs for a leg, whether or not a crossing exists."""
    gain = [ce.db(r, i) for r, i in zip(re_, im_, strict=True)]
    angle = [axis_angle_deg(r, i) for r, i in zip(re_, im_, strict=True)]
    dist = [math.hypot(1.0 + r, i) for r, i in zip(re_, im_, strict=True)]
    k = min(range(len(freq)), key=angle.__getitem__)
    j = min(range(len(freq)), key=dist.__getitem__)
    out = {
        "closest_approach_to_axis": {
            "angle_deg": angle[k],
            "f_hz": freq[k],
            "gain_db": gain[k],
        },
        "vector_margin": {
            "min_abs_one_plus_t": dist[j],
            "f_hz": freq[j],
            "sensitivity_peak_db": -20.0 * math.log10(dist[j]) if dist[j] > 0 else None,
        },
        "sectors": {},
    }
    for half in SECTORS_DEG:
        idx = [q for q in range(len(freq)) if angle[q] <= half]
        out["sectors"][str(half)] = (
            {
                "n_samples": len(idx),
                "f_lo_hz": freq[idx[0]],
                "f_hi_hz": freq[idx[-1]],
                "max_gain_db": max(gain[q] for q in idx),
                "min_gain_db": min(gain[q] for q in idx),
            }
            if idx
            else {"n_samples": 0}
        )
    hf = [q for q in range(len(freq)) if freq[q] >= HF_FROM_HZ]
    if hf:
        m = max(hf, key=gain.__getitem__)
        out["high_frequency"] = {
            "from_hz": HF_FROM_HZ,
            "max_gain_db": gain[m],
            "f_hz": freq[m],
            "axis_angle_deg": angle[m],
        }
    return out


def klt_view(report):
    """What klt reported for the single corner of one request."""
    remote = (report.get("environment") or {}).get("remote") or {}
    corners = report.get("corners") or []
    view = {
        "job_id": remote.get("job_id"),
        "runner_klt_version": remote.get("runner_klt_version"),
        "client_klt_version": remote.get("client_klt_version"),
        "runner_compatibility": remote.get("runner_compatibility"),
        "job_state": remote.get("state"),
        "runner_exit_code": remote.get("exit_code"),
        "instance_type": remote.get("instance_type"),
        "capacity_wait": remote.get("capacity_wait"),
        "engine_version": (report.get("environment") or {}).get("engine_version"),
        "worker_pdk_stamp": (((remote.get("worker_environment") or {}).get("pdk")) or {}).get(
            "stamp_text"
        ),
    }
    if len(corners) != 1:
        view["corner_status"] = None
        view["measurements"] = {}
        view["error_diagnostics"] = [f"expected one corner, found {len(corners)}"]
        return view
    corner = corners[0]
    view["corner_status"] = corner.get("status")
    view["measurements"] = {
        m["name"]: m.get("value") if m.get("status") == "pass" and _finite(m.get("value")) else None
        for m in corner.get("measurements", [])
    }
    view["error_diagnostics"] = [
        d.get("message") or d.get("code") or "error diagnostic"
        for d in corner.get("diagnostics", [])
        if d.get("severity") == "error"
    ]
    view["info_diagnostics"] = [
        d.get("code") for d in corner.get("diagnostics", []) if d.get("severity") != "error"
    ]
    return view


def response_view(res):
    """The #360 extractor's verdict, without its per-crossing arrays."""
    axis = res["negative_axis_crossings"]
    return {
        "status": res["status"],
        "gm_supported": res["gm_supported"],
        "n_points": res["n_points"],
        "f_min_hz": res["f_min_hz"],
        "f_max_hz": res["f_max_hz"],
        "pm_deg": res["pm_deg"],
        "crossover_hz": res["crossover_hz"],
        "n_unity_crossings": len(res["unity_crossings"]),
        "n_negative_axis_crossings": len(axis),
        "gm_db": res["gm_db"],
        "gm_crossing_hz": res["gm_crossing_hz"],
        "worst_gm_db": res["worst_gm_db"],
        "legacy_gm_db": res["legacy_gm_db"],
        "any_notch_like_crossing": res["any_notch_like_crossing"],
        "max_adjacent_phase_step_deg": axis[0]["max_adjacent_phase_step_deg"] if axis else None,
        "dc_gain_db": res["dc_gain_db"],
        "min_phase_deg": res["min_phase_deg"],
        "f_at_min_phase_hz": res["f_at_min_phase_hz"],
        "end_gain_db": res["end_gain_db"],
        "end_phase_deg": res["end_phase_deg"],
        "end_phase_slope_deg_per_dec": res.get("end_phase_slope_deg_per_dec"),
        "extrapolated_decades_to_axis": res.get("extrapolated_decades_to_axis"),
    }


def outcome(klt, gm_min):
    """`graded` under the existing rule (klt's `gain_margin_db` exists), else `unresolved`."""
    gm = (klt or {}).get("measurements", {}).get("gm")
    if klt and klt.get("corner_status") in ("pass", "fail") and gm is not None:
        return {"outcome": "graded", "gm_db": gm, "meets_gm_min": gm >= gm_min}
    reason = "; ".join((klt or {}).get("error_diagnostics") or []) or "no valid klt gain margin"
    return {"outcome": "unresolved", "gm_db": None, "meets_gm_min": None, "reason": reason}


def rounded(obj):
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return repr(obj)
        return float(f"{obj:.{SIG_DIGITS}g}")
    if isinstance(obj, dict):
        return {k: rounded(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rounded(v) for v in obj]
    return obj


def load_json(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def analyze_leg(record, leg, ce):
    row = dict(leg)
    rdir = record / "responses" / leg["key"]
    report = load_json(rdir / "report.json") or load_json(rdir / "klt.stdout")
    if report is None or "corners" not in report:
        row["error"] = "no batch response"
        return row, None
    row["klt"] = klt_view(report)
    sidecars = sorted(rdir.glob("*/complex_vectors.json"))
    if len(sidecars) != 1:
        row["error"] = f"expected one complex_vectors.json, found {len(sidecars)}"
        return row, None
    try:
        resp = read_sidecar(load_json(sidecars[0]) or {})
    except ValueError as exc:
        row["error"] = f"complex response unusable: {exc}"
        return row, None
    row["sidecar"] = str(sidecars[0].relative_to(record))
    row["response"] = response_view(ce.analyze(*resp))
    row["quantities"] = quantities(*resp, ce)
    return row, resp


def analyze(record, ce=None):
    ce = ce or load_extractor()
    meta = json.loads((record / "campaign.json").read_text())
    gm_min = meta["thresholds"]["gm_min_db"]
    rows, resp = {}, {}
    for leg in meta["legs"]:
        rows[leg["key"]], resp[leg["key"]] = analyze_leg(record, leg, ce)

    def leg_of(esr, load, sweep):
        return next(
            (r for r in rows.values() if (r["esr"], r["load"], r["sweep"]) == (esr, load, sweep)),
            {},
        )

    subject = []
    for prod in (r for r in rows.values() if r["role"] == "subject" and r["sweep"] == "prod"):
        ext = leg_of(prod["esr"], prod["load"], "ext")
        entry = {
            "load": prod["load"],
            "esr": prod["esr"],
            "cap": prod["cap"],
            **outcome(prod.get("klt"), gm_min),
            "klt_job_prod": (prod.get("klt") or {}).get("job_id"),
            "klt_job_ext": (ext.get("klt") or {}).get("job_id"),
            "response_status_prod": (prod.get("response") or {}).get("status"),
            "response_status_ext": (ext.get("response") or {}).get("status"),
        }
        a, b = resp[prod["key"]], resp.get(ext.get("key"))
        twin = leg_of(TWIN_ESR, prod["load"], "prod")
        fx = (twin.get("response") or {}).get("gm_crossing_hz")
        if a and fx:
            # The subject leg at the sample nearest the frequency where its twin crosses the axis.
            n = min(range(len(a[0])), key=lambda q: abs(math.log10(a[0][q] / fx)))
            entry["twin"] = {
                "key": twin["key"],
                "klt_gm_db": twin["klt"]["measurements"].get("gm"),
                "pm_deg": twin["klt"]["measurements"].get("pm"),
                "min_abs_one_plus_t": twin["quantities"]["vector_margin"]["min_abs_one_plus_t"],
                "axis_crossing_hz": fx,
                "subject_sample_hz": a[0][n],
                "subject_gain_db": ce.db(a[1][n], a[2][n]),
                "subject_axis_angle_deg": axis_angle_deg(a[1][n], a[2][n]),
            }
        if a and b:
            cut = truncate(*b, a[0][-1])
            if len(cut[0]) == len(a[0]):
                entry["ext_vs_prod_max_abs_delta_t"] = max(
                    math.hypot(r1 - r2, i1 - i2)
                    for r1, i1, r2, i2 in zip(a[1], a[2], cut[1], cut[2], strict=True)
                )
                entry["ext_vs_prod_max_rel_delta_f"] = max(
                    abs(f1 - f2) / f1 for f1, f2 in zip(a[0], cut[0], strict=True)
                )
            else:
                entry["ext_vs_prod_grid_mismatch"] = [len(a[0]), len(cut[0])]
        subject.append(entry)

    controls = []
    for r in (r for r in rows.values() if r["role"] != "subject"):
        klt_gm = (r.get("klt") or {}).get("measurements", {}).get("gm")
        res = r.get("response") or {}
        entry = {
            "key": r["key"],
            "role": r["role"],
            "esr": r["esr"],
            "load": r["load"],
            "klt_gm_db": klt_gm,
            "response_status": res.get("status"),
            "response_gm_db": res.get("gm_db"),
            "response_legacy_gm_db": res.get("legacy_gm_db"),
            "notch_like": res.get("any_notch_like_crossing"),
        }
        if klt_gm is not None and res.get("gm_db") is not None:
            entry["klt_minus_response_gm_db"] = klt_gm - res["gm_db"]
        if klt_gm is not None and res.get("legacy_gm_db") is not None:
            entry["klt_minus_legacy_gm_db"] = klt_gm - res["legacy_gm_db"]
        controls.append(entry)

    op = {"key": meta["op_key"]}
    report = load_json(record / "responses" / meta["op_key"] / "report.json")
    if report and len(report.get("corners") or []) == 1:
        view = klt_view(report)
        op.update(
            job_id=view["job_id"],
            corner_status=view["corner_status"],
            error_diagnostics=view["error_diagnostics"],
            vout_v={
                name[len("op_") : -len(".vout")]: value
                for name, value in view["measurements"].items()
                if name.startswith("op_") and name.endswith(".vout")
            },
        )
    else:
        op["error"] = "no batch response"

    return rounded(
        {
            "issue": meta["issue"],
            "dut_sha": meta["dut_sha"],
            "condition": meta["condition"],
            "thresholds": meta["thresholds"],
            "sweeps": meta["sweeps"],
            "sectors_deg": list(SECTORS_DEG),
            "legs": list(rows.values()),
            "subject": subject,
            "controls": controls,
            "operating_point": op,
            "submit_errors": meta.get("errors", {}),
        }
    )


def f2(x, unit=""):
    return "—" if x is None else f"{x:.2f}{unit}"


def hz(x):
    if x is None:
        return "—"
    for scale, unit in ((1e9, "GHz"), (1e6, "MHz"), (1e3, "kHz")):
        if x >= scale:
            return f"{x / scale:.3g} {unit}"
    return f"{x:.3g} Hz"


def render(res):
    cond = res["condition"]
    gm_min = res["thresholds"]["gm_min_db"]
    out = [
        "# Gain margin where the loop phase has no −180° crossing (issue #1011)",
        "",
        f"Baseline, {cond['process']} / {cond['temperature_c']:g} °C / "
        f"{cond['supply_v']:.2f} V, C_OUT 4.7 µF. Generated by `crossing_report.py` "
        "from `campaign.json` and `responses/`; do not edit by hand.",
        "",
        "## Outcome per subject leg",
        "",
        f"Existing rule: klt `gain_margin_db` on the production sweep, graded against "
        f"GM ≥ {gm_min:g} dB. A leg without that number is unresolved, never a pass.",
        "",
        "| ESR / load | Outcome | GM (dB) | Response status, production sweep | "
        "Response status, extended sweep | Batch jobs (production, extended) |",
        "|---|---|---:|---|---|---|",
    ]
    for s in res["subject"]:
        verdict = s["outcome"]
        if verdict == "graded":
            verdict += " — " + ("meets" if s["meets_gm_min"] else "fails") + f" GM ≥ {gm_min:g} dB"
        out.append(
            f"| {s['esr']}Ω / {s['load']} | {verdict} | {f2(s['gm_db'])} | "
            f"`{s['response_status_prod']}` | `{s['response_status_ext']}` | "
            f"`{s['klt_job_prod']}`, `{s['klt_job_ext']}` |"
        )
    out += [
        "",
        "## Every measured leg",
        "",
        "PM, f_c and klt GM are klt's `transfer` metrics. Response status and response GM "
        "come from the committed complex response through the #360 extractor "
        "(negative-real-axis crossing, first crossing).",
        "",
        "| Role | ESR / load | Sweep | klt corner | PM (°) | f_c | klt GM (dB) | "
        "Response status | Axis crossings | Response GM (dB) | Notch-like | Batch job |",
        "|---|---|---|---|---:|---:|---:|---|---:|---:|---|---|",
    ]
    for r in res["legs"]:
        if "error" in r and "klt" not in r:
            out.append(
                f"| {r['role']} | {r['esr']}Ω / {r['load']} | {r['sweep']} | "
                f"NOT MEASURED ({r['error']}) | — | — | — | — | — | — | — | — |"
            )
            continue
        k, m = r["klt"], r["klt"]["measurements"]
        a = r.get("response") or {}
        notch = a.get("any_notch_like_crossing")
        out.append(
            f"| {r['role']} | {r['esr']}Ω / {r['load']} | {r['sweep']} | {k['corner_status']} | "
            f"{f2(m.get('pm'))} | {hz(m.get('fc'))} | {f2(m.get('gm'))} | "
            f"`{a.get('status', r.get('error'))}` | {a.get('n_negative_axis_crossings', '—')} | "
            f"{f2(a.get('gm_db'))} | {'—' if notch is None else ('yes' if notch else 'no')} | "
            f"`{k['job_id']}` |"
        )
    out += [
        "",
        "## Controls: klt gain margin against the response-level value",
        "",
        "`legacy` is the extractor's reading of the same definition klt uses (first downward "
        "−180° crossing of the unwrapped phase, gain interpolated in log f). `axis` "
        "interpolates Re/Im linearly to the negative real axis.",
        "",
        "| ESR / load | klt GM (dB) | Legacy GM (dB) | klt − legacy (dB) | "
        "Axis GM (dB) | klt − axis (dB) | Notch-like |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for c in res["controls"]:
        delta_l, delta_a = c.get("klt_minus_legacy_gm_db"), c.get("klt_minus_response_gm_db")
        out.append(
            f"| {c['esr']}Ω / {c['load']} | {f2(c['klt_gm_db'])} | "
            f"{f2(c['response_legacy_gm_db'])} | "
            f"{'—' if delta_l is None else f'{delta_l:+.4f}'} | {f2(c['response_gm_db'])} | "
            f"{'—' if delta_a is None else f'{delta_a:+.2f}'} | "
            f"{'—' if c['notch_like'] is None else ('yes' if c['notch_like'] else 'no')} |"
        )
    out += [
        "",
        "## Measured quantities for the legs",
        "",
        "Closest approach is the smallest angle between T and the negative real axis at any "
        "sample, with the frequency and |T| there. Vector margin is the smallest |1 + T|; "
        "its reciprocal is the sensitivity peak. End of sweep is the last sample.",
        "",
        "| Role | ESR / load | Sweep | Closest approach to the axis | Vector margin (min \\|1+T\\|) | "
        "Sensitivity peak (dB) | End of sweep \\|T\\| / phase | Decades to the axis at the end slope | "
        f"Max \\|T\\| above {hz(HF_FROM_HZ)} |",
        "|---|---|---|---|---|---:|---|---:|---|",
    ]
    for r in res["legs"]:
        if "quantities" not in r:
            continue
        q, a = r["quantities"], r["response"]
        ca, vm, hf = q["closest_approach_to_axis"], q["vector_margin"], q.get("high_frequency")
        decades = a.get("extrapolated_decades_to_axis")
        out.append(
            f"| {r['role']} | {r['esr']}Ω / {r['load']} | {r['sweep']} | "
            f"{ca['angle_deg']:.2f}° at {hz(ca['f_hz'])}, {ca['gain_db']:+.2f} dB | "
            f"{vm['min_abs_one_plus_t']:.3f} at {hz(vm['f_hz'])} | "
            f"{f2(vm['sensitivity_peak_db'])} | "
            f"{a['end_gain_db']:+.2f} dB / {a['end_phase_deg']:.1f}° | "
            f"{'—' if not isinstance(decades, float) else f'{decades:.1f}'} | "
            + (
                f"{hf['max_gain_db']:+.2f} dB at {hz(hf['f_hz'])}, "
                f"{hf['axis_angle_deg']:.1f}° from the axis |"
                if hf
                else "— |"
            )
        )
    out += [
        "",
        "## Loop gain inside sectors about the negative real axis",
        "",
        "For each half-width, the frequency span of the samples whose T lies within that "
        "angle of the negative real axis and the range of |T| over them, as extrema over the "
        "sampled frequencies. Samples above 0 dB inside a sector do not place the unity "
        "crossing there: sector membership at unity crossover is decided by the phase at "
        "that crossing, which these ranges do not report.",
        "",
        "| Role | ESR / load | Sweep | "
        + " | ".join(f"Within {h}°" for h in res["sectors_deg"])
        + " |",
        "|---|---|---|" + "---|" * len(res["sectors_deg"]),
    ]
    for r in res["legs"]:
        if "quantities" not in r:
            continue
        cells = []
        for h in res["sectors_deg"]:
            s = r["quantities"]["sectors"][str(h)]
            cells.append(
                "none"
                if not s["n_samples"]
                else f"{hz(s['f_lo_hz'])} – {hz(s['f_hi_hz'])}: "
                f"{s['max_gain_db']:+.1f} to {s['min_gain_db']:+.1f} dB"
            )
        out.append(
            f"| {r['role']} | {r['esr']}Ω / {r['load']} | {r['sweep']} | " + " | ".join(cells) + " |"
        )
    out += [
        "",
        "## Subject legs beside the controls that differ in ESR alone",
        "",
        "Same load, production sweep. The last column is the subject leg's own T at the "
        "sample nearest the frequency where its control crosses the negative real axis.",
        "",
        "| Load | PM (°), subject / control | min \\|1+T\\|, subject / control | "
        "klt GM (dB), subject / control | Control's axis crossing | Subject leg there |",
        "|---|---|---|---|---:|---|",
    ]
    for s in res["subject"]:
        t = s.get("twin")
        if not t:
            out.append(f"| {s['load']} | — | — | — | — | no control measured |")
            continue
        leg = next(
            r for r in res["legs"] if r["role"] == "subject" and r["sweep"] == "prod"
            and r["load"] == s["load"]
        )
        out.append(
            f"| {s['load']} | {f2(leg['klt']['measurements'].get('pm'))} / {f2(t['pm_deg'])} | "
            f"{leg['quantities']['vector_margin']['min_abs_one_plus_t']:.3f} / "
            f"{t['min_abs_one_plus_t']:.3f} | {f2(s['gm_db'])} / {f2(t['klt_gm_db'])} | "
            f"{hz(t['axis_crossing_hz'])} | {t['subject_gain_db']:+.2f} dB, "
            f"{t['subject_axis_angle_deg']:.1f}° from the axis |"
        )
    out += [
        "",
        "## Extended sweep against the production sweep",
        "",
        "Each subject leg was measured by two batch jobs. The extended response, cut at the "
        "production sweep's last frequency, is compared sample by sample with the production "
        "response.",
        "",
        "| ESR / load | Largest \\|ΔT\\| on the shared grid | Largest relative Δf |",
        "|---|---:|---:|",
    ]
    for s in res["subject"]:
        if "ext_vs_prod_max_abs_delta_t" in s:
            out.append(
                f"| {s['esr']}Ω / {s['load']} | {s['ext_vs_prod_max_abs_delta_t']:.3g} | "
                f"{s['ext_vs_prod_max_rel_delta_f']:.3g} |"
            )
        else:
            out.append(f"| {s['esr']}Ω / {s['load']} | not comparable | — |")
    op = res["operating_point"]
    out += ["", "## Companion operating point", ""]
    if "vout_v" in op:
        out += [
            f"Batch job `{op['job_id']}`, corner `{op['corner_status']}`.",
            "",
            "| Load | VOUT (V) |",
            "|---|---:|",
            *(
                f"| {load} | {'—' if v is None else f'{v:.4f}'} |"
                for load, v in op["vout_v"].items()
            ),
        ]
    else:
        out.append(f"NOT MEASURED ({op.get('error')}).")
    if res["submit_errors"]:
        out += ["", "## Refused or failed submissions", ""]
        out += [f"- `{k}`: {v.splitlines()[0][:300]}" for k, v in res["submit_errors"].items()]
    return "\n".join(out) + "\n"


def tracked(record):
    """True when `record` is a committed run directory (append-only evidence)."""
    try:
        cmd = ["git", "-C", str(record), "ls-files", "--error-unmatch", "campaign.json"]
        return subprocess.run(cmd, capture_output=True).returncode == 0
    except OSError:
        return False


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    record = Path(args[0]).resolve() if args else HERE
    if tracked(record):
        sys.exit(
            "this record is committed (append-only); replay it on a scratch copy: "
            'cp -r <record>/. "$tmp/" && python3 -I crossing_report.py "$tmp"'
        )
    res = analyze(record)
    (record / "results.json").write_text(json.dumps(res, indent=1) + "\n")
    (record / "tables.md").write_text(render(res))
    for s in res["subject"]:
        print(f"{s['cap']} / {s['esr']} / {s['load']}: {s['outcome']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

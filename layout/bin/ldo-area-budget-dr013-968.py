#!/usr/bin/env python3
"""Core-area budget for the issue #968 high-VIN Iq bias candidate, by the DR-013 method.

Same method as `layout/bin/ldo-area-budget-dr013.py` (#467), which it loads and
does not edit: the #459 four-capacitor inputs (`layout/bin/ldo-area-budget-4cap.py`),
the measured MOS domain and resistor-bank rectangle, and `R_BIAS` charged the
full-width strip of the #459 N=4 fold's height plus a 2 um gap -- an upper bound
for any single straight body that fits the rectangle's width. Only the candidate
differs:

  * DR-013 (#467): `res_xhigh_po` W=0.42 L=211, matched to the design of record
    at 27 C; `M_BIASN2` W=4 (1:1 mirror).
  * #968: `res_xhigh_po` W=0.35 L=370 (2.24 x the DR-013 body in the executed
    model: 2 x for the 1:2 mirror, the rest aimed at the ff/125 C shift),
    `M_BIASN2` = two unit copies (mult=2). Still ONE straight body: the
    resistance per unit length rises by the width ratio 0.364 / 0.294, so the
    longer body still fits the 439.48 um core width. No fold, so #263's fold
    gates (M1/M2, joint equivalence) have nothing to compare.

Writes a NEW study directory `layout/area-study/<record-id>/` (`budget.json`,
`report.md`). No layout is drawn, no simulation is run. GEOMETRIC ESTIMATE only:
no DRC/LVS/PEX on a full core; W=0.35 um is `res_xhigh_po`'s minimum rule width
(the PDK ships a `sky130_fd_pr__res_xhigh_po_0p35` cell) but is not DRC-checked
for this device here. The `< 0.1 mm^2` limit is a read-only constant.

Standard library only. Usage:
    python3 layout/bin/ldo-area-budget-dr013-968.py [--record-id ID]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("budget_dr013", HERE / "ldo-area-budget-dr013.py")
dr013 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dr013)

REPO = dr013.REPO
b4 = dr013.b4
# The #968 candidate; its sizing and where the Iq ledger shows it landing are in
# sim/bias-retopo/20261207-highvin-iq-968/record.md.
CAND_W_UM = 0.35
CAND_L_UM = 370.0
# Body of `sky130_fd_pr__res_xhigh_po` in the pinned combined library
# (libs.tech/combined/models_resistors.spice): rbody0 = rsheet * leff / (weff
# - 0.0672 * max(0.69 - w, 0)), leff = l - 0.0592, weff = w - 0.056 (+ 2 sw_polycd,
# zero at tt). The last term is the model's current-crowding correction for
# W < 0.69 um; it makes W = 0.35 about 8.5 % higher-resistive per unit length
# than the plain sheet-resistance ratio. Checked against a resistor-only probe
# (sim/bias-retopo/20261207-highvin-iq-968/res-tcr-probe): 2731 / 1220 kohm at
# tt/27C for the two bodies below against 2729 / 1220 by this formula (the
# probe includes the two ~0.1 kohm heads; 2728.7 by this formula). The same probe shows the executed
# model gives this flavour no temperature dependence (125 C / 27 C = 1.0000),
# although its `resbody` model card declares tc1 = -1.47e-3; the record names it.
XHIGH_RSHEET = 2000.0
XHIGH_W_OFF = 0.056
XHIGH_L_OFF = 0.0592
XHIGH_CROWDING = 0.0672


def body_kohm(w: float, l: float) -> float:
    """Body resistance of one `res_xhigh_po` body (the two ~0.1 kohm heads excluded)."""
    return XHIGH_RSHEET * (l - XHIGH_L_OFF) / (w - XHIGH_W_OFF - XHIGH_CROWDING * max(0.69 - w, 0.0)) / 1000.0


def build() -> dict:
    base = b4.build()
    H = base["rectangle"]["height_um"]
    rect_w = base["rectangle"]["width_um"]
    n4 = base["resistors"]["r_bias_n4_strip"]
    body_w = CAND_L_UM + b4.SEG_OVERHEAD_UM
    if body_w > rect_w:
        raise SystemExit("candidate R_BIAS body wider than the core rectangle")
    strip_h = n4["height_um"]
    strip_um2 = n4["added_area_um2"]
    rect_um2 = base["rectangle"]["with_rbias_n4_strip_um2"]
    return {
        "schema_version": 1, "issue": 968, "decision_record": "DR-013",
        "method": "layout/bin/ldo-area-budget-dr013.py (issue #467) inputs and strip charge; only the candidate differs",
        "limit_um2": b4.LIMIT_UM2, "limit_comparison": "area < limit (strict); target unchanged, read only",
        "candidate": {
            "r_bias": "res_xhigh_po W=%g L=%g (single straight body, no fold)" % (CAND_W_UM, CAND_L_UM),
            "body_kohm": round(body_kohm(CAND_W_UM, CAND_L_UM), 1),
            "dr013_body_kohm": round(body_kohm(0.42, 211.0), 1),
            "body_resistance_ratio_to_dr013": round(body_kohm(CAND_W_UM, CAND_L_UM) / body_kohm(0.42, 211.0), 4),
            "mirror": "M_BIASN2 = two unit copies of M_BIASN1 (mult=2): one added 4 x 1 um unit device, "
                      "about 20 um^2 with its S/D areas and spacing (0.02 % of the rectangle), not in the #459 floorplan",
            "body_width_um": round(body_w, 2), "core_width_um": rect_w,
            "body_width_margin_um": round(rect_w - body_w, 2),
            "strip_height_um": strip_h, "gap_um": b4.CORE_GAP_UM, "strip_charged_um2": strip_um2,
            "strip_model": "upper bound: full-width strip at the #459 N=4 strip height (W=0.42 geometry; W=0.35 is no taller)",
            "fold_gates": "N/A: one segment, nothing to fold; #263 M1/M2/joint criteria compare folded vs unsplit",
        },
        "rectangle": {"width_um": rect_w, "height_um": H, "area_um2": rect_um2,
                      "area_mm2": base["rectangle"]["with_rbias_n4_strip_mm2"]},
        "scenarios": base["scenarios"],
        "baseline_459": {"record": "layout/area-study/20261028-study-459",
                         "r_bias_straight_floor_mm2": base["resistors"]["r_bias_straight"]["area_at_current_height_mm2"],
                         "stacked_total_mm2": base["scenarios"]["caps_overlay_stacked_4fF_drawn"]["total_mm2"]},
        "sources": base["sources"],
        "sources_note": "inputs identical to #459 and #467 (same committed floorplan/area/cap-demo/fold records)",
        "claims_verified": "none: geometric estimate from committed records; no DRC/LVS/PEX on a full core with capacitors",
    }


def render(b: dict, rid: str) -> str:
    c, r = b["candidate"], b["rectangle"]
    worst = max(b["scenarios"].items(), key=lambda kv: kv[1]["total_mm2"])
    all_under = all(s["below_limit"] for s in b["scenarios"].values())
    out = [f"# LDO core area budget, issue #968 high-VIN Iq bias candidate: {rid}", "",
           "Issue #968 (DR-013). **Geometric estimate only** -- no DRC/LVS/PEX on a full core with capacitors. "
           "Method of `layout/bin/ldo-area-budget-dr013.py` (#467; not edited): same #459 inputs, `R_BIAS` charged the "
           "full-width strip. The ratified Area row (< 0.1 mm^2, strict) is unchanged and is not claimed met by a layout.", "",
           "## Candidate", "",
           f"- `R_BIAS`: {c['r_bias']}; body {c['body_kohm']:.0f} kohm = {c['body_resistance_ratio_to_dr013']:.3f} x the DR-013 "
           f"body ({c['dr013_body_kohm']:.0f} kohm at W=0.42 L=211) in the executed model: 2 x (the 1:2 mirror) x "
           f"{c['body_resistance_ratio_to_dr013'] / 2:.3f} (aimed at the ff / 125 C hot shift; the model's width-crowding term "
           "makes W=0.35 about 8.5 % more resistive per length than the plain sheet ratio).",
           f"- {c['mirror']}.",
           f"- Body {c['body_width_um']:.2f} um wide against the {c['core_width_um']:.2f} um core width "
           f"({c['body_width_margin_um']:.2f} um spare): one straight body, no fold.",
           f"- Charged to the budget as a full-width strip of height {c['strip_height_um']:.2f} um + {c['gap_um']:g} um gap "
           f"= {c['strip_charged_um2']:.0f} um^2 ({c['strip_model']}).",
           f"- {c['fold_gates']}.",
           f"- Rectangle before capacitors: {r['width_um']:.2f} x {r['height_um']:.2f} um = "
           f"**{r['area_um2']:.0f} um^2 ({r['area_mm2']:.4f} mm^2)**.", "",
           "## Result", "",
           "| scenario | cap block um^2 | fills overlay | total mm^2 | margin | < 0.1? |", "|---|---|---|---|---|---|"]
    for k, s in b["scenarios"].items():
        out.append(f"| `{k}` | {s['cap_block_um2']:.0f} | {100 * s['overlay_fill_fraction']:.0f}% | {s['total_mm2']:.4f} | "
                   f"{100 * s['margin_fraction']:.1f}% | {'yes' if s['below_limit'] else 'NO'} |")
    out += ["", f"**`< 0.1 mm^2` without a fold waiver: {'YES' if all_under else 'NO'}** -- the worst scenario "
            f"(`{worst[0]}`) is {worst[1]['total_mm2']:.4f} mm^2, {100 * worst[1]['margin_fraction']:.1f}% under the limit, and "
            "`R_BIAS` is one straight body, so no #263 fold gate applies.", "",
            f"Reference (#459, N=4 fold, not qualified): {b['baseline_459']['stacked_total_mm2']} mm^2 stacked; "
            f"straight `res_high_po` floor {b['baseline_459']['r_bias_straight_floor_mm2']} mm^2.", "",
            "## Not established", "",
            "- A drawn full core with capacitors (DRC/LVS/PEX); MiM-over-MOS coupling; the real straight-body routing.",
            "- W=0.35 um on `res_xhigh_po` is the PDK's minimum rule width (it ships `sky130_fd_pr__res_xhigh_po_0p35`) but is not "
            "DRC-checked for this device here; the #467 note that W=0.42 was not DRC-checked applies equally.",
            "- The area figure equals #459's and #467's because `R_BIAS` is charged the same full-width strip; the candidate "
            "removes the fold qualification dependency, it does not shrink the rectangle.", "",
            "## Reproduce", "", "```bash", f"python3 layout/bin/ldo-area-budget-dr013-968.py --record-id {rid}", "```", ""]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record-id", default=None)
    ap.add_argument("--out-root", default="layout/area-study")
    args = ap.parse_args()
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    rid = args.record_id or f"issue-968-{head}"
    out = REPO / args.out_root / rid
    if out.exists():
        raise SystemExit(f"{out} exists; study records are append-only (pick a new --record-id)")
    b = build()
    out.mkdir(parents=True)
    (out / "budget.json").write_text(json.dumps(b, indent=2, sort_keys=True) + "\n")
    (out / "report.md").write_text(render(b, rid))
    print(out)


if __name__ == "__main__":
    main()

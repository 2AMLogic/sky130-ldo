#!/usr/bin/env python3
"""Issue #907 sizing variants of the regenerative thermal comparator (#229/#230).

Bench copies only -- design/ldo_3v3in_1v8out.sch is never touched. A variant is
applied to the xschem netlist of the staircase testbench
(sim/thermal/testbench/tb_thermal_trip.sch, DUT subcircuit `ldo_3v3in_1v8out`)
by `sim/thermal/run_sizing.py`. Two sizing knobs, both from design/README.md:

  rcc_w   W of the cross-coupled load pair M_RCC1/M_RCC2 (matched, changed
          together) against the diode-connected load M_RCD1/M_RCD2 (W=10). The
          width ratio r = rcc_w / 10 sets the comparator's input hysteresis
          window: "the single window knob" (production r = 1.7). The sense /
          reference bias is untouched, so a ratio variant moves the two
          switching thresholds symmetrically about the present centre.
  tspr_w  W of the reference-branch current source M_TSPR (production 7): the
          #69 trip-placement knob. The reference M_TSR1 is in strong inversion
          (Vgs ~ sqrt(I)), so widening M_TSPR raises TS_REF and pulls both
          thresholds DOWN without touching the M_TSD*/M_TSR1 geometry ratio
          that cancels the corner-Vth skew.

Every card the variant edits is matched against its exact committed baseline
token sequence first; a missing, duplicated or drifted card is a hard error,
never a silent partial edit. The xschem sky130 symbol geometry formulas
(ad/as/pd/ps/nrd/nrs from W and nf) are reproduced here and must regenerate the
production card's own values before they are used on a resized one.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bin"))
import _probe_common as pc  # noqa: E402

SUBCKT_HEAD = ".subckt ldo_3v3in_1v8out VOUT VREF EN VIN"
PF = "sky130_fd_pr__pfet_g5v0d10v5"

PROD = {"rcc_w": 17.0, "tspr_w": 7.0}  # design/ldo_3v3in_1v8out.sch as committed
RCD_W = 10.0  # diode-connected load M_RCD1/2: fixed in every variant
GEOM = {  # device group -> (card names edited together, unchanged L, nf)
    "rcc_w": (("XM_RCC1", "XM_RCC2"), 2.0, 2),
    "tspr_w": (("XM_TSPR",), 1.0, 1),
}
NODES = {  # first line up to the model name, per card (connections never change)
    "XM_RCC1": "XM_RCC1 RC_A RC_B VIN VIN ",
    "XM_RCC2": "XM_RCC2 RC_B RC_A VIN VIN ",
    "XM_TSPR": "XM_TSPR TS_REF BIASP VIN VIN ",
}
RESIZED = ("W", "ad", "as", "pd", "ps", "nrd", "nrs")

# name -> sizing in um; every knob absent from a variant keeps its production value.
# Ratio screen (sense/reference bias fixed): r = 1.5 / 1.85 / 2.0 / 2.35 against 1.7.
# Centreing screen: the selected ratio 1.85 held fixed, M_TSPR widened 7 -> 9 / 11 / 13.
VARIANTS = {
    "prod": {},
    "r15": {"rcc_w": 15.0},
    "r185": {"rcc_w": 18.5},
    "r20": {"rcc_w": 20.0},
    "r235": {"rcc_w": 23.5},
    "r185_tspr9": {"rcc_w": 18.5, "tspr_w": 9.0},
    "r185_tspr11": {"rcc_w": 18.5, "tspr_w": 11.0},
    "r185_tspr13": {"rcc_w": 18.5, "tspr_w": 13.0},
}


def sizing_of(variant: str) -> dict:
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r}")
    return {**PROD, **VARIANTS[variant]}


def xschem_geom(w: float, nf: int, l: float) -> dict:
    """The sky130 symbol's geometry formulas (as xschem writes them for the
    committed cards): ad/as/pd/ps from W/nf and finger parity, nrd = nrs = 0.29/W."""
    wf = w / nf
    ad = int((nf + 1) / 2) * wf * 0.29
    as_ = int((nf + 2) / 2) * wf * 0.29
    pd = 2 * int((nf + 1) / 2) * (wf + 0.29)
    ps = 2 * int((nf + 2) / 2) * (wf + 0.29)
    n = 0.29 / w
    return {"L": f"{l:g}", "W": f"{w:g}", "nf": f"{nf}",
            "ad": f"{ad:.6g}", "as": f"{as_:.6g}", "pd": f"{pd:.6g}", "ps": f"{ps:.6g}",
            "nrd": f"{n:.15g}", "nrs": f"{n:.15g}"}


def _same_kv(a: dict, b: dict) -> bool:
    """Equal key sets and exactly equal values (numeric tokens compared as floats)."""
    if set(a) != set(b):
        return False
    for k, v in a.items():
        try:  # numeric tokens: equal to 1e-12 relative (the netlister prints 15 significant digits)
            x, y = float(v), float(b[k])
            if abs(x - y) > 1e-12 * max(abs(x), abs(y)):
                return False
        except ValueError:
            if v != b[k]:
                return False
    return True


def _tokens(card: str) -> list[str]:
    toks = []
    for k, ln in enumerate(card.split("\n")):
        if k and not ln.startswith("+"):
            raise ValueError("card text spans more than one logical line")
        toks += (ln[1:] if k else ln).split()
    return toks


def _kv(toks: list[str]) -> dict:
    out = {}
    for t in toks[6:]:
        k, _, v = t.partition("=")
        if not v or k in out:
            raise ValueError(f"bad or repeated parameter {t!r}")
        out[k] = v
    return out


def _cards(lines: list[str]) -> dict:
    """name -> logical card text of every device/model card inside the DUT subcircuit."""
    heads = [i for i, ln in enumerate(lines) if ln == SUBCKT_HEAD]
    if len(heads) != 1:
        raise ValueError(f"expected exactly one DUT subcircuit head, found {len(heads)}")
    s = heads[0]
    e = next((j for j in range(s + 1, len(lines)) if lines[j].strip().lower() == ".ends"), None)
    if e is None:
        raise ValueError("DUT subcircuit has no .ends")
    body = lines[s + 1:e]
    res = {}
    for a, b in pc.logical_lines(body):
        if not body[a] or body[a].startswith("*"):
            continue
        name = body[a].split()[0]
        if name in res:
            raise ValueError(f"duplicate card {name} in DUT")
        res[name] = "\n".join(body[a:b])
    return res


def _outside_subckt(lines: list[str]) -> list[str]:
    """Everything outside the DUT subcircuit body (the testbench itself), as one text."""
    heads = [i for i, ln in enumerate(lines) if ln == SUBCKT_HEAD]
    s = heads[0]
    e = next(j for j in range(s + 1, len(lines)) if lines[j].strip().lower() == ".ends")
    return lines[:s + 1] + lines[e:]


def apply_variant(text: str, variant: str) -> tuple[str, list[str]]:
    """Return (edited netlist text, notes) for `variant`. Raises ValueError on any
    mismatch with the committed baseline or with the geometry formulas."""
    sizing = sizing_of(variant)
    lines = text.splitlines()
    cards = _cards(lines)
    notes = []
    new_text = {}
    for knob, (names, l, nf) in GEOM.items():
        base = xschem_geom(PROD[knob], nf, l)
        for name in names:
            if name not in cards:
                raise ValueError(f"card {name} missing from the DUT")
            toks = _tokens(cards[name])
            if not cards[name].startswith(NODES[name]) or toks[5] != PF:
                raise ValueError(f"{name}: unexpected connections/model {cards[name].splitlines()[0]!r}")
            kv = _kv(toks)
            got = {k: kv.get(k) for k in base}
            if not _same_kv(got, base):
                raise ValueError(f"{name}: production geometry {got} does not match the xschem formulas {base}")
        if sizing[knob] == PROD[knob]:
            continue
        geom = xschem_geom(sizing[knob], nf, l)
        for name in names:
            kv = dict(_kv(_tokens(cards[name])))
            if not _same_kv({k: kv[k] for k in base}, base):
                raise ValueError(f"{name}: not at the production geometry")
            kv.update(geom)
            new_text[name] = NODES[name] + PF + " " + " ".join(f"{k}={v}" for k, v in kv.items())
            notes.append(f"resized {name}: W={PROD[knob]:g} -> {sizing[knob]:g} um "
                         f"(ad/as/pd/ps/nrd/nrs regenerated), L={l:g} nf={nf} and connections unchanged")
    if not new_text:
        return text, notes
    out = list(lines)
    spans = {}
    for a, b in pc.logical_lines(out):
        nm = out[a].split()[0] if out[a] and not out[a].startswith("+") else None
        if nm in new_text:
            if nm in spans:
                raise ValueError(f"duplicate card {nm}")
            spans[nm] = (a, b)
    for nm in sorted(spans, key=lambda n: spans[n][0], reverse=True):
        a, b = spans[nm]
        out[a:b] = new_text[nm].split("\n")
    return "\n".join(out) + "\n", notes


def check_variant(raw: str, edited: str, variant: str) -> list[str]:
    """Structural invariants of an edited netlist against its raw source: the
    testbench outside the DUT is identical, every unedited DUT card is
    token-identical, each edited card keeps its connections, model, L and nf and
    carries exactly the geometry the stated sizing implies, and M_RCC1/M_RCC2
    stay matched. Returns the list of problems (empty = all hold)."""
    p = []
    sizing = sizing_of(variant)
    rl, el = raw.splitlines(), edited.splitlines()
    try:
        rc, ec = _cards(rl), _cards(el)
        if _outside_subckt(rl) != _outside_subckt(el):
            p.append("testbench cards outside the DUT subcircuit changed")
    except ValueError as ex:
        return [str(ex)]
    if set(rc) != set(ec):
        p.append(f"card set changed: {sorted(set(rc) ^ set(ec))}")
    for n in sorted(set(rc) & set(ec)):
        rt, et = _tokens(rc[n]), _tokens(ec[n])
        knob = next((k for k, (names, _l, _nf) in GEOM.items() if n in names), None)
        if knob is None:
            if rt != et:
                p.append(f"{n} not token-identical after the edit")
            continue
        _names, l, nf = GEOM[knob]
        want = xschem_geom(sizing[knob], nf, l)
        rk, ek = _kv(rt), _kv(et)
        if et[:6] != rt[:6] or not ec[n].startswith(NODES[n]) or et[5] != PF:
            p.append(f"{n}: connections or model changed")
        if ek.get("L") != f"{l:g}" or ek.get("nf") != str(nf):
            p.append(f"{n}: L or nf changed")
        if not _same_kv({k: v for k, v in ek.items() if k not in RESIZED},
                        {k: v for k, v in rk.items() if k not in RESIZED}):
            p.append(f"{n}: a parameter outside {RESIZED} changed")
        if not _same_kv({k: ek.get(k) for k in want}, want):
            p.append(f"{n}: geometry {dict((k, ek.get(k)) for k in want)} is not the stated sizing's {want}")
    if ec.get("XM_RCC1") is None or ec.get("XM_RCC2") is None or \
            _tokens(ec["XM_RCC1"])[6:] != _tokens(ec["XM_RCC2"])[6:]:
        p.append("XM_RCC1 and XM_RCC2 are not matched")
    return p

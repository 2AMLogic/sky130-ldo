#!/usr/bin/env python3
"""Branch-current ledger of the full LDO's Iq on the `sim/iq` deck (issue #968).

The DR-013 attribution (#536) says three of the candidate's full-load Iq
exceedances are caused by the bias change; this bench says WHICH branches carry
that Iq, so the next candidate can be aimed rather than guessed. It is the
`sim/iq` deck itself -- `sim/iq/testbench/tb_iq.sch` netlisted around
`design/ldo_3v3in_1v8out.sch`, one cold-start settled transient per load
(`tran 10u 200m uic`, I_LOAD 0 then 50 mA, averaged over 199-200 ms, the same
window the Iq records use) -- with a 0 V sense source inserted in series with
one pin of each branch listed in `SENSE`. Every sense source and the deck's own
`i(vvin)` come back as `.meas tran ... avg` cards; nothing else in the deck is
touched, so `-i(vvin)` here is the Iq of the committed records up to the
quantisation of that measurement.

Designs (`--designs`, default all three) use a pinned pre-adoption checkout:
  * `record`  the pre-adoption schematic of record, no patch;
  * `dr013`   `sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch`
              applied for netlisting only and reverted;
  * `k2h`     this issue's candidate, `K2H_PATCH`, applied the same way.

Points: the issue's four (ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V,
ll/27C/3.63V) plus a tt/27C series at 2.97 / 3.30 / 3.63 V that shows which
terms move with VIN (`--issue-points-only` drops the series). One `klt sim`
request per design x supply x load; the request declares the process and
temperature axes of its points as a cross product and drops the rest with the
top-level `exclude` list, so only the wanted corners run. The grid goes to the
batch fleet with NO local fallback (host rule); a refused submit is reported.

Output is a NEW append-only record `sim/bias-retopo/<record-id>/` (`requests/`,
`responses/`, `summary.json`, `record.md`). This is a diagnostic ledger, not an
Iq record of any design: the graded Iq figures stay in `sim/iq/records/` (design
of record) and the campaign records named above.

The request / submit core it shares with the other batch-fleet campaign drivers
lives in `sim/bin/_fleet_campaign.py` (issue #574); only this bench's sense
insertion, grid, grading and record rendering are here.

Usage:
    python3 sim/bin/bias-retopo-ledger.py [--record-id ID] [--designs record,dr013,k2h]
                                          [--issue-points-only] [--workers 2] [--dry-run | --re-render]

`--re-render` rewrites only `record.md` of a record directory that is not yet
committed, from the `summary.json` the run already wrote (the rows are the
evidence; the text is a view of them). It never runs or submits anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SIM = REPO / "sim"
sys.path.insert(0, str(SIM / "bin"))
import _fleet_campaign as fc  # noqa: E402
from _batch_backend import spiceinit_lines  # noqa: E402
from _bias_retopo import DR013_PATCH, K2H_PATCH, historical_worktree  # noqa: E402

DESIGNS = {"record": None, "dr013": DR013_PATCH, "k2h": K2H_PATCH}
DESIGN_LABEL = {
    "record": "pre-adoption schematic of record (`R_BIAS` res_high_po W=0.42 L=1500)",
    "dr013": "DR-013 candidate (`R_BIAS` res_xhigh_po W=0.42 L=211)",
    "k2h": "issue #968 candidate (`R_BIAS` res_xhigh_po W=0.35 L=370, `M_BIASN2` mult=2)",
}
# The four points the issue names, then the tt/27C VIN series.
ISSUE_POINTS = [("ff", 125.0, 3.30), ("fs", 125.0, 3.63), ("ll", 125.0, 3.30), ("ll", 27.0, 3.63)]
VIN_SERIES = [("tt", 27.0, 2.97), ("tt", 27.0, 3.30), ("tt", 27.0, 3.63)]
LOADS = {"noload": "0", "50ma": "50m"}
PROCESS_ORDER = [*fc.PROCESS, "ll", "hh"]
TRAN = "10u 200m uic"
WINDOW = "from=199m to=200m"
TIMEOUT_S = 1500

# (instance, pin index, sense name, node the pin must be on, source polarity)
# `node_to_device`: `V <node> <node>__<sense> 0` -- current flows node -> device.
# `device_to_node`: `V <node>__<sense> <node> 0` -- current flows device -> node.
# Either way i(v) is positive in the direction of the branch's conventional
# current. A PMOS drain (source on VIN, or on the tail for the input pair) is
# `device_to_node`; an NMOS drain is `node_to_device`.
SENSE = [
    ("R_BIAS", 0, "rbias", "VIN", "node_to_device"),
    ("M_BIASP1", 0, "biasp1", "BIASP", "device_to_node"),
    ("M_TAIL", 0, "tail", "EA_TAIL", "device_to_node"),
    ("M_MIRP1", 0, "mirp1", "PB", "device_to_node"),
    ("M_MIRP2", 0, "mirp2", "EA_OUT", "device_to_node"),
    ("M_PASS", 0, "pass", "VOUT", "device_to_node"),
    ("M_SENSE", 0, "sense", "CL_SNS", "device_to_node"),
    ("M_CLP", 0, "clp", "CL_CMP", "device_to_node"),
    ("M_TSPS", 0, "tsps", "TS_SNS", "device_to_node"),
    ("M_TSPR", 0, "tspr", "TS_REF", "device_to_node"),
    ("M_RCD1", 0, "rcd1", "RC_A", "device_to_node"),
    ("M_RCD2", 0, "rcd2", "RC_B", "device_to_node"),
    ("M_RCC1", 0, "rcc1", "RC_A", "device_to_node"),
    ("M_RCC2", 0, "rcc2", "RC_B", "device_to_node"),
    ("M_SSCHG", 0, "sschg", "SS", "device_to_node"),
    ("M_BIASN1", 0, "biasn1", "NB", "node_to_device"),
    ("M_BIASN2", 0, "biasn2", "BIASP", "node_to_device"),
    ("M_IN1", 0, "in1", "EA_D1", "device_to_node"),
    ("M_IN2", 0, "in2", "EA_D2", "device_to_node"),
    ("M_IN2S", 0, "in2s", "EA_D2", "device_to_node"),
    ("M_MIR1", 0, "mir1", "EA_D1", "node_to_device"),
    ("M_MIR2", 0, "mir2", "EA_OUT", "node_to_device"),
    ("M_MIR3", 0, "mir3", "EA_D2", "node_to_device"),
    ("M_MIR4", 0, "mir4", "PB", "node_to_device"),
    ("M_CLN1", 0, "cln1", "CL_SNS", "node_to_device"),
    ("M_CLN2", 0, "cln2", "CL_CMP", "node_to_device"),
    ("M_TSD1", 0, "tsd1", "TS_SNS", "node_to_device"),
    ("M_TSD2", 0, "tsd2", "TS_MID", "node_to_device"),
    ("M_TSR1", 0, "tsr1", "TS_REF", "node_to_device"),
    ("M_RCTAIL", 0, "rctail", "RC_TAIL", "node_to_device"),
    ("M_RCN1", 0, "rcn1", "RC_A", "node_to_device"),
    ("M_RCN2", 0, "rcn2", "RC_B", "node_to_device"),
    ("M_RCOS", 0, "rcos", "TS_CMP", "node_to_device"),
    ("M_ENN", 2, "enn", "0", "device_to_node"),
    ("R_FB_C", 1, "fb", "0", "device_to_node"),
]
# Branches that draw from VIN through a sensed pin: their sum equals -i(vvin)
# up to the unsensed remainder (M_RCOP, which supplies the NB-referenced M_RCOS, EN
# clamps, C_CL / C_TS leakage, M_CLIM, M_TSHUT, M_INVP), which the record reports
# rather than assumes.
VIN_BRANCHES = [
    "rbias", "biasp1", "tail", "mirp1", "mirp2", "pass", "sense", "clp",
    "tsps", "tspr", "rcd1", "rcd2", "rcc1", "rcc2", "sschg",
]
# (label, branch currents to sum, the same current sensed again in series, load offset)
# A branch is sensed at one device and, as a check, again at the device in series
# with it (the NMOS drain under a PMOS drain, the resistor under the diode): the
# row shows the first, and the table's check row reports how far the second
# differs. `load_offset` is the deck's load current that the pass device also
# carries at full load.
GROUPS = [
    ("reference branch, `R_BIAS`", ["rbias"], ["biasn1"], False),
    ("mirror branch, `M_BIASN2` -> `M_BIASP1`", ["biasp1"], ["biasn2"], False),
    ("error-amplifier tail, `M_TAIL`", ["tail"], ["in1", "in2", "in2s"], False),
    ("  `M_IN1` (FB side)", ["in1"], ["mir1"], False),
    ("  `M_IN2` (VREF side)", ["in2"], ["mir3"], False),
    ("  `M_IN2S` (soft-start replica)", ["in2s"], [], False),
    ("EA output branch, `M_MIRP2` -> `M_MIR2`", ["mirp2"], ["mir2"], False),
    ("EA turnaround diode, `M_MIRP1` -> `M_MIR4`", ["mirp1"], ["mir4"], False),
    ("current-limit reference, `M_CLP`", ["clp"], ["cln2"], False),
    ("current-limit sense replica, `M_SENSE`", ["sense"], ["cln1"], False),
    ("thermal sense, `M_TSPS`", ["tsps"], ["tsd1"], False),
    ("thermal reference, `M_TSPR`", ["tspr"], ["tsr1"], False),
    ("thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2`",
     ["rcd1", "rcd2", "rcc1", "rcc2"], ["rctail"], False),
    ("  of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`)", ["rctail"], ["rcn1", "rcn2"], False),
    ("  NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`)", ["rcos"], [], False),
    ("soft-start charge, `M_SSCHG`", ["sschg"], [], False),
    ("pass device, `M_PASS` (load + divider)", ["pass"], ["fb"], True),
    ("feedback divider, `R_FB_A/B/C`", ["fb"], [], False),
    ("bias return, `M_ENN` (reference + mirror)", ["enn"], ["rbias", "biasn2"], False),
]
PROBES = [("vvin", "i(vvin)", "A"), ("vout", "v(vout)", "V"), ("ven", "i(ven)", "A"), ("vvref", "i(vvref)", "A")]


def sense_source(name: str) -> str:
    """The lowercase ngspice name of sense source `name` inside the LDO subckt."""
    return f"v.xldo.v_s_{name}"


def insert_sense(body: str) -> tuple[str, list[str]]:
    """Rewrite `body` with one 0 V source in series with each `SENSE` pin.

    Returns the new body and the ngspice names of the sources added, in `SENSE`
    order. Exits if an instance is not found exactly once or its pin is not on
    the node the ledger expects (a netlist change must be looked at, not
    silently re-ledgered). The sources are appended before the subckt's
    `.ends`, i.e. inside the LDO subcircuit, so their names are hierarchical.
    """
    lines = body.splitlines()
    end = max(k for k, ln in enumerate(lines) if ln.strip().lower().startswith(".ends"))
    sources: list[str] = []
    for inst, pin, name, node, pol in SENSE:
        hits = [k for k, ln in enumerate(lines) if ln.split(" ")[0] == f"X{inst}"]
        if len(hits) != 1:
            sys.exit(f"ledger: expected one instance line for X{inst}, found {len(hits)}")
        toks = lines[hits[0]].split(" ")
        if toks[1 + pin] != node:
            sys.exit(f"ledger: X{inst} pin {pin} is on {toks[1 + pin]!r}, expected {node!r}")
        new = f"{'gnd' if node == '0' else node}__{name}".lower()
        toks[1 + pin] = new
        lines[hits[0]] = " ".join(toks)
        a, b = (node, new) if pol == "node_to_device" else (new, node)
        sources.append(f"V_S_{name} {a} {b} dc 0")
    lines[end:end] = sources
    return "\n".join(lines) + "\n", [sense_source(n) for _, _, n, _, _ in SENSE]


def measurements() -> list[dict]:
    """The ledger's `.meas` cards: every sense source plus the deck's own probes."""
    cards = [
        {"name": name, "spice": f".meas tran {name} avg i({sense_source(name)}) {WINDOW}", "unit": "A"}
        for _, _, name, _, _ in SENSE
    ]
    cards += [{"name": n, "spice": f".meas tran {n} avg {expr} {WINDOW}", "unit": u} for n, expr, u in PROBES]
    return cards


def unique(xs: list) -> list:
    return list(dict.fromkeys(xs))


def request(net: Path, pdk: dict, points: list[tuple[str, float]]) -> dict:
    """One `klt sim` batch request over exactly `points`.

    The corners block declares the cross product of the points' processes and
    temperatures, and the top-level `exclude` list drops every combination that
    is not a wanted point, so the fleet runs only the ledger's corners.
    """
    procs = unique([p for p, _ in points])
    temps = sorted({t for _, t in points})
    req = fc.base_request(
        net, pdk, [(p, t) for p in procs for t in temps],
        {"kind": "tran", "args": TRAN}, measurements(), order=PROCESS_ORDER,
    )
    req["exclude"] = [
        {"process": p, "temperature_c": t} for p in procs for t in temps if (p, t) not in points
    ]
    req["options"]["timeout_s"] = TIMEOUT_S
    req["options"]["ngspice_init"] = spiceinit_lines()
    return req


IQ_MANIFEST = SIM / "iq" / "experiment.json"


def deck(body: str, vsup: float, load: str) -> str:
    """The ledger deck at supply `vsup` and load `load`: the `sim/iq` request
    netlist's own head (`.param vsup`, the manifest's deck params / options,
    `.save all` -- `corner-run.py`'s batch backend builds the same lines) on
    the `sim/iq` body with the load line rewritten (its tran1 / tran2 split)."""
    raw = json.loads(IQ_MANIFEST.read_text())["deck"]
    head = [f".param vsup={vsup}"]
    head += [f".param {k}={v}" for k, v in (raw.get("params") or {}).items()]
    head += [f".option {o}" for o in raw.get("options") or []]
    head.append(".save all")
    return "\n".join(head) + "\n" + fc.sub_line(body, "ILOAD", f"ILOAD VOUT 0 {LOADS[load]}")


def point_id(p: str, t: float, v: float) -> str:
    return f"{p}/{t:g}C/{v:.2f}V"


# ------------------------------------------------------------------ grading


def iq_ua(r: dict | None) -> float | None:
    """The `sim/iq` definition on the ledger's own `i(vvin)`: -i(vvin) minus
    the deck's 50 mA load constant at full load."""
    if r is None or r.get("vvin") is None:
        return None
    return -1e6 * r["vvin"] - (5e4 if r["load"] == "50ma" else 0.0)


def group_ua(r: dict | None, names: list[str]) -> float | None:
    if r is None or any(r.get(n) is None for n in names):
        return None
    return 1e6 * sum(r[n] for n in names)


def check_ua(r: dict | None, group: tuple) -> float | None:
    """The series-sensed second view of a branch minus the first, in uA."""
    _label, primary, check, load_offset = group
    a = group_ua(r, primary)
    b = group_ua(r, check) if check else None
    if b is not None and load_offset and r is not None and r["load"] == "50ma":
        b += 5e4
    return None if a is None or b is None else a - b


def fnum(x: float | None, f: str = "{:.3f}") -> str:
    return "n/a" if x is None else f.format(x)


def fdelta(x: float | None, y: float | None) -> str:
    if x is None or y is None:
        return "n/a"
    return f"{x - y:+.3f}" if abs(x - y) >= 5e-4 else f"{x - y:+.3f}"


def index(rows: list[dict]) -> dict:
    return {(r["design"], r["process"], r["temp_c"], r["vsup"], r["load"]): r for r in rows}


def render(record_id: str, designs: list[str], pts: list[tuple], rows: list[dict], errors: list[dict]) -> str:
    idx = index(rows)
    head = [
        f"# Full-LDO Iq branch ledger on the `sim/iq` deck: {record_id}",
        "",
        "Issue #968 (DR-013 high-VIN Iq candidate). Append-only. Executed through `klt sim --backend batch` (no local fallback).",
        "Deck: `sim/iq/testbench/tb_iq.sch` netlisted around `design/ldo_3v3in_1v8out.sch`; per point one cold-start settled transient per load",
        f"(`tran {TRAN}`, I_LOAD 0 then 50 mA, averaged over 199-200 ms, the Iq records' own window) with a 0 V source in series with one pin of each",
        "branch below (`sim/bin/bias-retopo-ledger.py`). `-i(vvin)` here is the committed records' Iq up to its ~0.1 uA quantisation. All currents in uA.",
        "",
        "Designs (candidate patches applied to the pre-adoption schematic for netlisting only):",
    ]
    head += [f"- `{d}`: {DESIGN_LABEL[d]}" + ("." if DESIGNS[d] is None else f", `{DESIGNS[d]}`.") for d in designs]
    head += [
        "",
        "Points: the issue's four (ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V, ll/27C/3.63V)"
        + ("" if len(pts) == len(ISSUE_POINTS) else " plus tt/27C at 2.97 / 3.30 / 3.63 V (the VIN series)")
        + f". Rows returned: {len(rows)} of {len(designs) * len(pts) * len(LOADS) * len(LOADS) // len(LOADS)}; failed submits: {len(errors)}.",
        "",
    ]
    head += [f"- NOT ESTABLISHED: `{e['key']}` submit failed: {e['error'][:200]!r}" for e in errors]
    cols = [point_id(*p) for p in pts]
    header = "| branch | " + " | ".join(cols) + " |"
    sep = "|---|" + "---|" * len(cols)

    for d in designs:
        for load in LOADS:
            at = [idx.get((d, p, t, v, load)) for p, t, v in pts]
            if not any(at):
                continue
            head += [f"## Branch currents, `{d}`, {'no load' if load == 'noload' else '50 mA'}", "", header, sep]
            for group in GROUPS:
                head.append(f"| {group[0]} | " + " | ".join(fnum(group_ua(r, group[1])) for r in at) + " |")
            checks = [[abs(x) for x in (check_ua(r, g) for g in GROUPS) if x is not None] for r in at]
            head.append("| check: largest gap between a branch's two sense points (nA) | "
                        + " | ".join(fnum(None if not c else 1e3 * max(c), "{:.1f}") for c in checks) + " |")
            sensed = [group_ua(r, VIN_BRANCHES) for r in at]
            vin = [None if r is None or r.get("vvin") is None else -1e6 * r["vvin"] for r in at]
            head += [
                "| sum of the sensed VIN branches | " + " | ".join(fnum(x) for x in sensed) + " |",
                "| `-i(vvin)` (the deck's own probe) | " + " | ".join(fnum(x) for x in vin) + " |",
                "| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | "
                + " | ".join(fnum(None if x is None or y is None else x - y) for x, y in zip(vin, sensed)) + " |",
                "| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | " + " | ".join(fnum(iq_ua(r)) for r in at) + " |",
                "| `i(ven)`, `i(vvref)` (A, expected 0) | "
                + " | ".join("n/a" if r is None else f"{fnum(r.get('ven'), '{:.2e}')} / {fnum(r.get('vvref'), '{:.2e}')}" for r in at) + " |",
                "| `v(vout)` (V) | " + " | ".join(fnum(None if r is None else r.get("vout"), "{:.4f}") for r in at) + " |",
                "| status | " + " | ".join("n/a" if r is None else r["status"] for r in at) + " |",
                "",
            ]

    # Load-dependent share per branch: 50 mA minus no load, per design and point.
    head += ["## Load-dependent share (50 mA minus no load)", "", header, sep]
    for d in designs:
        for group in GROUPS:
            if group[3]:
                continue  # the pass device's load share is the point of this table, not a term
            cells = []
            for p, t, v in pts:
                a = group_ua(idx.get((d, p, t, v, "50ma")), group[1])
                b = group_ua(idx.get((d, p, t, v, "noload")), group[1])
                cells.append(fdelta(a, b))
            head.append(f"| `{d}` {group[0]} | " + " | ".join(cells) + " |")
        a = [iq_ua(idx.get((d, p, t, v, "50ma"))) for p, t, v in pts]
        b = [iq_ua(idx.get((d, p, t, v, "noload"))) for p, t, v in pts]
        head.append(f"| `{d}` **Iq** | " + " | ".join(fdelta(x, y) for x, y in zip(a, b)) + " |")
    head.append("")

    series = [p for p in pts if p in VIN_SERIES]
    if series:
        vcols = [f"tt/27C/{v:.2f}V" for _p, _t, v in series[:-1]] + [f"tt/27C/{series[-1][2]:.2f}V minus {series[0][2]:.2f}V"]
        head += ["## What moves with VIN (tt/27C)", "", "| branch | " + " | ".join(vcols) + " |", "|---|" + "---|" * len(vcols)]
        for d in designs:
            for load in LOADS:
                for group in GROUPS:
                    cells = []
                    for p, t, v in series:
                        a = group_ua(idx.get((d, "tt", 27.0, 3.63, load)), group[1])
                        b = group_ua(idx.get((d, "tt", 27.0, 2.97, load)), group[1])
                        cells.append(fdelta(a, b) if v == 3.63 else fnum(group_ua(idx.get((d, p, t, v, load)), group[1])))
                    head.append(f"| `{d}` {load} {group[0]} | " + " | ".join(cells) + " |")
                a = iq_ua(idx.get((d, "tt", 27.0, 3.63, load)))
                b = iq_ua(idx.get((d, "tt", 27.0, 2.97, load)))
                head.append(f"| `{d}` {load} **Iq** | " + " | ".join(
                    fdelta(a, b) if v == 3.63 else fnum(iq_ua(idx.get((d, p, t, v, load)))) for p, t, v in series) + " |")
        head += ["(The 2.97 V and 3.30 V cells are the branch current; the 3.63 V cell is its change from 2.97 V.)", ""]

    issue = [p for p in pts if p in ISSUE_POINTS]
    if len(designs) > 1 and issue:
        head += ["## What moves with the resistor change (50 mA; each candidate minus `record`)", "", header, sep]
        base = designs[0]
        for d in designs[1:]:
            for group in GROUPS:
                cells = []
                for p, t, v in issue:
                    x = group_ua(idx.get((d, p, t, v, "50ma")), group[1])
                    y = group_ua(idx.get((base, p, t, v, "50ma")), group[1])
                    cells.append(fdelta(x, y))
                head.append(f"| `{d}` {group[0]} | " + " | ".join(cells) + " |")
            x = [iq_ua(idx.get((d, p, t, v, "50ma"))) for p, t, v in issue]
            y = [iq_ua(idx.get((base, p, t, v, "50ma"))) for p, t, v in issue]
            head.append(f"| `{d}` **Iq** | " + " | ".join(fdelta(a, b) for a, b in zip(x, y)) + " |")
        head.append("")
    head += ["## Reproduce", "", "```bash",
             f"python3 sim/bin/bias-retopo-ledger.py --record-id {record_id} --designs {','.join(designs)}"
             + (" --issue-points-only" if len(pts) == len(ISSUE_POINTS) else ""),
             "```", "", "Every value is in `summary.json`; raw `klt sim` responses in `responses/<key>/klt.stdout`.", ""]
    return "\n".join(head)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record-id", default=datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-ledger")
    ap.add_argument("--designs", default=",".join(DESIGNS))
    ap.add_argument("--issue-points-only", action="store_true", help="drop the tt/27C VIN series")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out-root", default="sim/bias-retopo",
                    help="where the record directory goes (use sim/build/... for a dry run)")
    ap.add_argument("--dry-run", action="store_true", help="write the requests, submit nothing")
    ap.add_argument("--re-render", action="store_true",
                    help="rewrite record.md of an UNCOMMITTED record from its summary.json (no run, no submit)")
    args = ap.parse_args()
    designs = [d for d in args.designs.split(",") if d]
    unknown = [d for d in designs if d not in DESIGNS]
    if unknown:
        sys.exit(f"unknown design(s) {unknown}; choose from {sorted(DESIGNS)}")
    if args.re_render:
        out = REPO / args.out_root / args.record_id
        saved = json.loads((out / "summary.json").read_text())
        rows = saved["rows"]
        designs = unique([r["design"] for r in rows])
        pts = [p for p in ISSUE_POINTS + VIN_SERIES if any((r["process"], r["temp_c"], r["vsup"]) == p for r in rows)]
        (out / "record.md").write_text(render(args.record_id, designs, pts, rows, saved["errors"]))
        print(f"re-rendered: {out / 'record.md'}")
        return 0
    pts = list(ISSUE_POINTS) + ([] if args.issue_points_only else VIN_SERIES)
    out = REPO / args.out_root / args.record_id
    pdk, pdk_root, env = fc.preamble(args.workers, out)
    (out / "requests").mkdir(parents=True)

    bodies = []
    with historical_worktree(REPO) as repo:
        for d in designs:
            patch = repo / DESIGNS[d] if DESIGNS[d] else None
            body = fc.netlist("tb_iq", out / "requests", pdk_root, patch=patch, repo=repo)
            sensed_body, _ = insert_sense(body)
            bodies.append((d, sensed_body))

    jobs = []  # (key, meta, request path)
    for d, body in bodies:
        for v in unique([v for _, _, v in pts]):
            at_v = [(p, t) for p, t, vv in pts if vv == v]
            for load in LOADS:
                key = f"{d}-v{v:.2f}-{load}"
                net = out / "requests" / f"{key}.spice"
                net.write_text(deck(body, v, load))
                rp = out / "requests" / f"{key}.json"
                rp.write_text(json.dumps(request(net.resolve(), pdk, at_v), indent=2) + "\n")
                jobs.append((key, {"design": d, "vsup": v, "load": load}, rp))

    if args.dry_run:
        for k, _m, rp in jobs:
            print(f"{k}: dry run, request {rp}")
        return 0
    rows, errors = [], []
    for k, m, resp, job in fc.submit_all(jobs, out, env, args.workers, errors):
        for c in resp["corners"]:
            vals = {x["name"]: x["value"] for x in c["measurements"]}
            rows.append({**m, "key": k, "process": c["process"], "temp_c": c["temperature_c"],
                         "status": c["status"], "job_id": job, **vals})
    (out / "summary.json").write_text(json.dumps({"rows": rows, "errors": errors}, indent=1) + "\n")
    (out / "record.md").write_text(render(args.record_id, designs, pts, rows, errors))
    print(f"record: {out}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())

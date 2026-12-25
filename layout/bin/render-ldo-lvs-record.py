#!/usr/bin/env python3
"""Render layout/ldo-core/reports/<record-id>/record.md for an LDO-core LVS
attempt (issue #17), from the `klt` JSON envelopes
`run-ldo-lvs-flow.sh` just produced in that directory.

Standard library only (matches this repo's other `layout/bin/` render
scripts).

Unlike `render-record.py` / `render-ldo-record.py`, this renderer does not
assume the expected verdict is a pass, and it never narrates a root cause it
has not read: a mismatch is summarised from `lvs.json`'s own `mismatches[]`
(the run's evidence), not from a story hard-coded here that can go stale the
way the layout itself once did. Exits non-zero whenever the verdict is not
`match`, same convention as the other renderers (non-zero does not mean
"something went wrong with this script" -- it means "the LVS claim this
record makes is not a clean match", which the caller still writes to
record.md as real evidence either way).
"""

from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

from _layout_record_common import _load, provenance

#: How the schematic's capacitors take part in the compare (issue #461).
CAPS_DRAWN_NOTE = (
    "each capacitor is drawn as stacked parallel MiM units and is stated in "
    "the reference as one element per sky130 MiM class at half the schematic "
    "value"
)

#: The klt deck's two sky130 MiM classes -- the only classes a
#: `device.parameter_tolerated` entry is accepted on. The capacitors are
#: sized on the manufacturing grid and reproduce their value to within
#: 0.04 %, never exactly; every other class must still compare exactly.
CAPACITOR_CLASSES = frozenset(
    {"sky130_fd_pr__model__cap_mim", "sky130_fd_pr__model__cap_mim_m4"}
)


def _device_class(entry: dict) -> str:
    """The device class a mismatch entry names (`device.class` on a
    per-device entry, `class` on a per-class one), lowercased."""
    device = entry.get("device")
    if isinstance(device, dict):
        return str(device.get("class") or "").lower()
    return str(entry.get("class") or "").lower()


def tolerated_outside_capacitors(lvs: dict) -> list[dict]:
    """`device.parameter_tolerated` entries on any non-capacitor class.

    The request's `parameter_tolerance` is a single number for the whole
    compare, so the scope the header promises (capacitors only) is enforced
    here rather than by klt.
    """
    return [
        m
        for m in lvs.get("mismatches", [])
        if m.get("category") == "device.parameter_tolerated"
        and _device_class(m) not in CAPACITOR_CLASSES
    ]


def lvs_is_match(status: object) -> bool:
    """The LVS verdict: only the exact status `match` is clean."""
    return status == "match"


def verdict_heading(is_match: bool) -> str:
    """The `## Overall verdict:` heading line."""
    return "## Overall verdict: " + ("MATCH" if is_match else "MISMATCH -- not LVS-clean")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--repo-root", required=True, type=Path)
    ap.add_argument("--klt", required=True)
    ap.add_argument("--pdk-variant", required=True)
    ap.add_argument("--cell-name", required=True)
    ap.add_argument("--schematic-sha", required=True)
    ap.add_argument("--layout-sha", required=True)
    ap.add_argument("--layout-record-id", required=True)
    args = ap.parse_args()

    out_dir: Path = args.out_dir
    extract = _load(out_dir / "extract.json")
    lvs = _load(out_dir / "lvs.json")

    prov = provenance(args.repo_root, args.klt, args.pdk_variant)
    sha, branch, dirty = prov.sha, prov.branch, prov.dirty
    klt_version, pdk_info = prov.klt_version, prov.pdk_info

    status = lvs.get("status")
    is_match = lvs_is_match(status)
    try:
        control = _load(out_dir / "lvs-neg-cap.json")
    except (OSError, ValueError):
        control = {}
    control_fired = control.get("status") == "mismatch"
    stray = tolerated_outside_capacitors(lvs)
    cap_entries = [
        m
        for m in lvs.get("mismatches", [])
        if m.get("category") == "device.parameter_tolerated" and m not in stray
    ]

    lines: list[str] = []
    a = lines.append
    a(f"# LDO core LVS record: {args.record_id}")
    a("")
    a(
        "`klt extract` + `klt lvs` against the LDO core layout (issue #17's "
        "driver), comparing the netlist `klt extract` read from "
        f"`layout/ldo-core/reports/{args.layout_record_id}/{args.cell_name}.gds` "
        "against a reference netlist mechanically translated from "
        "`design/ldo_3v3in_1v8out.sch`'s own xschem netlist by "
        "`layout/bin/gen-ldo-reference-netlist.py`. Both sides are derived "
        "from that one netlist -- the layout's device set comes from it too "
        "(`layout/bin/gen-ldo-blocks.py`, issue #33) -- so neither side can "
        "silently describe a different circuit than the schematic."
    )
    a("")
    a(verdict_heading(is_match and not stray and control_fired))
    a("")
    a(f"- [{'x' if is_match else ' '}] `klt lvs` reports `status: match`")
    a(
        f"- [{'x' if not stray else ' '}] no `device.parameter_tolerated` entry "
        f"on a non-capacitor class ({len(stray)} found) -- the 0.1 % tolerance "
        "scopes the grid-sized MiM capacitors only"
    )
    a(
        f"- [{'x' if control_fired else ' '}] negative control: C_COMP perturbed "
        f"by 2 % reports `{control.get('status')}` (must be `mismatch`)"
    )
    a("")
    if not is_match:
        a(
            "**This does not satisfy issue #17's acceptance criteria "
            "(`status: match`).** Filed as a real, committed negative "
            "result (`CLAUDE.md`'s \"Verification is the product\": "
            "append-only evidence, not a silently-dropped attempt). The "
            "findings `klt lvs` actually reported are summarised below -- "
            "read `lvs.json` for the full list."
        )
        a("")
    a("## Flow")
    a("")
    a(
        "1. `klt netlist -o <file.spice> --rcfile sim/xschemrc "
        "design/ldo_3v3in_1v8out.sch` -- headless netlist, same "
        "invocation `design/README.md`'s \"Validating this schematic\" "
        "section documents."
    )
    a(
        "2. `layout/bin/gen-ldo-reference-netlist.py` translates that "
        "netlist into an LVS reference (MOS model names -> `klt extract`'s "
        "generic `nfet`/`pfet` classes, `W_total = W * mult`; each "
        "resistor's expected `R`/`A`/`P` computed from its drawn geometry "
        "using `klt`'s own deck constants; capacitors stated as the layout "
        f"draws them -- {CAPS_DRAWN_NOTE})."
    )
    a(
        f"3. `klt extract {args.cell_name}.gds --deck sky130 --top "
        f"{args.cell_name} --pins ...` (the schematic's own four ports; "
        "every other labelled net stays an internal node)."
    )
    a(
        "4. `klt lvs` (`layout.netlist`: the extracted netlist vs. the "
        "translated reference), with `options.combine_devices`, "
        "`layout.declared_pins`, `reference.device_bulk` and "
        "`options.parameter_tolerance` -- see `run-ldo-lvs-flow.sh`'s header "
        "for what each one reconciles and why. Every one of them is "
        "disclosed as its own `warning` entry in `lvs.json`."
    )
    a("")
    a("## Results")
    a("")
    a("| Stage | Status | Detail |")
    a("| --- | --- | --- |")
    a(
        "| Extract | "
        f"{extract.get('status')} | device_count={extract.get('device_count')}, "
        f"net_count={extract.get('net_count')}, pin_count={extract.get('pin_count')}, "
        f"device_counts={extract.get('device_counts')} |"
    )
    a(
        "| LVS negative control (C_COMP +2 %) | "
        f"{control.get('status')} | mismatch_count={control.get('mismatch_count')}, "
        f"category_counts={control.get('category_counts')} |"
    )
    a("")
    coverage = [
        c for c in lvs.get("device_parameter_coverage", []) if c.get("device_kind") == "capacitor"
    ]
    if coverage:
        a("### Capacitor compare")
        a("")
        a("| Class | Layout devices | Reference devices | Compared | Max tolerated C error |")
        a("| --- | --- | --- | --- | --- |")
        for c in coverage:
            errs = [
                float((m.get("details") or {}).get("relative_delta") or 0.0)
                for m in cap_entries
                if _device_class(m) == c["class"].lower()
            ]
            a(
                f"| `{c['class']}` | {c.get('layout_devices')} | {c.get('reference_devices')} | "
                f"{', '.join(c.get('compared') or [])} | {100 * max(errs, default=0.0):.4f}% |"
            )
        a("")
        a(
            "The capacitors are the only class compared to a tolerance: their "
            "plates are sized on the 0.005 um grid, so the drawn value "
            "reproduces the schematic value to within 0.04 %. Every other "
            "class compared exactly."
        )
        a("")
    counts = lvs.get("counts", {})
    a(
        "| LVS | "
        f"{lvs.get('status')} | mismatch_count={lvs.get('mismatch_count')}, "
        f"category_counts={lvs.get('category_counts')}, "
        f"nets(layout/reference/matched)={counts.get('nets', {})}, "
        f"devices(layout/reference/matched)={counts.get('devices', {})}, "
        f"pins(layout/reference/matched)={counts.get('pins', {})} |"
    )
    a("")
    mismatches = lvs.get("mismatches", [])
    errors = [m for m in mismatches if m.get("severity") == "error"]
    warnings = [m for m in mismatches if m.get("severity") != "error"]

    if errors:
        a("## Findings (`severity: error`)")
        a("")
        a("| Category | Side | Description | Device / net |")
        a("| --- | --- | --- | --- |")
        for entry in errors[:40]:
            subject = entry.get("device") or entry.get("net") or ""
            a(
                f"| `{entry.get('category')}` | {entry.get('side')} | "
                f"{entry.get('description')} | `{subject}` |"
            )
        if len(errors) > 40:
            a(f"| ... | | {len(errors) - 40} further error entries, see `lvs.json` | |")
        a("")
        by_category = collections.Counter(e.get("category") for e in errors)
        a(f"Error findings by category: `{dict(by_category)}`.")
        a("")

    a("## Disclosed warnings (non-blocking)")
    a("")
    if warnings:
        for entry in warnings:
            a(f"- `{entry.get('category')}` -- {entry.get('description')}")
    else:
        a("- (none)")
    a("")
    a(
        "A `warning` entry never changes `status`; each one records a "
        "dimension this compare could not verify structurally, or a "
        "request-level reconciliation it was given. Read them alongside the "
        "verdict, not instead of it."
    )
    a("")
    a("## Provenance")
    a("")
    a(f"- Record ID: `{args.record_id}`")
    a(
        f"- `klt` version: `{klt_version}` (pinned commit, see "
        "`layout/requirements.txt`)"
    )
    a(
        "- KLayout engine version: "
        f"`{lvs.get('provenance', {}).get('klayout_version')}`"
    )
    a(f"- PDK: `{pdk_info.get('variant')}`, `{pdk_info.get('version')}`")
    a(
        "- PDK pin cross-check: compare `version` above against "
        "`sim/pdk.json`'s `open_pdks_commit` -- this flow does not itself "
        "enforce the pin, consistent with `layout/README.md`'s "
        "trivial-cell flow."
    )
    a(
        f"- Schematic freshness: `design/ldo_3v3in_1v8out.sch` as of commit "
        f"`{args.schematic_sha}`."
    )
    a(
        f"- Layout freshness: `layout/ldo-core/` as of commit "
        f"`{args.layout_sha}`; GDS taken from layout record "
        f"`{args.layout_record_id}`."
    )
    a(f"- Repo state: `{sha}` on `{branch}`" + (" (dirty)" if dirty else ""))
    a("")
    a("## Links")
    a("")
    a(f"- [`{args.cell_name}.gds`]({args.cell_name}.gds) -- copy of the layout record's composed GDS")
    a("- [`xschem_out/ldo_3v3in_1v8out.spice`](xschem_out/ldo_3v3in_1v8out.spice) -- headless schematic netlist")
    a("- [`reference.spice`](reference.spice) -- translated LVS reference")
    a(f"- [`extract.json`](extract.json), [`{args.cell_name}.extract.spice`]({args.cell_name}.extract.spice)")
    a("- [`lvs.request.json`](lvs.request.json), [`lvs.json`](lvs.json)")
    a(
        "- [`reference.neg-cap.spice`](reference.neg-cap.spice), "
        "[`lvs-neg-cap.request.json`](lvs-neg-cap.request.json), "
        "[`lvs-neg-cap.json`](lvs-neg-cap.json) -- the capacitor negative control"
    )
    a("- [`report.md`](report.md) -- `klt report --format github-summary` rendering of `lvs.json`")
    a("")

    print("\n".join(lines))
    return 0 if (is_match and not stray and control_fired) else 1


if __name__ == "__main__":
    sys.exit(main())

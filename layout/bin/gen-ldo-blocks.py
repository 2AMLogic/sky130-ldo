#!/usr/bin/env python3
"""Generate, place, and route the compact sky130 LDO core layout (issues
#15/#33/#461) from `design/ldo_3v3in_1v8out.sch`'s own xschem netlist -- one
`klt gen` block per schematic device (a folded resistor is one block per
fold), composed by `klt gen-compose`, then wired net-for-net by the channel
router in `_ldo_router.py` with the MiM capacitor overlay of `_ldo_caps.py`.

Standard library plus `klayout.db` (drawn with only inside `_ldo_router.py`,
already a `klt` dependency, resolved from `layout/.venv`), matching
`layout/bin/render-record.py`'s otherwise no-extra-runtime-dependency
convention.

Why netlist-driven (issue #33)
------------------------------
The first cut of this script (issue #15) carried a hand-transcribed device
table. That table went stale the moment the schematic grew -- issue #22's
current-limit/soft-start devices, then the rail-to-rail output stage and the
thermal-shutdown comparator, all landed without it, and #17's first LVS
attempt reported `status: mismatch` with 0 of 28 reference devices matched.
Deriving the device set mechanically from the schematic's own netlist (the
same input `layout/bin/gen-ldo-reference-netlist.py` translates into the LVS
reference) removes that drift class structurally: the layout cannot describe
a different device set than the schematic, because it reads the same file.

What is drawn
-------------
* **MOS devices** -- one `klt gen mos_array` block each, `fingers=1`,
  `rows=1`, `cols=<units>`, `dummy=0`, `voltage_flavor="hvi"` (issue #142 --
  see MOS_VOLTAGE_FLAVORS). `cols` splits a device wider than
  `MAX_UNIT_W_UM` into that many *parallel* unit devices of equal width whose
  S/D/G terminals this module's router straps together, so the drawn total
  width is the schematic's own `W * mult` (e.g. the pass device's 5000um as
  50 parallel 100um units). `klt lvs`'s `options.combine_devices` folds the
  strapped units back into one device of the summed width for the compare --
  the reason the reference netlist's single `W=5000U` element matches.
  `fingers>1` is deliberately *not* used: `klt gen`'s multi-finger unit
  leaves the interior diffusions unstrapped, so `klt extract` reads an
  n-finger device as n devices in *series* (each with its own floating gate),
  which is neither the schematic's topology nor foldable.
* **Resistors** -- one `klt gen res_array` block per schematic resistor
  instance. A resistor in `RESISTOR_FOLDS` (`_resistor_bank.py`) is drawn
  with `num=N, rows=N`: N series segments of the schematic `W` whose body
  lengths sum to the schematic `L` exactly, stacked as the rows of one block
  and joined by li1 series straps (issue #253's construction);
  `options.combine_devices` folds the chain back into one device of the
  summed length for the compare. The bank column left of the MOS row holds
  the feedback-divider and compensation resistors; `R_BIAS` (DR-013: one
  straight body) is laid across the full core width above the rails.
* **Capacitors** -- the schematic's four MiM capacitors as stacked-unit
  arrays over the routed core (`_ldo_caps.py`, the #254 demonstrator's
  structure), each plate connected to a real conductor of its net.
* **Body ties** -- one drawn `tap.drawing` tie per body net: an n-well tie
  inside the shared n-well that spans the PMOS group (PMOS bodies -> `VIN`)
  and a substrate tie outside every well (NMOS + poly-resistor bodies ->
  the schematic's `0`). The curated sky130 extraction deck resolves both
  (`docs/cli/extract.md`, "Coverage"), so neither body terminal is left on
  the deck-synthesized `vsubs` fallback.
* **Routing** -- see :func:`_ldo_router.route_composed_cell`.
* **Power rails** -- the two nets that carry the block's full load current
  (the pass device's own drain and source nets, identified mechanically --
  see :func:`identify_power_nets`) are *not* routed as channel trunks at all.
  They get strapped two-level rails above the device row, sized from the
  ratified full-load current and dropout budget in `spec/target-spec.md` and
  from the sheet resistances `klt`'s own parasitics deck declares, never from
  a hand-picked width. See :func:`_power_rails.plan_power_rails` (issue #154).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import _cap_rail_plan
import _ldo_caps
import _resistor_bank
from _layout_record_common import run_klt_json
from _netlist_common import _merge_continuations, parse_x_card
from _spec_constants import read_spec_constants
from _ldo_router import CHANNEL_TOP_UM, TRACK_PITCH_UM, route_composed_cell
from _power_rails import (
    RISER_CLEAR_UM,
    TRUNK_W_UM,
    VIA1_UM,
    ADJ_ENCLOSURE_UM,
    GenError,
    identify_power_nets,
    plan_power_rails,
)

# --------------------------------------------------------------------------
# Schematic -> device-set translation. The model-name maps mirror
# gen-ldo-reference-netlist.py's exactly (same schematic, same two flavors),
# so the layout and the LVS reference can never disagree about which
# schematic element is which device class.
# --------------------------------------------------------------------------

MOS_MODELS = {
    "sky130_fd_pr__nfet_g5v0d10v5": "nfet",
    "sky130_fd_pr__pfet_g5v0d10v5": "pfet",
}

#: Schematic MOS model -> the `klt gen mos_array` `voltage_flavor` whose
#: marker geometry makes an extracted device bind back to *that* model
#: (issue #142). Keyed on the same schematic model token MOS_MODELS is, so
#: the layout's voltage-domain marking is derived from the schematic rather
#: than hand-transcribed per device: adding a flavor to the schematic means
#: adding one row here, and forgetting to is a hard error (see
#: `mos_voltage_flavor`), not a silently-unmarked device.
#:
#: Why this matters: `klt gen mos_array`'s `voltage_flavor="hvi"` draws
#: sky130's `hvi.drawing` (75/20) voltage-domain marker over the unit array,
#: and the curated sky130 extraction deck's own
#: `EXTRACTION_DECK.mos_flavours` entry (`MOSFlavour(marker=(75, 20),
#: flavour="hvi", ...)`) is keyed on exactly that layer. Without it, `klt
#: extract --pdk sky130A` has nothing to key a flavor off and binds every
#: gate to the *1.8V core* subcircuit (`sky130_fd_pr__{n,p}fet_01v8`)
#: instead of the 5V-tolerant `g5v0d10v5` devices the schematic actually
#: instantiates -- so the extracted netlist describes different transistors
#: than the design, and a post-layout re-simulation against it is not
#: comparable to the schematic-side leg at all (see
#: `sim/pex-post-layout/README.md`).
#:
#: The marker is DRC-neutral on this deck by construction, not by hope:
#: `decks/sky130.py`'s own `hvi` layer-name comment records that no rule in
#: the curated sky130 DRC deck reads `hvi`, so every rule keeps applying its
#: general-case threshold to geometry drawn inside it. The DRC record this
#: flow lands is the authority on that either way.
MOS_VOLTAGE_FLAVORS = {
    "sky130_fd_pr__nfet_g5v0d10v5": "hvi",
    "sky130_fd_pr__pfet_g5v0d10v5": "hvi",
}
RES_MODELS = {
    "sky130_fd_pr__res_high_po": "high",
    "sky130_fd_pr__res_xhigh_po": "xhigh",
}

#: Widest single unit device drawn. A schematic device wider than this is
#: split into ceil(W_total / MAX_UNIT_W_UM) equal parallel units, strapped by
#: the router and folded back by `klt lvs`'s options.combine_devices. Keeps
#: the pass device (W_total = 5000um) a ~100um-tall block instead of a
#: 5000um-tall one, without changing the drawn total width.
MAX_UNIT_W_UM = 100.0

#: Function-group assignment by device-name prefix, longest prefix first.
#: Cosmetic (it orders the row and documents the floorplan); an unrecognised
#: name falls into "core" rather than failing, so a new schematic device is
#: never silently dropped from the layout.
GROUP_PREFIXES: list[tuple[str, str]] = [
    ("R_FB", "feedback_divider"),
    ("R_CZ", "compensation"),
    ("R_BIAS", "bias_resistor"),
    ("M_BIAS", "bias_enable"),
    ("M_ENN", "bias_enable"),
    ("M_ENP", "bias_enable"),
    ("M_TAIL", "error_amp"),
    ("M_IN", "error_amp"),
    ("M_MIR", "error_amp"),
    ("M_PASS", "output_pass"),
    ("M_SENSE", "current_limit"),
    ("M_CL", "current_limit"),
    ("M_INV", "soft_start"),
    ("M_SS", "soft_start"),
    ("M_TS", "thermal_shutdown"),
    ("M_TC", "thermal_shutdown"),
    ("M_RC", "thermal_shutdown"),  # regenerative trip comparator (#230)
]

#: Row order for the placed floorplan. Every group listed here is emitted in
#: this order; a group not listed here is appended after them (in first-seen
#: order) rather than dropped.
GROUP_ORDER: list[str] = [
    "bias_resistor",
    "feedback_divider",
    "compensation",
    "bias_enable",
    "error_amp",
    "current_limit",
    "soft_start",
    "thermal_shutdown",
    "output_pass",
    "core",
]

# --- placement geometry ----------------------------------------------------
BLOCK_GAP_UM = 2.0  # between adjacent blocks in the row
GROUP_GAP_UM = 6.0  # between the NMOS/PMOS super-groups
TAP_SLOT_UM = 4.0  # reserved x slot for a drawn body tie

#: Gap between the resistor bank column and the MOS row (the bank stands in
#: for the resistor span the single-row floorplan had, issue #461).
BANK_GAP_UM = 2.0
#: Gap between the top of the rails and the straight bias resistor laid
#: over them, and from the core's left edge to that resistor.
STRIP_GAP_UM = 3.0
STRIP_EDGE_UM = 0.5
#: Left edge of the resistor bank column (its lane drops sit left of it).
BANK_X0_UM = 3.0

# Routing geometry (STUB_W_UM/TRUNK_W_UM/...), the power-rail constants, the
# rail planner, and the klayout.db router live in the sibling modules
# `_power_rails.py` and `_ldo_router.py` (issue #781).


def mos_voltage_flavor(model: str) -> str:
    """The drawn voltage-domain marker for a schematic MOS `model`.

    Hard-fails on a model that MOS_MODELS recognises but MOS_VOLTAGE_FLAVORS
    does not: an unmarked device is not a cosmetic omission, it is a device
    that extracts as the wrong transistor (issue #142), so a future schematic
    that introduces a second MOS flavor must state its marker here rather
    than silently inheriting nothing.
    """
    try:
        return MOS_VOLTAGE_FLAVORS[model]
    except KeyError:
        raise GenError(
            f"{model}: no MOS_VOLTAGE_FLAVORS entry -- add the sky130 "
            "voltage-domain marker this model's devices must be drawn "
            "inside, or `klt extract --pdk` will bind them to the wrong "
            "device flavor (see this module's MOS_VOLTAGE_FLAVORS note)"
        ) from None


# --------------------------------------------------------------------------
# Netlist parsing
# --------------------------------------------------------------------------


def parse_netlist(
    path: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Parse an xschem-generated SPICE netlist into this module's device list.

    Returns ``(devices, capacitors, skipped)``. ``devices`` holds every MOS
    and resistor; ``capacitors`` every plain ``C...`` card (name, both nets,
    value -- `_cap_rail_plan.parse_capacitors`); ``skipped`` holds any other
    element line with no recognised model, reported rather than dropped
    silently.
    """
    text = path.read_text()
    lines = _merge_continuations([ln.rstrip() for ln in text.splitlines()])
    capacitors = _cap_rail_plan.parse_capacitors(text)
    devices: list[dict[str, Any]] = []
    skipped: list[str] = []
    seen_names: dict[str, int] = {}

    for line in lines:
        if not line.startswith(("X", "R", "M")):
            continue
        card = parse_x_card(line, MOS_MODELS.keys() | RES_MODELS.keys())
        if card is None or card.model is None:
            # An element with no model this module draws (a plain R/M card,
            # an X card on an unrecognised subcircuit).
            if line[:1] in ("X", "R", "M"):
                skipped.append(line)
            continue
        name, model, nets, params = card.suffix, card.model, card.nets, card.params

        # The schematic reuses at least one instance name across two
        # sub-blocks (a genuine schematic defect, see this issue's PR). Keep
        # the layout single-valued by suffixing the duplicate rather than
        # silently overwriting the first block's GDS.
        count = seen_names.get(name, 0)
        seen_names[name] = count + 1
        block_id = name if count == 0 else f"{name}__{count + 1}"

        if model in MOS_MODELS:
            if len(nets) != 4:
                raise GenError(f"{name}: expected 4 MOS nets, got {nets}")
            w_um = float(params.get("W", "0"))
            mult = float(params.get("mult", "1"))
            devices.append(
                {
                    "kind": "mos",
                    "id": block_id,
                    "name": name,
                    "flavor": MOS_MODELS[model],
                    "model": model,
                    "voltage_flavor": mos_voltage_flavor(model),
                    "l_um": float(params.get("L", "0")),
                    "w_total_um": w_um * mult,
                    "nets": {
                        "D": nets[0],
                        "G": nets[1],
                        "S": nets[2],
                        "B": nets[3],
                    },
                }
            )
        else:
            if len(nets) != 3:
                raise GenError(f"{name}: expected 3 resistor nets, got {nets}")
            devices.append(
                {
                    "kind": "res",
                    "id": block_id,
                    "name": name,
                    "flavor": RES_MODELS[model],
                    "length_um": float(params.get("L", "0")),
                    "width_um": float(params.get("W", "0")),
                    "nets": {"A": nets[0], "B": nets[1], "W": nets[2]},
                }
            )

    if not devices:
        raise GenError(f"no MOS/resistor devices found in {path}")
    return devices, capacitors, skipped


def assign_group(device: dict[str, Any]) -> str:
    name = device["name"]
    best = ""
    group = "core"
    for prefix, candidate in GROUP_PREFIXES:
        if name.startswith(prefix) and len(prefix) > len(best):
            best, group = prefix, candidate
    return group


def plan_units(w_total_um: float) -> tuple[int, float]:
    """Split a device width into equal parallel units <= MAX_UNIT_W_UM."""
    units = max(1, math.ceil(w_total_um / MAX_UNIT_W_UM - 1e-9))
    return units, w_total_um / units


# --------------------------------------------------------------------------
# klt block generation + placement
# --------------------------------------------------------------------------


def generate_blocks(
    klt: str, pdk_variant: str, out_dir: Path, devices: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    reports: dict[str, dict[str, Any]] = {}
    for device in devices:
        block_id = device["id"]
        if device["kind"] == "mos":
            units, unit_w = plan_units(device["w_total_um"])
            device["units"] = units
            device["unit_w_um"] = unit_w
            params = {
                "w_um": unit_w,
                "l_um": device["l_um"],
                "fingers": 1,
                "rows": 1,
                "cols": units,
                "dummy": 0,
                "topology": "array",
                "flavor": device["flavor"],
                "voltage_flavor": device["voltage_flavor"],
                "gate_contact": True,
            }
            generator = "mos_array"
        else:
            segments = _resistor_bank.plan_fold(device)
            device["segments"] = segments
            device["segment_length_um"] = _resistor_bank.segment_length_um(
                device["length_um"], segments
            )
            params = {
                "length_um": device["segment_length_um"],
                "width_um": device["width_um"],
                "num": segments,
                "rows": segments,
                "dummy": 0,
                "flavor": device["flavor"],
            }
            generator = "res_array"
        report = run_klt_json(
            klt,
            "gen",
            generator,
            "--pdk",
            pdk_variant,
            "--cell-name",
            block_id,
            "--params",
            json.dumps(params),
            "-o",
            str(out_dir / f"{block_id}.gds"),
            error_cls=GenError,
        )
        if device["kind"] == "mos":
            # `klt gen` never *rejects* an unresolvable `voltage_flavor` -- it
            # reports the miss through `drc_hints` and draws no marker (see
            # `_voltage_flavor_mark_layer`'s "None means absent" contract). A
            # silent miss here is exactly the failure mode issue #142 exists
            # to close, so check the report rather than assume the request
            # took effect.
            hints = report.get("drc_hints", {})
            if not hints.get("voltage_flavor_mark_present"):
                raise GenError(
                    f"{block_id}: `klt gen mos_array` resolved no marker layer "
                    f"for voltage_flavor={device['voltage_flavor']!r} on "
                    f"--pdk {pdk_variant} (drc_hints: "
                    f"{json.dumps({k: hints.get(k) for k in ('voltage_flavor', 'voltage_flavor_mark_present')})})"
                    " -- this `klt` build predates sky130 voltage-flavor "
                    "support; bump layout/requirements.txt's pin"
                )
        (out_dir / f"gen.{block_id}.json").write_text(json.dumps(report, indent=2))
        reports[block_id] = report
    return reports


def order_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """MOS row order: every NMOS block, then every PMOS block.

    The flavor split is load-bearing, not cosmetic: the PMOS bodies are tied
    through one shared n-well drawn across the whole PMOS span, and `klt
    extract` decides a device's flavor by n-well containment (`pfet_active =
    active & nwell`). A well drawn over an interleaved NMOS block would
    re-type it. Within each super-group, blocks keep their schematic order,
    grouped by function per GROUP_ORDER, so the row still reads like
    `design/README.md`'s own functional grouping.
    """

    def group_rank(device: dict[str, Any]) -> int:
        group = device["group"]
        return GROUP_ORDER.index(group) if group in GROUP_ORDER else len(GROUP_ORDER)

    def super_group(device: dict[str, Any]) -> int:
        return 1 if device["flavor"] == "nfet" else 2

    mos = [d for d in devices if d["kind"] == "mos"]
    return sorted(
        mos,
        key=lambda d: (super_group(d), group_rank(d), d["index"]),
    )


def plan_mos_row(
    devices: list[dict[str, Any]], reports: dict[str, dict[str, Any]], x0: float
) -> dict[str, Any]:
    """Pack every MOS block into one bottom-aligned row from ``x0`` and
    reserve the two body-tie slots: the substrate tie at the head of the
    NMOS span, the n-well tie at the head of the PMOS span. Returns the
    placement plan the compose request and the router both read."""
    order: list[str] = []
    origins: dict[str, dict[str, float]] = {}
    placed: dict[str, dict[str, float]] = {}

    x_cursor = x0 + GROUP_GAP_UM
    # Substrate tie sits at the head of the NMOS span, outside every n-well.
    subtap_x = x_cursor + TAP_SLOT_UM / 2
    x_cursor += TAP_SLOT_UM + GROUP_GAP_UM
    seen_pmos = False
    nwtap_x = nwell_x0 = nwell_x1 = None
    for device in devices:
        block_id = device["id"]
        bbox = reports[block_id]["bbox_um"]
        is_pmos = device["flavor"] == "pfet"
        if is_pmos and not seen_pmos:
            seen_pmos = True
            x_cursor += GROUP_GAP_UM
            nwtap_x = x_cursor + TAP_SLOT_UM / 2
            nwell_x0 = x_cursor - 1.0
            x_cursor += TAP_SLOT_UM + BLOCK_GAP_UM
        origin_x = x_cursor - bbox["x0"]
        origin_y = -bbox["y0"]
        origins[block_id] = {"x": origin_x, "y": origin_y}
        placed[block_id] = {
            "x0": bbox["x0"] + origin_x,
            "y0": 0.0,
            "x1": bbox["x1"] + origin_x,
            "y1": bbox["y1"] + origin_y,
        }
        order.append(block_id)
        x_cursor = placed[block_id]["x1"] + BLOCK_GAP_UM
        if is_pmos:
            nwell_x1 = placed[block_id]["x1"] + 1.0
        device["placed_bbox_um"] = placed[block_id]

    if subtap_x is None or nwtap_x is None or nwell_x0 is None or nwell_x1 is None:
        raise GenError("placement produced no NMOS or no PMOS span to tie")

    return {
        "order": order,
        "origins_um": origins,
        "placed_bboxes_um": placed,
        "row_width_um": x_cursor,
        "row_height_um": max(b["y1"] for b in placed.values()),
        "subtap_x_um": subtap_x,
        "nwtap_x_um": nwtap_x,
        "nwell_x0_um": nwell_x0,
        "nwell_x1_um": nwell_x1,
        "block_gap_um": BLOCK_GAP_UM,
        "group_gap_um": GROUP_GAP_UM,
    }


def _place(device: dict[str, Any], box: dict[str, float]) -> None:
    device["placed_bbox_um"] = box


def build_compose_request(
    out_dir: Path,
    pdk_variant: str,
    plan: dict[str, Any],
    cell_name: str,
) -> dict[str, Any]:
    blocks = []
    for block_id in plan["order"]:
        entry: dict[str, Any] = {"id": block_id, "generator_report": f"gen.{block_id}.json"}
        orientation = plan.get("orientations", {}).get(block_id, "none")
        if orientation != "none":
            entry["orientation"] = orientation
        blocks.append(entry)
    return {
        "schema": "klt.gen_compose.request/1",
        "pdk": {"variant": pdk_variant},
        "blocks": blocks,
        "placement": {
            "strategy": "explicit",
            "order": plan["order"],
            "origins_um": plan["origins_um"],
        },
        "options": {
            "cell_name": cell_name,
            "output": str(out_dir / f"{cell_name}.placed.gds"),
        },
    }


# --------------------------------------------------------------------------
# Routing
# --------------------------------------------------------------------------


def collect_terminals(
    devices: list[dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    plan: dict[str, Any],
    resistor_chain_ends: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Map every schematic net to the composed-frame port positions it owns.

    A MOS block's `units` parallel unit devices all belong to the same
    schematic device, so every unit's S/D/G port joins the same net -- that
    strapping is what makes the drawn units a single `W_total`-wide device
    after `klt lvs`'s options.combine_devices folds them.

    A resistor contributes only its two chain ends (``resistor_chain_ends``,
    from `_resistor_bank`): the joints between a folded resistor's segments
    are drawn as straps by the router and are not net terminals.
    """
    nets: dict[str, list[dict[str, Any]]] = {}
    for device in devices:
        if device["kind"] != "mos":
            continue
        block_id = device["id"]
        offset = plan["origins_um"][block_id]
        ports = {p["name"]: p for p in reports[block_id]["ports"]}
        terminal_ports = {
            "S": [f"U{i}_S" for i in range(device["units"])],
            "D": [f"U{i}_D" for i in range(device["units"])],
            "G": [f"U{i}_G" for i in range(device["units"])],
        }
        for terminal, port_names in terminal_ports.items():
            net = device["nets"][terminal]
            for port_name in port_names:
                port = ports.get(port_name)
                if port is None:
                    raise GenError(f"{block_id}: generator reported no {port_name}")
                # A source/drain port is a *pad*, not a point: the generator
                # reports the port's own extent as `width_um`, along y for
                # the 0/180-degree (side-facing) ports this row's blocks
                # present. The power-rail path contacts that whole extent
                # rather than its midpoint, so it is carried here.
                extent_um = float(port.get("width_um") or 0.0)
                vertical_pad = int(round(float(port.get("direction_deg", 0)))) % 180 == 0
                y_um = port["y_um"] + offset["y"]
                half = extent_um / 2.0 if vertical_pad else 0.0
                nets.setdefault(net, []).append(
                    {
                        "block": block_id,
                        "port": port_name,
                        "terminal": terminal,
                        "x_um": port["x_um"] + offset["x"],
                        "y_um": y_um,
                        "pad_y0_um": y_um - half,
                        "pad_y1_um": y_um + half,
                        "riser": terminal == "G",
                        "block_top_um": plan["placed_bboxes_um"][block_id]["y1"],
                    }
                )
    for end in resistor_chain_ends or []:
        nets.setdefault(end["net"], []).append(
            {
                "block": end["block"],
                "port": end["port"],
                "terminal": end["terminal"],
                "x_um": end["x_um"],
                "y_um": end["y_um"],
                "pad_y0_um": end["pad_y0_um"],
                "pad_y1_um": end["pad_y1_um"],
                "riser": False,
                "block_top_um": end["block_top_um"],
                "drop_x_um": end["drop_x_um"],
                "met1_drop": bool(end.get("met1_drop")),
                "land_only": False,
            }
        )
    return nets


def assign_tracks(
    nets: dict[str, list[dict[str, Any]]],
    body_nets: dict[str, str],
    power_nets: dict[str, dict[str, Any]],
) -> dict[str, float]:
    """One horizontal met1 trunk per *signal* net, in the channel below the row.

    Tracks are ordered by each net's leftmost terminal so a net's trunk sits
    near the blocks it serves, which keeps the drawn trunk lengths (and the
    riser count crossing them) close to the minimum this single-channel
    topology allows.

    The load-current nets are deliberately absent: they are drawn as rails
    above the row instead (:func:`plan_power_rails`), so they neither occupy
    a signal track nor lengthen every other net's li1 drop past a wide rail.
    """
    routed = sorted(
        (net for net in nets if net not in power_nets),
        key=lambda net: (min(t["x_um"] for t in nets[net]), net),
    )
    tracks: dict[str, float] = {}
    for index, net in enumerate(routed):
        tracks[net] = CHANNEL_TOP_UM - index * TRACK_PITCH_UM
    for net in body_nets.values():
        if net not in tracks and net not in power_nets:
            raise GenError(f"body net {net} has no routed terminals")
    return tracks


def met2_obstacles(
    nets: dict[str, list[dict[str, Any]]], tracks: dict[str, float], rail_plan: dict[str, Any]
) -> list[dict[str, float]]:
    """Every met2 / via1 rectangle the core draws above the channel, for the
    capacitor overlay's clearance bookkeeping: gate risers (their met2 runs
    and both via1 landings), each band-1 terminal's transition pad and its
    met2 sense riser, and the hot rail bands' met2."""
    rects: list[dict[str, float]] = []
    transition = rail_plan["transition_y_um"]
    for net, terminals in nets.items():
        if net in rail_plan["rails"]:
            continue
        for t in terminals:
            x = t["x_um"]
            if t.get("land_only"):
                continue
            if t.get("met1_drop"):
                continue
            if t["riser"]:
                x = t["x_um"]
            elif t.get("drop_x_um") is not None:
                x = t["drop_x_um"]
            # Every li1 drop lands on its trunk through an mcon; a via1
            # landing next to one is a stacked-cut risk the overlay avoids.
            rects.append({"x0": x - 0.2, "y0": tracks[net] - 0.2, "x1": x + 0.2, "y1": tracks[net] + 0.2})
    for net, terminals in nets.items():
        for t in terminals:
            x = t["x_um"]
            if t.get("land_only"):
                continue
            if t["riser"]:
                top = t["block_top_um"] + RISER_CLEAR_UM + TRUNK_W_UM / 2
                rects.append({"x0": x - TRUNK_W_UM / 2, "y0": tracks[net] - TRUNK_W_UM / 2, "x1": x + TRUNK_W_UM / 2, "y1": top})
                pad_y = t["block_top_um"] + RISER_CLEAR_UM
                rects.append({"x0": x - VIA1_UM / 2, "y0": pad_y - VIA1_UM / 2, "x1": x + VIA1_UM / 2, "y1": pad_y + VIA1_UM / 2})
                rects.append({"x0": x - VIA1_UM / 2, "y0": tracks[net] - VIA1_UM / 2, "x1": x + VIA1_UM / 2, "y1": tracks[net] + VIA1_UM / 2})
    for net in rail_plan["order"]:
        rail = rail_plan["rails"][net]
        rects.append({"x0": rail["hot_x0_um"], "y0": rail["y0_um"], "x1": rail["hot_x1_um"], "y1": rail["y1_um"]})
        if rail["band"] != 1:
            continue
        for t in nets.get(net, []):
            x = t["x_um"]
            if t.get("land_only") or t["block"] == rail["pass_device"]:
                continue
            pad_half = VIA1_UM / 2 + ADJ_ENCLOSURE_UM
            rects.append({"x0": x - TRUNK_W_UM / 2, "y0": transition - pad_half, "x1": x + TRUNK_W_UM / 2, "y1": transition + pad_half})
            rects.append({"x0": x - TRUNK_W_UM / 2, "y0": transition - pad_half, "x1": x + TRUNK_W_UM / 2, "y1": rail["y0_um"] + rail["tail_width_um"]})
    return rects


# --------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--klt", required=True)
    ap.add_argument("--pdk-variant", required=True)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--cell-name", default="ldo_core")
    ap.add_argument(
        "--netlist",
        required=True,
        type=Path,
        help="xschem-generated SPICE netlist of design/ldo_3v3in_1v8out.sch",
    )
    ap.add_argument(
        "--pins",
        default="VOUT,VREF,EN,VIN",
        help="comma-separated top-level pin nets (labelled for `klt extract --pins`)",
    )
    ap.add_argument(
        "--spec",
        required=True,
        type=Path,
        help=(
            "spec/target-spec.md -- the ratified load current and dropout "
            "budget the power rails are sized from (issue #154)"
        ),
    )
    ap.add_argument(
        "--deck",
        default="sky130",
        help="klt deck to read sheet resistances and minimum widths from",
    )
    args = ap.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    devices, capacitors, skipped = parse_netlist(args.netlist)
    for index, device in enumerate(devices):
        device["index"] = index
        device["group"] = assign_group(device)

    reports = generate_blocks(args.klt, args.pdk_variant, out_dir, devices)
    mos_order = order_devices(devices)
    resistors = [d for d in devices if d["kind"] == "res"]
    bank_resistors = [d for d in resistors if d["name"] not in _resistor_bank.STRIP_RESISTORS]
    strip_resistors = [d for d in resistors if d["name"] in _resistor_bank.STRIP_RESISTORS]
    if len(strip_resistors) != 1:
        raise GenError(
            "the compact floorplan lays exactly one straight resistor over the "
            f"rails (STRIP_RESISTORS), found {len(strip_resistors)}"
        )
    strip = strip_resistors[0]

    power_nets = identify_power_nets(mos_order)
    bank_plan = _resistor_bank.plan_resistor_bank(
        bank_resistors, reports, power_nets, x0=BANK_X0_UM, y0=0.0
    )
    mos_x0 = bank_plan["extent_um"]["x1"] + BANK_GAP_UM
    mos_plan = plan_mos_row(mos_order, reports, mos_x0)
    for device in bank_resistors:
        _place(device, bank_plan["placed_bboxes_um"][device["id"]])

    spec = read_spec_constants(args.spec)
    body_nets = {
        "pmos": next(d["nets"]["B"] for d in mos_order if d["flavor"] == "pfet"),
        "nmos": next(d["nets"]["B"] for d in mos_order if d["flavor"] == "nfet"),
    }
    for device in mos_order:
        expected = body_nets["pmos" if device["flavor"] == "pfet" else "nmos"]
        if device["nets"]["B"] != expected:
            raise GenError(
                f"{device['id']}: body net {device['nets']['B']} differs from the "
                f"shared {device['flavor']} body net {expected} -- this layout ties "
                "each flavor's bodies with one drawn tie, so a per-device body net "
                "would need its own tie"
            )

    # Pass 1: rails from the MOS row and the bank, to learn where the rail
    # bands end; the straight resistor is laid above them.
    nets = collect_terminals(mos_order, reports, mos_plan, bank_plan["chain_ends"])
    rail_plan = plan_power_rails(nets, power_nets, mos_plan, body_nets, spec, args.deck)
    core_x1 = max(rail["x1_um"] for rail in rail_plan["rails"].values())
    strip_plan = _resistor_bank.plan_strip_resistor(
        strip,
        reports[strip["id"]],
        power_nets,
        rail_top_um=rail_plan["top_y_um"],
        core_width_um=core_x1,
        gap_um=STRIP_GAP_UM,
        edge_um=STRIP_EDGE_UM,
    )
    _place(strip, strip_plan["bbox_um"])
    nets = collect_terminals(mos_order, reports, mos_plan, bank_plan["chain_ends"] + strip_plan["chain_ends"])
    tracks = assign_tracks(nets, body_nets, power_nets)
    rail_plan = plan_power_rails(nets, power_nets, mos_plan, body_nets, spec, args.deck)

    # Capacitor overlay over the routed core.
    channel_bottom = min(tracks.values()) - TRUNK_W_UM / 2
    outline = {"x0_um": 0.0, "y0_um": channel_bottom, "x1_um": core_x1, "y1_um": rail_plan["top_y_um"]}
    cap_plan = _ldo_caps.plan_capacitors(
        capacitors,
        _ldo_caps.deck_constants(args.deck),
        outline,
        rail_plan["rails"],
        tracks,
        bank_top_um=bank_plan["extent_um"]["y1"],
        transition_y_um=rail_plan["transition_y_um"],
        met2_obstacles=met2_obstacles(nets, tracks, rail_plan),
    )
    for net, xs in cap_plan["landings"].items():
        for x in xs:
            nets.setdefault(net, []).append(
                {
                    "block": "capacitor_overlay",
                    "port": "landing",
                    "terminal": "landing",
                    "x_um": x,
                    "y_um": None,
                    "pad_y0_um": None,
                    "pad_y1_um": None,
                    "riser": False,
                    "block_top_um": None,
                    "land_only": True,
                }
            )
    # Pass 3: the rails' sense tails must reach the plate landings.
    rail_plan = plan_power_rails(nets, power_nets, mos_plan, body_nets, spec, args.deck)
    for net in ("VIN", "VOUT"):
        rail = rail_plan["rails"][net]
        for x in cap_plan["landings"].get(net, []):
            if not (rail["x0_um"] <= x <= rail["x1_um"]):
                raise GenError(f"{net} rail tail does not reach the capacitor landing at x={x:.3f}")
    pin_nets = [p for p in args.pins.split(",") if p]

    plan = {
        "order": mos_plan["order"] + bank_plan["order"] + [strip_plan["block"]],
        "origins_um": {
            **mos_plan["origins_um"],
            **bank_plan["origins_um"],
            strip_plan["block"]: strip_plan["origin"],
        },
        "orientations": {
            **bank_plan["orientations"],
            strip_plan["block"]: strip_plan["orientation"],
        },
        "placed_bboxes_um": {
            **mos_plan["placed_bboxes_um"],
            **bank_plan["placed_bboxes_um"],
            strip_plan["block"]: strip_plan["bbox_um"],
        },
        "row_width_um": mos_plan["row_width_um"],
        "row_height_um": mos_plan["row_height_um"],
        "subtap_x_um": mos_plan["subtap_x_um"],
        "nwtap_x_um": mos_plan["nwtap_x_um"],
        "nwell_x0_um": mos_plan["nwell_x0_um"],
        "nwell_x1_um": mos_plan["nwell_x1_um"],
        "block_gap_um": BLOCK_GAP_UM,
        "group_gap_um": GROUP_GAP_UM,
    }
    groups: list[dict[str, Any]] = []
    placed_all = plan["placed_bboxes_um"]
    for group in GROUP_ORDER:
        members = [d["id"] for d in devices if d["group"] == group]
        if not members:
            continue
        groups.append(
            {
                "group": group,
                "blocks": members,
                "x0_um": min(placed_all[b]["x0"] for b in members),
                "x1_um": max(placed_all[b]["x1"] for b in members),
                "height_um": max(placed_all[b]["y1"] for b in members),
            }
        )
    plan["groups"] = groups

    request = build_compose_request(out_dir, args.pdk_variant, plan, args.cell_name)
    request_path = out_dir / "compose.request.json"
    request_path.write_text(json.dumps(request, indent=2))
    compose_report = run_klt_json(
        args.klt, "gen-compose", str(request_path), error_cls=GenError
    )
    (out_dir / "compose.json").write_text(json.dumps(compose_report, indent=2))

    routing = route_composed_cell(
        out_dir / f"{args.cell_name}.placed.gds",
        out_dir / f"{args.cell_name}.gds",
        args.cell_name,
        nets,
        tracks,
        plan,
        body_nets,
        rail_plan,
        bank_plan=bank_plan,
        cap_plan=cap_plan,
    )

    floorplan = {
        "source_netlist": str(args.netlist),
        "device_count": len(devices),
        "mos_count": sum(1 for d in devices if d["kind"] == "mos"),
        "res_count": sum(1 for d in devices if d["kind"] == "res"),
        "cap_count": len(capacitors),
        # Per-marker MOS counts (issue #142). Every MOS block is drawn inside
        # its schematic model's own voltage-domain marker, so this is also
        # the count `klt extract --pdk` should bind to that flavor's real
        # subcircuit -- the number the LVS/PEX records are checked against.
        "mos_voltage_flavor_counts": {
            flavor: sum(
                1
                for d in devices
                if d["kind"] == "mos" and d["voltage_flavor"] == flavor
            )
            for flavor in sorted(
                {d["voltage_flavor"] for d in devices if d["kind"] == "mos"}
            )
        },
        "block_count": len(plan["order"]),
        "undrawn_elements": skipped,
        "max_unit_w_um": MAX_UNIT_W_UM,
        "row_x0_um": mos_x0,
        "row_width_um": plan["row_width_um"],
        "row_height_um": plan["row_height_um"],
        "groups": plan["groups"],
        "body_nets": body_nets,
        "power_nets": power_nets,
        "pin_nets": pin_nets,
        "resistor_bank": bank_plan,
        "strip_resistor": strip_plan,
        "capacitors": cap_plan,
        "devices": [
            {
                "id": d["id"],
                "name": d["name"],
                "kind": d["kind"],
                "group": d["group"],
                "flavor": d["flavor"],
                "model": d.get("model"),
                "voltage_flavor": d.get("voltage_flavor"),
                "units": d.get("units", 1),
                "unit_w_um": d.get("unit_w_um"),
                "w_total_um": d.get("w_total_um"),
                "l_um": d.get("l_um"),
                "length_um": d.get("length_um"),
                "width_um": d.get("width_um"),
                "segments": d.get("segments"),
                "segment_length_um": d.get("segment_length_um"),
                "nets": d["nets"],
                "placed_bbox_um": d["placed_bbox_um"],
            }
            for d in mos_order + bank_resistors + [strip]
        ],
        "routing": routing,
    }
    (out_dir / "floorplan.json").write_text(json.dumps(floorplan, indent=2))

    print(
        json.dumps(
            {
                "devices": floorplan["device_count"],
                "blocks": floorplan["block_count"],
                "undrawn_elements": skipped,
                "capacitors": [
                    (b["name"], b["unit_side_um"], b["planned_total_f"]) for b in cap_plan["blocks"]
                ],
                "routing": {
                    k: v
                    for k, v in routing.items()
                    if k not in ("nets", "body_ties", "power_rails", "resistor_bank")
                },
                "power_rails": [
                    {
                        "net": r["net"],
                        "band": r["band"],
                        "levels": r["levels"],
                        "tail_levels": r["tail_levels"],
                        "width_um": round(r["sizing"]["width_um"], 3),
                        "required_width_um": round(r["sizing"]["required_width_um"], 3),
                        "width_clamped": r["sizing"]["width_clamped"],
                        "resistance_ohm": round(r["sizing"]["resistance_ohm"], 4),
                        "ir_drop_v": round(r["sizing"]["ir_drop_v"], 6),
                    }
                    for r in routing["power_rails"]["rails"]
                ],
                "compose": {
                    "bbox_um": compose_report.get("bbox_um"),
                    "unrouted_nets": compose_report.get("unrouted_nets"),
                },
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

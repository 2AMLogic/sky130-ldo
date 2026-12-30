"""Folded-resistor bank planning for the compact LDO core (issue #461).

Standard library only (``klayout.db`` is never imported here), so
``layout/tests/`` can exercise the bank planner under the repo's plain
``python3``.

Why a bank
----------
The single-row floorplan issues #15/#33 landed put every resistor in the
device row, so the core was as wide as its longest poly body. The #459 area
study found the MOS domain is only ~340 um wide and that the four
feedback/compensation resistors fit in a ~100 um column to its left if each
long body is folded into series segments stacked as rows of a bank. The
fold qualification is not this module's to decide: ``RESISTOR_FOLDS`` states
the segment count each resistor is drawn at and names the record that
qualified it (``layout/folded-res-qual/pvt-reports/20261017-031511-76e0ba72``,
issue #263). A resistor with no entry is drawn unfolded; one that then does
not fit the bank is a hard error, never a silent fold.

What is planned here
--------------------
* ``plan_fold`` -- the segment count per resistor, with the grid check
  ``segment_length_um`` (the drawn lengths must sum to the schematic ``L``
  exactly), which ``gen-folded-res-qual.py`` imports from here.
* ``oriented_report`` -- a ``klt gen res_array`` report reflected through a
  ``gen-compose`` block ``orientation``, so the planner and the router read
  the same port positions the composed stream will have.
* ``plan_resistor_bank`` -- every resistor block stacked bottom-to-top in a
  column, each with a chain-end drop plan: a chain end whose straight drop
  to the channel would cross a block below it jogs into a vertical lane on
  its own side of the bank instead, so no two drops and no drop and resistor
  body ever share li1. A chain end on a load-current net rises to its rail
  instead (``_power_rails.identify_power_nets``).
* ``plan_strip_resistor`` -- a resistor that must stay one straight body
  (``R_BIAS``, DR-013) placed as a full-width strip above the rails, with its
  load-current end over the pass device's rail band.

Electrical equivalence of a fold, the li1 resistance of a lane drop, and the
coupling of the overlay above the bank are all outside what this module
claims; see ``layout/ldo-core/floorplan.md``.
"""

from __future__ import annotations

from typing import Any

#: Segment count per schematic resistor, and the record that qualified it.
#: R_FB_A is QUALIFIED at N=2..6 by the #263 record (deterministic, M1 and
#: M2 gates all pass; j4 sensitivity does not flip the verdict); R_FB_B and
#: R_FB_C are the same body and fold identically so the divider ratio is
#: preserved to first order (the #459 budget's ``r_fb_a`` row). The smallest
#: qualified count is used: it is the one with the smallest deterministic
#: shift. R_BIAS is deliberately absent -- DR-013 ratifies it as one straight
#: body, and the 2026-10-29 ruling (issue #461) rejects any R_BIAS fold.
RESISTOR_FOLDS: dict[str, int] = {
    "R_FB_A": 2,
    "R_FB_B": 2,
    "R_FB_C": 2,
}

#: Resistors that are never placed in the bank: one straight body laid
#: across the full core width instead (``plan_strip_resistor``).
STRIP_RESISTORS: frozenset[str] = frozenset({"R_BIAS"})

#: Longest body (um) a bank row may hold; a longer resistor must be folded.
BANK_MAX_BODY_UM = 100.0

#: Vertical gap between stacked resistor blocks. Their psdm/urpm/npc marker
#: layers are drawn per block; the official deck's marker spacing is what
#: this gap has to satisfy (1.0 um, verified by the layout record's own DRC).
BANK_BLOCK_GAP_UM = 1.0

#: Lane geometry: li1 drops in the lanes beside the bank. Each lane drop is
#: STUB_W_UM wide (the same li1 the channel drops use) on a pitch that keeps
#: adjacent lane drops >= 0.4 um apart.
BANK_LANE_PITCH_UM = 0.6
#: Distance from the outermost block edge to the innermost lane's centre.
#: A series strap is as wide as the end pads it joins (2.2 um) and so
#: overhangs the block edge by 0.655 um; the lane clears it by >= 0.17.
BANK_LANE_INSET_UM = 1.0
#: li1 clearance a straight drop needs from any block below it.
BANK_DROP_CLEARANCE_UM = 0.5

#: sky130 manufacturing grid, for the fold's exactness check.
GRID_UM = 0.005


class GenError(RuntimeError):
    pass


def segment_length_um(total_l_um: float, segments: int) -> float:
    """Equal-segment body length, exact on the manufacturing grid.

    Shared by production and the ``gen-folded-res-qual.py`` qualification:
    the drawn lengths must sum to the schematic ``L`` rather than drift by a
    rounding residue, so a split that is not exact on the 0.005 um grid is
    refused.
    """
    if segments < 1:
        raise GenError(f"segments must be >= 1, got {segments}")
    seg = total_l_um / segments
    if abs(round(seg / GRID_UM) * GRID_UM - seg) > 1e-9:
        raise GenError(
            f"L={total_l_um} um / N={segments} = {seg} um is not on the "
            f"{GRID_UM} um grid -- pick an N that divides L exactly"
        )
    return round(seg / GRID_UM) * GRID_UM


def plan_fold(device: dict[str, Any]) -> int:
    """Segments this resistor is drawn as, from RESISTOR_FOLDS.

    An unfolded resistor that would not fit one bank row is an error, not
    an improvised fold: a fold changes the body's electrical behaviour and
    is only allowed at a count the #263 record qualified.
    """
    name = device["name"]
    if name in STRIP_RESISTORS:
        return 1
    segments = RESISTOR_FOLDS.get(name, 1)
    if segments > 1:
        segment_length_um(device["length_um"], segments)
        return segments
    if device["length_um"] > BANK_MAX_BODY_UM:
        raise GenError(
            f"{name}: L={device['length_um']} um exceeds the {BANK_MAX_BODY_UM} um "
            "bank row and has no RESISTOR_FOLDS entry -- add a fold count the "
            "layout/folded-res-qual record qualified, or place it as a strip"
        )
    return 1


def chain_ends(segments: int) -> list[tuple[str, str]]:
    """``res_array`` port names of a chain's two ends.

    ``res_array`` with ``rows=num`` orders its units boustrophedon (R0's A
    left / B right, R1's A right / B left, ...). Segment ``i``'s B pad and
    segment ``i+1``'s A pad therefore share an x on adjacent rows, which is
    what the series strap relies on (``series_joints``); the chain runs
    ``R0_A -> ... -> R(n-1)_B``.
    """
    if segments < 1:
        raise GenError(f"segments must be >= 1, got {segments}")
    return [("R0_A", "A"), (f"R{segments - 1}_B", "B")]


def series_joints(segments: int) -> list[tuple[str, str]]:
    """Consecutive ``(from_port, to_port)`` pairs joined by a series strap."""
    if segments < 1:
        raise GenError(f"segments must be >= 1, got {segments}")
    return [(f"R{i}_B", f"R{i + 1}_A") for i in range(segments - 1)]


def orient_point(x: float, y: float, orientation: str) -> tuple[float, float]:
    """``gen-compose``'s ``blocks[].orientation`` point transform.

    Only the flips this module uses are supported: ``mirror_x`` negates
    local x (a block's right-edge port moves to its left edge and vice
    versa), ``rotate_180`` negates both x and y (that, plus the rows
    swapping top for bottom), ``none`` leaves it alone.
    """
    if orientation == "mirror_x":
        return -x, y
    if orientation == "rotate_180":
        return -x, -y
    if orientation == "none":
        return x, y
    raise GenError(f"unsupported block orientation {orientation!r}")


_DIRECTION_MAP = {
    "none": {0: 0, 90: 90, 180: 180, 270: 270},
    "mirror_x": {0: 180, 90: 90, 180: 0, 270: 270},
    "rotate_180": {0: 180, 90: 270, 180: 0, 270: 90},
}


def oriented_report(report: dict[str, Any], orientation: str) -> dict[str, Any]:
    """A ``klt gen`` report reflected through a block orientation.

    Returns the block's ``bbox_um`` and ``ports`` (with ``x_um``, ``y_um``
    and ``direction_deg`` remapped) in the block's own local frame *after*
    the orientation, i.e. the frame ``gen-compose`` translates by the
    block's origin -- so ``port.x_um + origin.x`` is the composed position
    whatever the orientation.
    """
    bbox = report["bbox_um"]
    x0, y0 = orient_point(bbox["x0"], bbox["y0"], orientation)
    x1, y1 = orient_point(bbox["x1"], bbox["y1"], orientation)
    ports = []
    for port in report["ports"]:
        px, py = orient_point(port["x_um"], port["y_um"], orientation)
        ports.append(
            {
                **port,
                "x_um": px,
                "y_um": py,
                "direction_deg": _DIRECTION_MAP[orientation][int(round(float(port.get("direction_deg", 0)))) % 360],
            }
        )
    return {
        "bbox_um": {"x0": min(x0, x1), "y0": min(y0, y1), "x1": max(x0, x1), "y1": max(y0, y1)},
        "ports": ports,
    }


def _choose_orientation(device: dict[str, Any], power_nets: dict[str, Any], alternate: bool) -> str:
    """Which way a bank block faces.

    The chain end that belongs to a load-current net rises out of the bank,
    so it has to sit on the block's *top* row with nothing of its own block
    above it. ``res_array``'s boustrophedon puts ``R(n-1)_B`` on the top
    row and ``R0_A`` on the bottom one; ``rotate_180`` swaps the rows (and
    the sides), so a block whose ``A`` end rises is rotated and one whose
    ``B`` end rises is not. A block with no rising end alternates sides so
    the lane drops of consecutive blocks balance left and right.
    """
    a_power = device["nets"]["A"] in power_nets
    b_power = device["nets"]["B"] in power_nets
    if a_power and b_power:
        raise GenError(
            f"{device['name']}: both terminals are load-current nets -- a bank "
            "block can rise to one rail only"
        )
    if a_power:
        return "rotate_180"
    if b_power:
        return "none"
    return "mirror_x" if alternate else "none"


def _bank_order(resistors: list[dict[str, Any]], power_nets: dict[str, Any]) -> list[dict[str, Any]]:
    """Bottom-to-top bank order.

    Unfolded resistors first (the shortest bodies, whose ends drop straight
    through to the channel), then folded ones; a resistor with a rising
    chain end goes last so nothing is stacked above its riser. Schematic
    order is kept within each class.
    """

    def rank(device: dict[str, Any]) -> tuple[int, int, int]:
        rises = any(device["nets"][t] in power_nets for t in ("A", "B"))
        return (1 if rises else 0, 1 if device["segments"] > 1 else 0, device["index"])

    return sorted(resistors, key=rank)


def plan_resistor_bank(
    resistors: list[dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    power_nets: dict[str, Any],
    x0: float,
    y0: float,
) -> dict[str, Any]:
    """Stack every bank resistor bottom-to-top from ``(x0, y0)``.

    Returns, per block, its orientation, origin (``gen-compose`` frame),
    placed bbox and chain-end/joint geometry in composed coordinates, plus
    the lane positions. Nothing here draws; ``_ldo_router.py`` reads this
    plan. ``resistors`` carry ``segments`` from :func:`plan_fold`.
    """
    order = _bank_order(resistors, power_nets)
    blocks: dict[str, dict[str, Any]] = {}
    placed: list[dict[str, Any]] = []
    chain_ends_plan: list[dict[str, Any]] = []
    joints: list[dict[str, Any]] = []
    y_cursor = y0
    alternate = False
    left_edge = x0
    right_edge = x0

    for device in order:
        block_id = device["id"]
        orientation = _choose_orientation(device, power_nets, alternate)
        if not any(device["nets"][t] in power_nets for t in ("A", "B")):
            alternate = not alternate
        oriented = oriented_report(reports[block_id], orientation)
        bbox = oriented["bbox_um"]
        origin = {"x": left_edge - bbox["x0"], "y": y_cursor - bbox["y0"]}
        box = {
            "x0": bbox["x0"] + origin["x"],
            "y0": bbox["y0"] + origin["y"],
            "x1": bbox["x1"] + origin["x"],
            "y1": bbox["y1"] + origin["y"],
        }
        placed.append({"id": block_id, "orientation": orientation, "origin": origin, "bbox_um": box})
        right_edge = max(right_edge, box["x1"])
        blocks[block_id] = {
            "name": device["name"],
            "orientation": orientation,
            "segments": device["segments"],
            "segment_length_um": segment_length_um(device["length_um"], device["segments"]),
            "bbox_um": box,
        }
        y_cursor = box["y1"] + BANK_BLOCK_GAP_UM

    # Chain ends and joints, in composed coordinates.
    for entry in placed:
        block_id = entry["id"]
        device = next(d for d in order if d["id"] == block_id)
        oriented = oriented_report(reports[block_id], entry["orientation"])
        by_name = {p["name"]: p for p in oriented["ports"]}
        origin = entry["origin"]
        box = entry["bbox_um"]

        for from_port, to_port in series_joints(device["segments"]):
            a, b = by_name[from_port], by_name[to_port]
            if abs(a["x_um"] - b["x_um"]) > 1e-6:
                raise GenError(
                    f"{block_id}: {from_port} and {to_port} are not vertically "
                    "aligned -- res_array's row order is not the boustrophedon "
                    "the series strap assumes"
                )
            joints.append(
                {
                    "block": block_id,
                    "from": from_port,
                    "to": to_port,
                    "x_um": a["x_um"] + origin["x"],
                    "y0_um": min(a["y_um"], b["y_um"]) + origin["y"],
                    "y1_um": max(a["y_um"], b["y_um"]) + origin["y"],
                    "pad_w_um": min(a["width_um"], b["width_um"]),
                }
            )

        for port_name, terminal in chain_ends(device["segments"]):
            port = by_name[port_name]
            net = device["nets"][terminal]
            half = float(port.get("width_um") or 0.0) / 2.0
            end = {
                "block": block_id,
                "port": port_name,
                "terminal": terminal,
                "net": net,
                "x_um": port["x_um"] + origin["x"],
                "y_um": port["y_um"] + origin["y"],
                "pad_y0_um": port["y_um"] + origin["y"] - half,
                "pad_y1_um": port["y_um"] + origin["y"] + half,
                "block_top_um": box["y1"],
                "power": net in power_nets,
                "drop_x_um": None,
                "lane": None,
            }
            if end["power"]:
                # The riser leaves the block upwards: nothing may be stacked
                # over this x.
                for other in placed:
                    ob = other["bbox_um"]
                    if other["id"] != block_id and ob["y0"] >= box["y1"] - 1e-9 and ob["x0"] - BANK_DROP_CLEARANCE_UM <= end["x_um"] <= ob["x1"] + BANK_DROP_CLEARANCE_UM:
                        raise GenError(
                            f"{block_id}.{port_name} ({net}) must rise to its rail but "
                            f"{other['id']} is stacked above it"
                        )
                chain_ends_plan.append(end)
                continue
            side = "left" if end["x_um"] - box["x0"] < box["x1"] - end["x_um"] else "right"
            # A folded block's B end is on its top row, directly over the
            # bottom row's end pad at the same x, so it can never drop
            # straight; a bottom-row end is blocked by any block below it.
            blocked = device["segments"] > 1 and terminal == "B"
            for other in placed:
                ob = other["bbox_um"]
                if ob["y1"] <= end["pad_y0_um"] + 1e-9 and ob["x0"] - BANK_DROP_CLEARANCE_UM <= end["x_um"] <= ob["x1"] + BANK_DROP_CLEARANCE_UM:
                    blocked = True
            end["lane"] = side if blocked else None
            end["drop_x_um"] = end["x_um"]
            chain_ends_plan.append(end)

    # Lane x per side: a lane's drop runs from its chain end down to the
    # channel, so it crosses every jog below it on the same side unless it
    # sits outside them -- higher rows take the outer lanes.
    lanes: dict[str, list[dict[str, Any]]] = {"left": [], "right": []}
    for side in ("left", "right"):
        needs = sorted(
            (e for e in chain_ends_plan if e["lane"] == side),
            key=lambda e: (e["y_um"], e["x_um"]),
        )
        for index, end in enumerate(needs):
            offset = BANK_LANE_INSET_UM + index * BANK_LANE_PITCH_UM
            end["drop_x_um"] = (left_edge - offset) if side == "left" else (right_edge + offset)
            lanes[side].append({"x_um": end["drop_x_um"], "y_top_um": end["y_um"], "net": end["net"]})
    for end in chain_ends_plan:
        side = end["lane"]
        if side is None:
            continue
        # A jog leaves the pad horizontally at the pad's own y; a lane drop
        # from a row above must pass outside it.
        for other in chain_ends_plan:
            if other is end or other["lane"] != side:
                continue
            if other["y_um"] > end["y_um"] and not (
                (side == "left" and other["drop_x_um"] < end["drop_x_um"] - 1e-9)
                or (side == "right" and other["drop_x_um"] > end["drop_x_um"] + 1e-9)
            ):
                raise GenError(
                    f"lane drop of {other['block']}.{other['port']} crosses the jog of "
                    f"{end['block']}.{end['port']}"
                )

    lane_xs = [lane["x_um"] for lanes_ in lanes.values() for lane in lanes_]
    extent = {
        "x0": min([left_edge] + lane_xs) - 0.5,
        "x1": max([right_edge] + lane_xs) + 0.5,
        "y0": y0,
        "y1": max(entry["bbox_um"]["y1"] for entry in placed),
    }
    return {
        "blocks": blocks,
        "order": [entry["id"] for entry in placed],
        "orientations": {entry["id"]: entry["orientation"] for entry in placed},
        "origins_um": {entry["id"]: dict(entry["origin"]) for entry in placed},
        "placed_bboxes_um": {entry["id"]: dict(entry["bbox_um"]) for entry in placed},
        "chain_ends": chain_ends_plan,
        "joints": joints,
        "lanes": lanes,
        "extent_um": extent,
        "block_gap_um": BANK_BLOCK_GAP_UM,
    }


def plan_strip_resistor(
    device: dict[str, Any],
    report: dict[str, Any],
    power_nets: dict[str, Any],
    rail_top_um: float,
    core_width_um: float,
    gap_um: float,
    edge_um: float,
) -> dict[str, Any]:
    """One straight resistor laid across the core width above the rails.

    Its load-current end faces the pass device's rail band (mirrored when
    that end is ``A``), the other end sits at the core's left edge where
    its drop to the channel crosses nothing on met1. Returns the same
    block/chain-end shape as :func:`plan_resistor_bank`.
    """
    if device["length_um"] + 1.5 > core_width_um:
        raise GenError(
            f"{device['name']}: a straight body of {device['length_um']} um does not "
            f"fit the {core_width_um:.2f} um core width"
        )
    a_power = device["nets"]["A"] in power_nets
    b_power = device["nets"]["B"] in power_nets
    if a_power == b_power:
        raise GenError(
            f"{device['name']}: a strip resistor needs exactly one load-current "
            "end to face the rail band"
        )
    orientation = "mirror_x" if a_power else "none"
    oriented = oriented_report(report, orientation)
    bbox = oriented["bbox_um"]
    y0 = rail_top_um + gap_um
    # Anchored at the core's left edge: the non-power end drops down the
    # core's left side, and the power end lands wherever its body reaches
    # (the router descends onto whichever rail segment sits under it).
    origin = {"x": edge_um - bbox["x0"], "y": y0 - bbox["y0"]}
    box = {
        "x0": bbox["x0"] + origin["x"],
        "y0": bbox["y0"] + origin["y"],
        "x1": bbox["x1"] + origin["x"],
        "y1": bbox["y1"] + origin["y"],
    }
    by_name = {p["name"]: p for p in oriented["ports"]}
    ends = []
    for port_name, terminal in (("R0_A", "A"), ("R0_B", "B")):
        port = by_name[port_name]
        net = device["nets"][terminal]
        half = float(port.get("width_um") or 0.0) / 2.0
        ends.append(
            {
                "block": device["id"],
                "port": port_name,
                "terminal": terminal,
                "net": net,
                "x_um": port["x_um"] + origin["x"],
                "y_um": port["y_um"] + origin["y"],
                "pad_y0_um": port["y_um"] + origin["y"] - half,
                "pad_y1_um": port["y_um"] + origin["y"] + half,
                "block_top_um": box["y1"],
                "power": net in power_nets,
                "drop_x_um": port["x_um"] + origin["x"],
                "lane": None,
                "met1_drop": not (net in power_nets),
            }
        )
    return {
        "block": device["id"],
        "orientation": orientation,
        "origin": origin,
        "bbox_um": box,
        "chain_ends": ends,
    }

"""MiM-capacitor overlay for the compact LDO core (issue #461).

Planning is standard library only (``klayout.db`` is touched only through
the canvas ``_ldo_router.py`` hands :func:`draw_capacitors`), so
``layout/tests/`` can exercise the planner under the repo's plain
``python3``.

The schematic's four capacitors are drawn as parallel arrays of *stacked*
sky130 MiM units over the core -- the structure ``layout/cap-rail-demo/``
(issue #254) proved DRC/LVS clean and sized inside the ratified area row --
using the sizing and plate-assignment arithmetic of ``_cap_rail_plan.py``
unchanged. What this module adds is the integration the demonstrator
deliberately left out: where each block goes over the *routed* core, and
how every plate reaches a real conductor of its net, so the extracted
netlist carries the schematic's own topology rather than a label standing
in for a connection.

Metal assignment (``layout/cap-rail-demo/README.md``)
-----------------------------------------------------
met3 is the MiM outer plate everywhere except the pass-device rail column,
where the VIN rail's upper level and its risers keep it (a MiM keep-out,
``met3_rail_zone``). met4 is the inner plate, met5 the outer top plate.
Every plate connection is a via stack down to a rail tail or a met2 column
into the channel landing on a met1 trunk; nothing here uses met3 outside
a plate or a plate tap.

What is not claimed
-------------------
Coupling between the plates and the routing under them, the antenna
behaviour of the large plates, and any electrical effect of the overlay are
not measured here -- the layout record's DRC and the LVS record's compare
are the claims, and the electrical requalification is separate work.
"""

from __future__ import annotations

from typing import Any

import _cap_rail_plan as plan_mod

#: sky130 GDS layers the overlay draws (purpose 0 / 44 / 5 datatypes).
LAYERS: dict[str, tuple[int, int]] = {
    "met1": (68, 20),
    "met2": (69, 20),
    "via1": (68, 44),
    "via2": (69, 44),
    "met3": (70, 20),
    "via3": (70, 44),
    "met4": (71, 20),
    "via4": (71, 44),
    "met5": (72, 20),
    "capm": (89, 44),
    "capm2": (97, 44),
}

VIA1 = 0.15
VIA2 = 0.20
VIA3 = 0.20
VIA4 = 0.80
VIA3_PITCH = 2.0
VIA4_PITCH = 3.0
VIA3_INSET = 0.5  # >= capm.4's 0.14
VIA4_INSET = 0.6  # >= cap2m.4's 0.2

#: Keep-out margin around the met3 rail column (capm.11 0.5, capm.2b_a 1.2).
ZONE_KEEPOUT_UM = 2.0
#: Gap between capacitor blocks.
BLOCK_GAP_UM = 3.0
#: Gap from the core edge / from the bank top.
EDGE_UM = 1.0

#: Width of the met2 landing pad under a via2 into a plate, and of the
#: met2 columns that carry a plate connection down to the channel. The pad
#: encloses via2 (0.20) by 0.20 on every side (>= the 0.085 um two-adjacent-
#: edge rule); the column encloses via1 (0.15) by 0.075 at its sides, so
#: its end is extended ADJ_ENCLOSURE past the via.
PAD_UM = 0.60
COLUMN_W_UM = 0.30
ADJ_ENCLOSURE_UM = 0.085

#: Clearance every overlay met2 shape keeps from met2 / via1 the core
#: already draws (deck met2 spacing 0.14 plus a margin).
MET2_CLEAR_UM = 0.2

#: Block plan: array shape (every unit inside the PDK's 2..30 um range),
#: which net takes the outer plates, which edge carries the inner-plate
#: tap, and where along the block's height the tap sits. The placement rules
#: in :func:`place_blocks` put C_COMP over the MOS domain, C_SS over the
#: resistor bank and the two VIN-referenced 1 pF blocks above it straddling
#: the VIN sense tail their outer plates drop onto.
CAP_PLAN: dict[str, dict[str, Any]] = {
    # The strap sits over the resistor bank; the inner tap is at the block's
    # bottom-right corner, so its column only crosses the channel.
    "C_COMP": {"rows": 5, "cols": 9, "outer": "VOUT", "tap_side": "right", "tap_frac": 0.01},
    "C_SS": {"rows": 2, "cols": 2, "outer": "0", "tap_side": "right", "tap_frac": 0.5},
    # Tap below the VIN sense tail the block straddles, so the inner column
    # never crosses the tail's met2.
    "C_CL": {"rows": 1, "cols": 1, "outer": "VIN", "tap_side": "right", "tap_frac": 0.1},
    "C_TS": {"rows": 1, "cols": 1, "outer": "VIN", "tap_side": "right", "tap_frac": 0.1},
}

#: Blocks in the column left of C_COMP, bottom block first.
SMALL_BLOCKS = ("C_SS", "C_CL", "C_TS")


class GenError(RuntimeError):
    pass


def snap(value_um: float) -> float:
    return plan_mod.snap(value_um)


def deck_constants(deck_name: str) -> dict[str, Any]:
    """The two sky130 MiM classes and their shared area/perimeter law."""
    from klayout_tools.decks import get_extraction_deck

    deck = get_extraction_deck(deck_name)
    caps = {c.name: c for c in deck.capacitors}
    m3 = caps["sky130_fd_pr__model__cap_mim"]
    m4 = caps["sky130_fd_pr__model__cap_mim_m4"]
    if (m3.area_cap_f_um2, m3.perim_cap_f_um) != (m4.area_cap_f_um2, m4.perim_cap_f_um):
        raise GenError(
            "the two sky130 MiM classes no longer share one area/perimeter law; "
            "size_capacitor's equal split would be wrong"
        )
    return {
        "mim_classes": [m3.name, m4.name],
        "area_f_um2": m3.area_cap_f_um2,
        "perim_f_um": m3.perim_cap_f_um,
    }


def block_extent_um(rows: int, cols: int, side_um: float, tap_side: str) -> dict[str, float]:
    """:func:`_cap_rail_plan.block_extent_um` with the strap/tap edges
    swapped for a block whose inner tap is on the left."""
    ext = plan_mod.block_extent_um(rows, cols, side_um)
    if tap_side == "left":
        ext["left_um"], ext["right_um"] = ext["right_um"], ext["left_um"]
    return ext


# --------------------------------------------------------------------------
# Placement
# --------------------------------------------------------------------------


def overlaps(a: dict[str, Any], b: dict[str, Any], gap: float = 0.0) -> bool:
    """Do two rectangles (``x0``/``x1`` or ``x0_um``/``x1_um`` keys) come
    closer than ``gap`` on both axes?"""
    ax0, ay0, ax1, ay1 = _edges(a)
    bx0, by0, bx1, by1 = _edges(b)
    return not (
        ax1 + gap <= bx0 + 1e-9
        or bx1 + gap <= ax0 + 1e-9
        or ay1 + gap <= by0 + 1e-9
        or by1 + gap <= ay0 + 1e-9
    )


def _edges(r: dict[str, Any]) -> tuple[float, float, float, float]:
    if "x0_um" in r:
        return r["x0_um"], r["y0_um"], r["x1_um"], r["y1_um"]
    return r["x0"], r["y0"], r["x1"], r["y1"]


def _inside(inner: dict[str, Any], outer: dict[str, float], margin: float) -> bool:
    return (
        inner["x0_um"] >= outer["x0_um"] + margin - 1e-9
        and inner["y0_um"] >= outer["y0_um"] + margin - 1e-9
        and inner["x1_um"] <= outer["x1_um"] - margin + 1e-9
        and inner["y1_um"] <= outer["y1_um"] - margin + 1e-9
    )


def size_blocks(caps: list[dict[str, Any]], deck: dict[str, Any]) -> list[dict[str, Any]]:
    """Size every schematic capacitor as its planned stacked-MiM array.

    The schematic's capacitor set is read, never assumed: a capacitor
    without a plan entry, or a plan entry without a capacitor, is an error.
    """
    by_name = {c["name"]: c for c in caps}
    if set(by_name) != set(CAP_PLAN):
        raise GenError(
            f"schematic capacitors {sorted(by_name)} differ from the planned set "
            f"{sorted(CAP_PLAN)} -- CAP_PLAN must be re-derived, not patched"
        )
    blocks = []
    for name, cp in CAP_PLAN.items():
        cap = by_name[name]
        sz = plan_mod.size_capacitor(
            name, cap["value_f"], cp["rows"], cp["cols"], 2, deck["area_f_um2"], deck["perim_f_um"]
        )
        ext = block_extent_um(cp["rows"], cp["cols"], sz["unit_side_um"], cp["tap_side"])
        blocks.append(
            {
                **sz,
                "nets": cap["nets"],
                "plates": plan_mod.assign_plates(cap["nets"], cp["outer"]),
                "extent": ext,
                "tap_side": cp["tap_side"],
                "tap_frac": cp["tap_frac"],
                "block_area_um2": ext["w_um"] * ext["h_um"],
                "mim_footprint_um2": sz["units"] * sz["unit_side_um"] ** 2,
            }
        )
    return blocks


def place_blocks(
    blocks: list[dict[str, Any]],
    outline: dict[str, float],
    zone: dict[str, float],
    bank_top_um: float,
    vin_tail_y0_um: float,
    vin_tail_w_um: float,
    big_shift_um: float = 0.0,
) -> None:
    """Anchor every block (sets ``x0_um/y0_um/x1_um/y1_um`` in place).

    The column left of C_COMP holds the three small blocks: C_SS over the
    resistor bank, C_CL and C_TS above it, left to right, straddling the
    VIN sense tail their outer plates drop onto. C_COMP fills the overlay
    from the bottom of the channel up to below the VIN tail, its right edge
    kept clear of the met3 rail column. Every block is checked against the
    core outline, the keep-out and each other; a block that does not fit is
    an error, not a squeeze.
    """
    by_name = {b["name"]: b for b in blocks}
    strip_x0 = snap(outline["x0_um"] + EDGE_UM)
    strip_w = max(by_name[n]["extent"]["w_um"] for n in SMALL_BLOCKS)
    strip_right = snap(strip_x0 + strip_w)
    tail_mid = vin_tail_y0_um + vin_tail_w_um / 2.0
    x_cursor = strip_x0
    for name in SMALL_BLOCKS:
        b = by_name[name]
        ext = b["extent"]
        # C_SS over the bank at the strip's left edge; C_CL and C_TS above
        # it, left to right from the same edge.
        bx = strip_x0 if name == "C_SS" else x_cursor
        if name == "C_CL":
            x_cursor = strip_x0
            bx = strip_x0
        by = bank_top_um + EDGE_UM if name == "C_SS" else tail_mid - ext["bottom_um"] - 0.25 * ext["array_h_um"]
        b["x0_um"], b["y0_um"] = snap(bx), snap(by)
        b["x1_um"], b["y1_um"] = snap(bx + ext["w_um"]), snap(by + ext["h_um"])
        x_cursor = b["x1_um"] + BLOCK_GAP_UM

    big = by_name["C_COMP"]
    bx = strip_right + BLOCK_GAP_UM + big_shift_um
    by = outline["y0_um"] + EDGE_UM
    big["x0_um"], big["y0_um"] = snap(bx), snap(by)
    big["x1_um"], big["y1_um"] = snap(bx + big["extent"]["w_um"]), snap(by + big["extent"]["h_um"])

    for b in blocks:
        if not _inside(b, outline, EDGE_UM):
            raise GenError(
                f"{b['name']} leaves the core outline {outline}: "
                f"({b['x0_um']:.2f}, {b['y0_um']:.2f})-({b['x1_um']:.2f}, {b['y1_um']:.2f})"
            )
        if overlaps({k: b[k] for k in ("x0_um", "y0_um", "x1_um", "y1_um")}, zone, ZONE_KEEPOUT_UM):
            raise GenError(f"{b['name']} intrudes on the met3 rail column {zone}")
    for i, b in enumerate(blocks):
        for other in blocks[i + 1 :]:
            if overlaps(
                {k: b[k] for k in ("x0_um", "y0_um", "x1_um", "y1_um")},
                {k: other[k] for k in ("x0_um", "y0_um", "x1_um", "y1_um")},
                BLOCK_GAP_UM,
            ):
                raise GenError(f"{b['name']} and {other['name']} are closer than {BLOCK_GAP_UM} um")


def met3_rail_zone(rail: dict[str, Any], transition_y_um: float, core_x1_um: float) -> dict[str, float]:
    """Keep-out around the pass-device met3 rail column: every pass-device
    met3 riser, the rail band above it, and ``ZONE_KEEPOUT_UM`` around."""
    first_riser_x = rail["hot_x0_um"] + 0.4  # hot_x0 is the first carrying terminal minus RAIL_END_MARGIN
    return {
        "x0_um": snap(first_riser_x - 0.2 - ZONE_KEEPOUT_UM),
        "y0_um": snap(transition_y_um - 0.2 - ZONE_KEEPOUT_UM),
        "x1_um": snap(core_x1_um),
        "y1_um": snap(rail["y1_um"] + ZONE_KEEPOUT_UM),
    }


# --------------------------------------------------------------------------
# Connections
# --------------------------------------------------------------------------


class _Met2Claim:
    """Rectangle bookkeeping for every met2 / via1 shape over the row.

    The core's own shapes are seeded in; every overlay shape must clear
    every earlier one, so two nets can never share drawn metal by
    construction rather than by inspection.
    """

    def __init__(self, obstacles: list[dict[str, float]]) -> None:
        self.rects: list[dict[str, Any]] = [dict(o) for o in obstacles]

    @staticmethod
    def rect(x0: float, y0: float, x1: float, y1: float) -> dict[str, float]:
        return {
            "x0": snap(min(x0, x1)),
            "y0": snap(min(y0, y1)),
            "x1": snap(max(x0, x1)),
            "y1": snap(max(y0, y1)),
        }

    def claim(self, r: dict[str, float], what: str, owner: str | None = None) -> dict[str, float]:
        """Reserve ``r``; shapes of the same ``owner`` block may overlap."""
        for other in self.rects:
            if owner is not None and other.get("owner") == owner:
                continue
            if overlaps(r, other, MET2_CLEAR_UM):
                raise GenError(f"{what} would touch drawn met2/via1 {other}: {r}")
        self.rects.append({**r, "owner": owner})
        return r


def plan_capacitors(
    caps: list[dict[str, Any]],
    deck: dict[str, Any],
    outline: dict[str, float],
    rails: dict[str, dict[str, Any]],
    tracks: dict[str, float],
    bank_top_um: float,
    transition_y_um: float,
    met2_obstacles: list[dict[str, float]],
) -> dict[str, Any]:
    """Size, place and connect every capacitor; returns the overlay plan.

    ``met2_obstacles`` are met2 / via1 rectangles the core already draws
    above the device row (gate risers, rail risers, transition pads) with
    ``{"x0","y0","x1","y1"`` keys. ``tracks`` names the met1 trunk y of
    every signal net. ``landings`` maps each net the overlay lands on to the
    x positions its trunk (or, for VIN, its sense tail) must reach.
    """
    if set(rails) != {"VIN", "VOUT"}:
        raise GenError(f"the overlay needs the VIN and VOUT rails, got {sorted(rails)}")
    vin = rails["VIN"]
    zone = met3_rail_zone(vin, transition_y_um, outline["x1_um"])
    blocks = size_blocks(caps, deck)

    # C_COMP's strap may land on a met2 sense riser under the plate; nudge
    # the block right in grid steps until every overlay shape clears.
    last_error: GenError | None = None
    for shift_um in (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0):
        try:
            return _plan_connections(
                blocks, outline, zone, rails, tracks, bank_top_um, vin, met2_obstacles, shift_um
            )
        except GenError as exc:
            last_error = exc
    raise GenError(f"no clear C_COMP position: {last_error}")


def _plan_connections(
    blocks: list[dict[str, Any]],
    outline: dict[str, float],
    zone: dict[str, float],
    rails: dict[str, dict[str, Any]],
    tracks: dict[str, float],
    bank_top_um: float,
    vin: dict[str, Any],
    met2_obstacles: list[dict[str, float]],
    shift_um: float,
) -> dict[str, Any]:
    place_blocks(blocks, outline, zone, bank_top_um, vin["y0_um"], vin["tail_width_um"], shift_um)
    claim = _Met2Claim(met2_obstacles)
    e = plan_mod.PLATE_ENCLOSURE_UM
    connections: list[dict[str, Any]] = []
    landings: dict[str, list[float]] = {}

    def pad(x: float, y: float, what: str, owner: str) -> dict[str, float]:
        return claim.claim(_Met2Claim.rect(x - PAD_UM / 2, y - PAD_UM / 2, x + PAD_UM / 2, y + PAD_UM / 2), what, owner)

    def column(x: float, y_from: float, y_to: float, what: str, owner: str) -> dict[str, float]:
        """met2 column from ``y_from`` to a via1 on a trunk at ``y_to``; the
        end is extended ADJ_ENCLOSURE past the via on the side away from
        ``y_from`` (the two-adjacent-edge enclosure rule)."""
        end = y_to - (ADJ_ENCLOSURE_UM + VIA1 / 2) if y_from > y_to else y_to + (ADJ_ENCLOSURE_UM + VIA1 / 2)
        r = claim.claim(
            _Met2Claim.rect(x - COLUMN_W_UM / 2, end, x + COLUMN_W_UM / 2, y_from),
            what,
            owner,
        )
        return {**r, "via1_x_um": x, "via1_y_um": y_to}

    for b in blocks:
        # The strap's met2 bridges are a fixed part of a block: claim them
        # before any column is placed.
        strap_w = b["extent"]["left_um"] - 0.1
        sx0 = b["x0_um"] if b["tap_side"] == "right" else b["x1_um"] - strap_w
        claim.claim(
            _Met2Claim.rect(sx0, b["y0_um"] + 1.0, sx0 + strap_w, b["y1_um"] - 1.0),
            f"{b['name']} strap bridges",
            b["name"],
        )

    for b in blocks:
        outer, inner = b["plates"]["outer"], b["plates"]["inner"]
        ax = b["x0_um"] + b["extent"]["left_um"]
        ay = b["y0_um"] + b["extent"]["bottom_um"]
        ly = b["extent"]["array_h_um"]
        tap_x = b["x0_um"] + 0.35 if b["tap_side"] == "left" else b["x1_um"] - 0.35
        tap_y = snap(ay + b["tap_frac"] * ly)
        b["array_x0_um"], b["array_y0_um"] = snap(ax), snap(ay)
        b["inner_tap"] = {"x_um": snap(tap_x), "y_um": tap_y}
        claim.claim(
            _Met2Claim.rect(tap_x - 0.35, tap_y - 0.35, tap_x + 0.35, tap_y + 0.35),
            f"{b['name']} inner tap pad",
            b["name"],
        )

        # Inner plate: the tap's met2 pad, a column down, a via1 on the trunk.
        if inner not in tracks:
            raise GenError(f"{b['name']}: inner net {inner} has no met1 trunk to land on")
        col = column(tap_x, tap_y, tracks[inner], f"{b['name']} inner-plate column", b["name"])
        connections.append(
            {"block": b["name"], "net": inner, "kind": "column_to_trunk", "trunk_y_um": tracks[inner], **col}
        )
        landings.setdefault(inner, []).append(tap_x)

        taps: list[dict[str, Any]] = []
        if outer in rails:
            rail = rails[outer]
            ty = snap(rail["y0_um"] + rail["tail_width_um"] / 2.0)
            if not (b["y0_um"] <= ty <= b["y1_um"]):
                raise GenError(f"{b['name']}: the {outer} tail (y={ty:.3f}) does not run under the block")
            if outer == "VOUT":
                # Via stacks in the vertical gaps between unit columns, down
                # through a met2 pad onto the met1-only tail. A gap whose pad
                # would touch a met2 sense riser under the plate is skipped
                # (the tail is contacted many times; one fewer tap changes
                # no verdict), and at least one must land.
                pitch = b["unit_side_um"] + plan_mod.UNIT_GAP_UM
                for j in range(1, b["cols"]):
                    gx = snap(ax + j * pitch - plan_mod.UNIT_GAP_UM / 2)
                    try:
                        pad_r = pad(gx, ty, f"{b['name']} VOUT tap pad", b["name"])
                    except GenError:
                        continue
                    taps.append({"x_um": gx, "y_um": ty, "via1": True, "pad": pad_r})
                if not taps:
                    raise GenError(f"{b['name']}: no VOUT tail via stack could be placed")
            else:
                # The met2-only VIN tail runs under the plate margin: one via2.
                gx = snap(ax - e + 0.3)
                taps.append({"x_um": gx, "y_um": ty, "via1": False, "pad": None})
            landings.setdefault(outer, []).extend(t["x_um"] for t in taps)
        else:
            # No drawn conductor of this net under the block: a met3 tab off
            # the strap island, a met2 pad under it, a column to the trunk.
            if outer not in tracks:
                raise GenError(f"{b['name']}: outer net {outer} has no met1 trunk to land on")
            # The tab hangs off the strap island, below the plate, clear of
            # the island's own via grids; the first x whose pad and column
            # are clear wins.
            col = None
            for tab_dx in (1.6, 1.2, 0.4, 2.2):
                tab_x = snap(b["x0_um"] + tab_dx if b["tap_side"] == "right" else b["x1_um"] - tab_dx)
                tab_y = snap(b["y0_um"] - 0.5)
                try:
                    pad_r = pad(tab_x, tab_y, f"{b['name']} {outer} tab pad", b["name"])
                    col = column(tab_x, tab_y, tracks[outer], f"{b['name']} outer-plate column", b["name"])
                    break
                except GenError:
                    col = None
            if col is None:
                raise GenError(f"{b['name']}: no clear {outer} tab position under the strap island")
            taps.append({"x_um": tab_x, "y_um": tab_y, "via1": False, "pad": pad_r, "tab": True, "column": col})
            landings.setdefault(outer, []).append(tab_x)
        b["outer_taps"] = taps

    flat_landings = {net: sorted(set(xs)) for net, xs in landings.items()}
    return {
        "blocks": blocks,
        "connections": connections,
        "met3_rail_zone": zone,
        "landings": flat_landings,
        "total_block_um2": sum(b["block_area_um2"] for b in blocks),
        "total_mim_footprint_um2": sum(b["mim_footprint_um2"] for b in blocks),
        "planned_total_f": sum(b["planned_total_f"] for b in blocks),
        "max_abs_rel_error": max(abs(b["planned_rel_error"]) for b in blocks),
    }


# --------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------


def draw_capacitors(canvas: Any, cap_plan: dict[str, Any]) -> dict[str, int]:
    """Draw every block and its connections into the composed cell.

    ``canvas`` is ``_ldo_router._Canvas``: ``box``/``square`` take a layer
    index, and ``canvas.cap_layers`` maps :data:`LAYERS` names to one. Each
    block is drawn in the demonstrator's canonical frame -- strap on the
    left edge, inner tap on the right -- and mirrored about its own centre
    when its tap is on the left, so there is exactly one geometry.
    """
    layers = canvas.cap_layers
    counts: dict[str, int] = {name: 0 for name in LAYERS}
    e = plan_mod.PLATE_ENCLOSURE_UM

    def via_grid(bx, layer: str, size: float, pitch: float, x0: float, y0: float, x1: float, y1: float) -> int:  # noqa: ANN001
        nx = int((x1 - x0 - size) // pitch) + 1
        ny = int((y1 - y0 - size) // pitch) + 1
        if nx < 1 or ny < 1:
            return 0
        # Snap the origin once and step by an on-grid pitch, so every via is
        # exactly `size` wide (snapping both edges independently can widen a
        # via by one grid step -- a via3.1_b / via4.1_a violation).
        sx = snap(x0 + ((x1 - x0) - ((nx - 1) * pitch + size)) / 2.0)
        sy = snap(y0 + ((y1 - y0) - ((ny - 1) * pitch + size)) / 2.0)
        for i in range(nx):
            for j in range(ny):
                x, y = snap(sx + i * pitch), snap(sy + j * pitch)
                bx(layer, x, y, x + size, y + size)
        return nx * ny

    def square(layer: str, cx: float, cy: float, side: float) -> None:
        box(layer, cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)

    def box(layer: str, x0: float, y0: float, x1: float, y1: float) -> None:
        # Every vertex snapped once, on the 0.005 um grid (ongrid rules).
        x0, y0, x1, y1 = snap(x0), snap(y0), snap(x1), snap(y1)
        canvas.box(layers[layer], x0, y0, x1, y1)
        counts[layer] += 1

    for b in cap_plan["blocks"]:
        s = b["unit_side_um"]
        ext = b["extent"]
        w = ext["w_um"]
        mirrored = b["tap_side"] == "left"
        ax0, ay0 = ext["left_um"], ext["bottom_um"]
        lx, ly = ext["array_w_um"], ext["array_h_um"]

        def bx(layer: str, x0: float, y0: float, x1: float, y1: float) -> None:
            # Local -> global: translate to the block's corner, mirroring
            # about its centre when the tap is on the left.
            gx0, gx1 = b["x0_um"] + (w - x0 if mirrored else x0), b["x0_um"] + (w - x1 if mirrored else x1)
            box(layer, min(gx0, gx1), b["y0_um"] + y0, max(gx0, gx1), b["y0_um"] + y1)

        pitch = s + plan_mod.UNIT_GAP_UM
        n_via3 = n_via4 = 0
        for i in range(b["rows"]):
            for j in range(b["cols"]):
                ux, uy = ax0 + j * pitch, ay0 + i * pitch
                bx("capm", ux, uy, ux + s, uy + s)
                bx("capm2", ux, uy, ux + s, uy + s)
                n_via3 += via_grid(bx, "via3", VIA3, VIA3_PITCH, ux + VIA3_INSET, uy + VIA3_INSET, ux + s - VIA3_INSET, uy + s - VIA3_INSET)
                n_via4 += via_grid(bx, "via4", VIA4, VIA4_PITCH, ux + VIA4_INSET, uy + VIA4_INSET, ux + s - VIA4_INSET, uy + s - VIA4_INSET)
        # Outer plates: met3 (bottom of the m3 MiM), met5 (top of the m4 MiM).
        bx("met3", ax0 - e, ay0 - e, ax0 + lx + e, ay0 + ly + e)
        isl_x1 = ax0 - plan_mod.STRAP_ISLAND_INNER_UM
        isl_x0 = isl_x1 - plan_mod.STRAP_ISLAND_W_UM
        bx("met5", isl_x0, ay0 - e, ax0 + lx + e, ay0 + ly + e)
        # Inner plate: met4 (top-plate landing of the m3 MiM, bottom of the m4 MiM).
        bx("met4", ax0 - e, ay0 - e, ax0 + lx + e, ay0 + ly + e)
        # Outer-plate strap on the left edge (see _cap_rail_plan's note): the
        # met3 island is a separate polygon on purpose.
        bx("met3", isl_x0, ay0 - e, isl_x1, ay0 + ly + e)
        m4_x1 = ax0 - e - plan_mod.STRAP_M4_GAP_UM
        bx("met4", isl_x0, ay0 - e, m4_x1, ay0 + ly + e)
        n_strap3 = via_grid(bx, "via3", VIA3, 1.0, isl_x0 + 0.1, ay0 - e + 0.2, isl_x0 + 0.5, ay0 + ly + e - 0.2)
        n_strap4 = via_grid(bx, "via4", VIA4, 1.6, m4_x1 - 0.2 - VIA4 - 0.3, ay0 - e + 0.4, m4_x1 - 0.3, ay0 + ly + e - 0.4)
        posts = []
        y = ay0 + 1.0
        while y <= ay0 + ly - 1.0 + 1e-9:
            posts.append(y)
            y += plan_mod.STRAP_POST_PITCH_UM
        if not posts:
            posts = [ay0 + ly / 2]
        for py in posts:
            bx("met2", isl_x1 - 0.6, py - 0.3, ax0 - 0.1, py + 0.3)
            square("via2", b["x0_um"] + (w - (isl_x1 - 0.3) if mirrored else isl_x1 - 0.3), b["y0_um"] + py, VIA2)
            square("via2", b["x0_um"] + (w - (ax0 - 0.3) if mirrored else ax0 - 0.3), b["y0_um"] + py, VIA2)
        # Inner-plate tap on the right edge.
        ty = ay0 + b["tap_frac"] * ly
        tx0 = ax0 + lx + plan_mod.TAP_ISLAND_INNER_UM
        th = plan_mod.TAP_ISLAND_H_UM / 2
        bx("met3", tx0, ty - th, tx0 + plan_mod.TAP_ISLAND_W_UM, ty + th)
        bx("met4", ax0 + lx + e, ty - th, tx0 + 0.6, ty + th)
        square("via3", b["x0_um"] + (w - (tx0 + 0.3) if mirrored else tx0 + 0.3), b["y0_um"] + ty, VIA3)
        bx("met2", tx0 + plan_mod.TAP_ISLAND_W_UM - 0.7, ty - 0.35, tx0 + plan_mod.TAP_ISLAND_W_UM, ty + 0.35)
        square("via2", b["x0_um"] + (w - (tx0 + plan_mod.TAP_ISLAND_W_UM - 0.3) if mirrored else tx0 + plan_mod.TAP_ISLAND_W_UM - 0.3), b["y0_um"] + ty, VIA2)
        b.update(
            {
                "via3_top_plate": n_via3,
                "via4_top_plate": n_via4,
                "strap_via3": n_strap3,
                "strap_via4": n_strap4,
                "strap_posts": len(posts),
            }
        )

        # Outer-plate connections.
        for tap in b["outer_taps"]:
            gx, gy = tap["x_um"], tap["y_um"]
            if tap.get("tab"):
                # met3 tab hanging off the strap island, below the plate.
                box("met3", gx - 0.3, b["y0_um"] - 0.9, gx + 0.3, b["y0_um"])
            if tap.get("pad") is not None:
                square("met2", gx, gy, PAD_UM)
            if tap.get("via1"):
                square("via1", gx, gy, VIA1)
            square("via2", gx, gy, VIA2)
            col = tap.get("column")
            if col:
                box("met2", col["x0"], col["y0"], col["x1"], col["y1"])
                landing(box, col)
                square("via1", col["via1_x_um"], col["via1_y_um"], VIA1)
        # Inner-plate column.
        for conn in (c for c in cap_plan["connections"] if c["block"] == b["name"]):
            box("met2", conn["x0"], conn["y0"], conn["x1"], conn["y1"])
            landing(box, conn)
            square("via1", conn["via1_x_um"], conn["via1_y_um"], VIA1)
    return counts


def landing(box: Any, conn: dict[str, float]) -> None:
    """met1 landing pad under a column's via1 on a trunk: extended past the
    via by ADJ_ENCLOSURE_UM on both axes, so the two-adjacent-edge enclosure
    rule is met where the 0.30 um trunk's own sides enclose it by 0.075."""
    x, y = conn["via1_x_um"], conn["via1_y_um"]
    half = VIA1 / 2 + ADJ_ENCLOSURE_UM
    box("met1", x - half, y - half, x + half, y + half)

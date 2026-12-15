"""PDK-free unit tests for the MiM-capacitor overlay planner (`_ldo_caps.py`,
issue #461).

The planner sizes, places and connects the schematic's four capacitors over
the routed core; a planner regression (a block in the met3 rail keep-out, a
met2 column through another net's riser, a plate landing off its trunk) is
DRC/LVS-silent until a full `klt` run, so it is pinned here with plain
`python3`. The deck's MiM law is stated as the constants the pinned `klt`
deck transcribes from the PDK (2.00 fF/um^2 + 0.19 fF/um per level); reading
them back out of the deck itself is covered by a `klt`-gated test.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import _ldo_caps as caps  # noqa: E402

DECK = {
    "mim_classes": ["sky130_fd_pr__model__cap_mim", "sky130_fd_pr__model__cap_mim_m4"],
    "area_f_um2": 2.0e-15,
    "perim_f_um": 0.19e-15,
}

SCHEMATIC = [
    {"name": "C_COMP", "nets": ["VOUT", "EA_CZ"], "value_f": 150e-12},
    {"name": "C_SS", "nets": ["SS", "0"], "value_f": 10e-12},
    {"name": "C_CL", "nets": ["VIN", "CL_CMP"], "value_f": 1e-12},
    {"name": "C_TS", "nets": ["VIN", "TS_CMP"], "value_f": 1e-12},
]

RAILS = {
    "VOUT": {"net": "VOUT", "band": 0, "y0_um": 105.07, "y1_um": 140.59, "tail_width_um": 0.6,
             "hot_x0_um": 356.04, "hot_x1_um": 442.1, "x0_um": 93.4, "x1_um": 442.1},
    "VIN": {"net": "VIN", "band": 1, "y0_um": 141.59, "y1_um": 161.01, "tail_width_um": 1.175,
            "hot_x0_um": 355.12, "hot_x1_um": 441.18, "x0_um": 65.5, "x1_um": 441.18},
}
TRACKS = {"EA_CZ": -4.6, "0": -3.8, "SS": -15.8, "CL_CMP": -14.2, "TS_CMP": -21.4}
OUTLINE = {"x0_um": 0.0, "y0_um": -23.15, "x1_um": 442.1, "y1_um": 161.01}
TRANSITION_Y = 103.92
BANK_TOP = 21.2


def _plan(obstacles=None, rails=None, tracks=None):
    return caps.plan_capacitors(
        SCHEMATIC, DECK, OUTLINE, rails or RAILS, tracks or TRACKS, BANK_TOP, TRANSITION_Y,
        met2_obstacles=obstacles or [],
    )


def _by_name(plan):
    blocks = plan["blocks"] if isinstance(plan, dict) else plan
    return {b["name"]: b for b in blocks}


class SizingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.blocks = _by_name(caps.size_blocks(SCHEMATIC, DECK))

    def test_every_unit_is_a_size_the_pdk_offers(self) -> None:
        for b in self.blocks.values():
            self.assertGreaterEqual(b["unit_side_um"], caps.plan_mod.MIN_UNIT_SIDE_UM)
            self.assertLessEqual(b["unit_side_um"], caps.plan_mod.MAX_UNIT_SIDE_UM)

    def test_sizing_reproduces_the_schematic_value_within_the_lvs_tolerance(self) -> None:
        for b in self.blocks.values():
            self.assertLess(abs(b["planned_rel_error"]), 0.0004)
            self.assertAlmostEqual(b["planned_total_f"] / b["target_f"], 1.0, places=3)

    def test_plate_assignment_puts_the_low_impedance_net_outside(self) -> None:
        self.assertEqual(self.blocks["C_COMP"]["plates"], {"outer": "VOUT", "inner": "EA_CZ"})
        self.assertEqual(self.blocks["C_SS"]["plates"], {"outer": "0", "inner": "SS"})
        self.assertEqual(self.blocks["C_CL"]["plates"], {"outer": "VIN", "inner": "CL_CMP"})

    def test_negative_control_schematic_drift_is_refused(self) -> None:
        with self.assertRaisesRegex(caps.GenError, "differ from the planned set"):
            caps.size_blocks(SCHEMATIC[:3], DECK)

    def test_tap_side_swaps_the_strap_and_tap_edges(self) -> None:
        right = caps.block_extent_um(2, 2, 24.81, "right")
        left = caps.block_extent_um(2, 2, 24.81, "left")
        self.assertEqual(right["left_um"], left["right_um"])
        self.assertEqual(right["right_um"], left["left_um"])
        self.assertEqual(right["w_um"], left["w_um"])

    def test_geometry_helpers(self) -> None:
        a = {"x0": 0.0, "y0": 0.0, "x1": 1.0, "y1": 1.0}
        b = {"x0_um": 1.2, "y0_um": 0.0, "x1_um": 2.0, "y1_um": 1.0}
        self.assertFalse(caps.overlaps(a, b))
        self.assertTrue(caps.overlaps(a, b, gap=0.3))
        zone = caps.met3_rail_zone(RAILS["VIN"], TRANSITION_Y, OUTLINE["x1_um"])
        self.assertAlmostEqual(zone["x0_um"], RAILS["VIN"]["hot_x0_um"] + 0.4 - 0.2 - caps.ZONE_KEEPOUT_UM)
        self.assertAlmostEqual(zone["y0_um"], TRANSITION_Y - 0.2 - caps.ZONE_KEEPOUT_UM)


class PlacementTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = _plan()
        self.blocks = _by_name(self.plan)

    def test_every_block_is_inside_the_outline(self) -> None:
        for b in self.blocks.values():
            self.assertGreaterEqual(b["x0_um"], OUTLINE["x0_um"] + caps.EDGE_UM - 1e-9)
            self.assertGreaterEqual(b["y0_um"], OUTLINE["y0_um"] + caps.EDGE_UM - 1e-9)
            self.assertLessEqual(b["x1_um"], OUTLINE["x1_um"] - caps.EDGE_UM + 1e-9)
            self.assertLessEqual(b["y1_um"], OUTLINE["y1_um"] - caps.EDGE_UM + 1e-9)

    def test_no_block_touches_the_met3_rail_column(self) -> None:
        zone = self.plan["met3_rail_zone"]
        for b in self.blocks.values():
            r = {k: b[k] for k in ("x0_um", "y0_um", "x1_um", "y1_um")}
            self.assertFalse(caps.overlaps(r, zone, caps.ZONE_KEEPOUT_UM), b["name"])

    def test_blocks_keep_their_gap(self) -> None:
        names = list(self.blocks)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                ra = {k: self.blocks[a][k] for k in ("x0_um", "y0_um", "x1_um", "y1_um")}
                rb = {k: self.blocks[b][k] for k in ("x0_um", "y0_um", "x1_um", "y1_um")}
                self.assertFalse(caps.overlaps(ra, rb, caps.BLOCK_GAP_UM), (a, b))

    def test_the_vin_blocks_straddle_the_tail_with_their_tap_below_it(self) -> None:
        tail_y0, tail_y1 = RAILS["VIN"]["y0_um"], RAILS["VIN"]["y0_um"] + RAILS["VIN"]["tail_width_um"]
        for name in ("C_CL", "C_TS"):
            b = self.blocks[name]
            self.assertLess(b["y0_um"], tail_y0)
            self.assertGreater(b["y1_um"], tail_y1)
            self.assertLess(b["inner_tap"]["y_um"] + 0.35, tail_y0)

    def test_c_ss_sits_above_the_bank_and_c_comp_under_the_vin_tail(self) -> None:
        self.assertGreaterEqual(self.blocks["C_SS"]["y0_um"], BANK_TOP + caps.EDGE_UM - 1e-9)
        self.assertLess(self.blocks["C_COMP"]["y1_um"], RAILS["VIN"]["y0_um"])
        self.assertGreater(self.blocks["C_COMP"]["x0_um"], self.blocks["C_SS"]["x1_um"])

    def test_every_plate_reaches_a_trunk_or_a_rail(self) -> None:
        landings = self.plan["landings"]
        self.assertEqual(set(landings), {"VOUT", "VIN", "0", "SS", "CL_CMP", "TS_CMP", "EA_CZ"})
        for conn in self.plan["connections"]:
            self.assertAlmostEqual(conn["via1_y_um"], TRACKS[conn["net"]])
        for name in ("C_CL", "C_TS"):
            tap = self.blocks[name]["outer_taps"][0]
            self.assertAlmostEqual(tap["y_um"], RAILS["VIN"]["y0_um"] + RAILS["VIN"]["tail_width_um"] / 2, places=2)
        vout_taps = self.blocks["C_COMP"]["outer_taps"]
        self.assertGreaterEqual(len(vout_taps), 1)
        for tap in vout_taps:
            self.assertAlmostEqual(tap["y_um"], RAILS["VOUT"]["y0_um"] + RAILS["VOUT"]["tail_width_um"] / 2, places=2)

    def test_columns_do_not_overlap_each_other(self) -> None:
        cols = list(self.plan["connections"]) + [t["column"] for b in self.blocks.values() for t in b["outer_taps"] if t.get("column")]
        for i, a in enumerate(cols):
            for b in cols[i + 1:]:
                self.assertFalse(caps.overlaps(a, b, caps.MET2_CLEAR_UM))

    def test_plan_is_deterministic(self) -> None:
        self.assertEqual(_plan(), self.plan)

    def test_negative_control_a_riser_in_a_small_caps_column_is_refused(self) -> None:
        probe = _by_name(_plan())
        x = probe["C_CL"]["inner_tap"]["x_um"]
        obstacle = {"x0": x - 0.3, "y0": 0.0, "x1": x + 0.3, "y1": 20.0}
        with self.assertRaisesRegex(caps.GenError, "no clear C_COMP position"):
            _plan(obstacles=[obstacle])

    def test_negative_control_a_block_that_cannot_fit_is_refused(self) -> None:
        narrow = dict(OUTLINE, x1_um=200.0)
        with self.assertRaisesRegex(caps.GenError, "leaves the core outline"):
            caps.plan_capacitors(
                SCHEMATIC, DECK, narrow, RAILS, TRACKS, BANK_TOP, TRANSITION_Y, []
            )


class DeckTest(unittest.TestCase):
    def test_deck_constants_match_the_transcribed_law(self) -> None:
        try:
            import klayout_tools  # noqa: F401
        except ImportError:
            self.skipTest("klt not importable under plain python3")
        deck = caps.deck_constants("sky130")
        self.assertAlmostEqual(deck["area_f_um2"], DECK["area_f_um2"])
        self.assertAlmostEqual(deck["perim_f_um"], DECK["perim_f_um"])
        self.assertEqual(deck["mim_classes"], DECK["mim_classes"])


if __name__ == "__main__":
    unittest.main()

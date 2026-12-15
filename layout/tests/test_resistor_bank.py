"""PDK-free unit tests for the folded-resistor bank planner (`_resistor_bank.py`,
issue #461).

The bank decides where every resistor body sits and how each chain end
reaches the channel; a planner regression (two drops on one x, a lane that
crosses a jog, an unqualified fold) is DRC/LVS-silent until a full `klt` run,
so it is pinned here with plain `python3` on fabricated `klt gen` reports
whose geometry mirrors the pinned generator's (a 2.6 um-tall unit block, rows
2.6 um apart, ports 0.195 um from the body's end).
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import _resistor_bank as rb  # noqa: E402


def _res_report(length_um: float, segments: int = 1) -> dict:
    """A `klt gen res_array` report: bbox and ports of a `num=segments,
    rows=segments` xhigh block, as the pinned generator draws it."""
    w = length_um + 1.28
    h = 2.6 * segments
    ports = []
    for i in range(segments):
        y = 0.21 + 2.6 * i
        # boustrophedon: even rows A left / B right, odd rows mirrored
        a_left = i % 2 == 0
        ports.append({"name": f"R{i}_A", "x_um": 0.195 if a_left else length_um + 0.585, "y_um": y, "width_um": 2.2, "direction_deg": 180 if a_left else 0})
        ports.append({"name": f"R{i}_B", "x_um": length_um + 0.585 if a_left else 0.195, "y_um": y, "width_um": 2.2, "direction_deg": 0 if a_left else 180})
    return {
        "bbox_um": {"x0": -0.25, "y0": -1.09, "x1": w - 0.25, "y1": h - 1.09},
        "ports": ports,
    }


def _dev(name: str, length_um: float, a: str, b: str, index: int) -> dict:
    return {
        "kind": "res",
        "id": name,
        "name": name,
        "flavor": "xhigh",
        "length_um": length_um,
        "width_um": 0.42,
        "nets": {"A": a, "B": b, "W": "0"},
        "index": index,
        "segments": rb.plan_fold({"name": name, "length_um": length_um}),
    }


POWER = {"VOUT": {"terminal": "D", "device": "M_PASS"}, "VIN": {"terminal": "S", "device": "M_PASS"}}


def _bank_devices() -> list[dict]:
    # schematic order
    return [
        _dev("R_CZ", 52.0, "EA_CZ", "EA_OUT", 0),
        _dev("R_FB_A", 180.0, "VOUT", "FB", 1),
        _dev("R_FB_B", 180.0, "FB", "N_FBB", 2),
        _dev("R_FB_C", 180.0, "N_FBB", "0", 3),
    ]


def _reports(devices: list[dict]) -> dict:
    return {d["id"]: _res_report(d["length_um"] / d["segments"], d["segments"]) for d in devices}


class FoldPolicyTest(unittest.TestCase):
    def test_qualified_resistors_fold_in_two(self) -> None:
        for name in ("R_FB_A", "R_FB_B", "R_FB_C"):
            self.assertEqual(rb.plan_fold({"name": name, "length_um": 180.0}), 2)

    def test_short_and_strip_resistors_stay_one_body(self) -> None:
        self.assertEqual(rb.plan_fold({"name": "R_CZ", "length_um": 52.0}), 1)
        self.assertEqual(rb.plan_fold({"name": "R_BIAS", "length_um": 370.0}), 1)

    def test_negative_control_unqualified_long_resistor_is_refused(self) -> None:
        with self.assertRaisesRegex(rb.GenError, "no RESISTOR_FOLDS entry"):
            rb.plan_fold({"name": "R_NEW", "length_um": 150.0})

    def test_negative_control_off_grid_fold_is_refused(self) -> None:
        with self.assertRaisesRegex(rb.GenError, "not on the"):
            rb.segment_length_um(10.0, 3)

    def test_segment_lengths_sum_to_the_schematic_length(self) -> None:
        for length, n in ((180.0, 2), (180.0, 4), (370.0, 2), (52.0, 1)):
            self.assertAlmostEqual(n * rb.segment_length_um(length, n), length, places=9)


class OrientationTest(unittest.TestCase):
    def test_mirror_x_moves_the_left_port_to_the_right_edge(self) -> None:
        report = _res_report(90.0)
        oriented = rb.oriented_report(report, "mirror_x")
        self.assertAlmostEqual(oriented["bbox_um"]["x0"], -report["bbox_um"]["x1"])
        a = next(p for p in oriented["ports"] if p["name"] == "R0_A")
        self.assertLess(a["x_um"], 0)
        self.assertEqual(a["direction_deg"], 0)

    def test_rotate_180_swaps_rows_and_sides(self) -> None:
        report = _res_report(90.0, 2)
        oriented = rb.oriented_report(report, "rotate_180")
        a = next(p for p in oriented["ports"] if p["name"] == "R0_A")
        self.assertAlmostEqual(oriented["bbox_um"]["x1"] - a["x_um"], 0.445)
        self.assertGreater(a["y_um"], (oriented["bbox_um"]["y0"] + oriented["bbox_um"]["y1"]) / 2)
        self.assertEqual(a["direction_deg"], 0)
        self.assertAlmostEqual(oriented["bbox_um"]["y0"], -report["bbox_um"]["y1"])
        self.assertAlmostEqual(oriented["bbox_um"]["y1"], -report["bbox_um"]["y0"])

    def test_negative_control_unknown_orientation_is_refused(self) -> None:
        with self.assertRaises(rb.GenError):
            rb.oriented_report(_res_report(90.0), "rotate_90")


class BankPlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.devices = _bank_devices()
        self.plan = rb.plan_resistor_bank(self.devices, _reports(self.devices), POWER, x0=3.0, y0=0.0)

    def test_order_is_unfolded_then_folded_then_the_rising_block(self) -> None:
        self.assertEqual(self.plan["order"], ["R_CZ", "R_FB_B", "R_FB_C", "R_FB_A"])

    def test_blocks_are_stacked_without_overlap_and_left_aligned(self) -> None:
        boxes = [self.plan["placed_bboxes_um"][b] for b in self.plan["order"]]
        for lower, upper in zip(boxes, boxes[1:]):
            self.assertGreaterEqual(upper["y0"] - lower["y1"], rb.BANK_BLOCK_GAP_UM - 1e-9)
            self.assertAlmostEqual(lower["x0"], 3.0)
            self.assertAlmostEqual(upper["x0"], 3.0)

    def test_only_the_load_current_end_rises(self) -> None:
        rising = [e for e in self.plan["chain_ends"] if e["power"]]
        self.assertEqual([(e["block"], e["net"]) for e in rising], [("R_FB_A", "VOUT")])
        top = self.plan["placed_bboxes_um"]["R_FB_A"]
        self.assertGreater(rising[0]["y_um"], top["y1"] - 3.0)

    def test_every_drop_owns_a_unique_x_and_clears_its_own_row(self) -> None:
        ends = [e for e in self.plan["chain_ends"] if not e["power"]]
        xs = [round(e["drop_x_um"], 6) for e in ends]
        self.assertEqual(len(xs), len(set(xs)))
        for end in ends:
            if end["lane"]:
                self.assertNotAlmostEqual(end["drop_x_um"], end["x_um"])
            else:
                self.assertAlmostEqual(end["drop_x_um"], end["x_um"])
            for other in self.plan["order"]:
                box = self.plan["placed_bboxes_um"][other]
                if box["y1"] <= end["pad_y0_um"] + 1e-9:
                    inside = box["x0"] - rb.BANK_DROP_CLEARANCE_UM <= end["drop_x_um"] <= box["x1"] + rb.BANK_DROP_CLEARANCE_UM
                    self.assertFalse(inside, f"{end['block']}.{end['port']} drop crosses {other}")

    def test_a_folded_blocks_top_row_never_drops_straight(self) -> None:
        for end in self.plan["chain_ends"]:
            if end["block"] != "R_CZ" and end["terminal"] == "B" and not end["power"]:
                self.assertIsNotNone(end["lane"])

    def test_lanes_sit_outside_the_blocks_and_higher_rows_take_outer_lanes(self) -> None:
        extent = self.plan["extent_um"]
        for side, lanes in self.plan["lanes"].items():
            for lane in lanes:
                if side == "left":
                    self.assertLess(lane["x_um"], 3.0 - 0.655)
                else:
                    self.assertGreater(lane["x_um"], extent["x1"] - 0.5 - 0.655)
            for inner, outer in zip(lanes, lanes[1:]):
                self.assertGreater(outer["y_top_um"], inner["y_top_um"])
                if side == "left":
                    self.assertLess(outer["x_um"], inner["x_um"])
                else:
                    self.assertGreater(outer["x_um"], inner["x_um"])

    def test_series_joints_are_vertically_aligned(self) -> None:
        self.assertEqual(len(self.plan["joints"]), 3)
        for joint in self.plan["joints"]:
            self.assertAlmostEqual(joint["y1_um"] - joint["y0_um"], 2.6)
            self.assertAlmostEqual(joint["pad_w_um"], 2.2)

    def test_plan_is_deterministic(self) -> None:
        again = rb.plan_resistor_bank(_bank_devices(), _reports(self.devices), POWER, 3.0, 0.0)
        self.assertEqual(again, self.plan)

    def test_the_rising_end_sits_on_its_blocks_top_row(self) -> None:
        rising = next(e for e in self.plan["chain_ends"] if e["power"])
        top = self.plan["placed_bboxes_um"][rising["block"]]
        self.assertGreater(rising["y_um"], (top["y0"] + top["y1"]) / 2)

    def test_negative_control_two_rising_blocks_are_refused(self) -> None:
        devices = _bank_devices()
        # A second rising end cannot be stacked under the first one's riser.
        devices[0]["nets"]["A"] = "VIN"
        with self.assertRaisesRegex(rb.GenError, "must rise"):
            rb.plan_resistor_bank(devices, _reports(devices), POWER, 3.0, 0.0)

    def test_negative_control_misaligned_joint_is_refused(self) -> None:
        devices = _bank_devices()
        reports = _reports(devices)
        for port in reports["R_FB_B"]["ports"]:
            if port["name"] == "R1_A":
                port["x_um"] += 1.0
        with self.assertRaisesRegex(rb.GenError, "not vertically aligned"):
            rb.plan_resistor_bank(devices, reports, POWER, 3.0, 0.0)


class StripPlanTest(unittest.TestCase):
    def test_the_load_current_end_faces_the_rail_band(self) -> None:
        device = _dev("R_BIAS", 370.0, "VIN", "NB", 0)
        plan = rb.plan_strip_resistor(device, _res_report(370.0), POWER, 161.0, 443.0, 3.0, 0.5)
        self.assertEqual(plan["orientation"], "mirror_x")
        ends = {e["terminal"]: e for e in plan["chain_ends"]}
        self.assertGreater(ends["A"]["x_um"], 370.0)
        self.assertLess(ends["B"]["x_um"], 2.0)
        self.assertTrue(ends["B"]["met1_drop"])
        self.assertFalse(ends["A"]["met1_drop"])
        self.assertAlmostEqual(plan["bbox_um"]["y0"], 164.0)

    def test_negative_control_both_ends_on_rails_is_refused(self) -> None:
        device = {**_dev("R_BIAS", 370.0, "VIN", "NB", 0), "nets": {"A": "VIN", "B": "VOUT", "W": "0"}}
        with self.assertRaises(rb.GenError):
            rb.plan_strip_resistor(device, _res_report(370.0), POWER, 161.0, 443.0, 3.0, 0.5)

    def test_negative_control_too_long_for_the_core_is_refused(self) -> None:
        device = {**_dev("R_BIAS", 370.0, "VIN", "NB", 0), "length_um": 445.0}
        with self.assertRaisesRegex(rb.GenError, "does not fit"):
            rb.plan_strip_resistor(device, _res_report(445.0), POWER, 161.0, 443.0, 3.0, 0.5)


class ImmutabilityTest(unittest.TestCase):
    def test_planning_does_not_mutate_the_generator_reports(self) -> None:
        devices = _bank_devices()
        reports = _reports(devices)
        snapshot = copy.deepcopy(reports)
        rb.plan_resistor_bank(devices, reports, POWER, 3.0, 0.0)
        self.assertEqual(reports, snapshot)


if __name__ == "__main__":
    unittest.main()

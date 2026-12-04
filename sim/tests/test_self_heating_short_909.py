"""Issue #909: the self-heating held-short coupling core. Headless, offline:
netlist/request shaping, round planning, the thermal model and the trace
assembly. Not evidence of remote execution."""

from __future__ import annotations

import csv
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR / "current-limit"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _self_heating_short as shs  # noqa: E402
from _sim_script_loader import load_script  # noqa: E402


FIXTURE_PDK_COMMIT = "a" * 40
FIXTURE_WORKER = {
    "pdk": {"stamp_scope": "executed", "stamp_text": "open_pdks " + FIXTURE_PDK_COMMIT},
    "pdk_stamp_comparison": {"status": "match"},
}

BODY = [
    "**.subckt tb_current_limit",
    "VVIN VIN 0 'vsup'",
    "VEN EN 0 dc 'vsup' pwl(0 0 100u 0 101u 'vsup' 10 'vsup')",
    "VVREF VREF 0 1.2",
    "xldo VOUT VREF EN VIN ldo_3v3in_1v8out",
    "COUT VOUT VESR 1u m=1",
    "RESR VESR 0 10m m=1",
    "RLOAD VOUT 0 36 m=1",
    "RFORCE VOUT VF 1e12 m=1",
    "VFORCE VF 0 dc 1.8 pwl(0 1.8 1m 1.8 1.001m 0 10 0)",
    ".nodeset v(VOUT)=0.00015 v(xldo.FB)=0.0001",
    ".subckt ldo_3v3in_1v8out VOUT VREF EN VIN",
    "XR_BIAS VIN NB 0 sky130_fd_pr__res_high_po W=0.42 L=1500 mult=1 m=1",
    "XM_PASS VOUT EA_OUT VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=0.5 W=100 nf=25",
    "+ nrs=0.0029 sa=0 sb=0 sd=0 mult=50 m=50",
    "C_COMP VOUT EA_CZ 150p m=1",
    "XM_TSHUT EA_OUT TS_CMP VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=0.5 W=20",
    ".ends",
    ".end",
]


def synth_point(pid, tripped, temp, p_on=0.7, p_off=1e-4, i_on=0.19, i_off=3e-5):
    """A recorded point with the fields the planner and the curves read."""
    p, i = (p_off, i_off) if tripped else (p_on, i_on)
    kind, rest = pid.split("_", 1)
    mode = rest.split("_", 1)[1] if "_" in rest else ""
    d = {"tripped": tripped, "p_pass_w": p, "i_delivered_a": i, "ts_cmp_avg_v": 0.0 if tripped else 3.6,
         "vin_v": 3.63, "vout_avg_v": 0.0 if pid.startswith("hold_") else 1.8, "p_pre_w": 1e-4,
         "i_pre_a": 1e-5, "ts_cmp_pre_v": 3.6, "vout_pre_v": 1.8}
    if kind == "release":
        d["release"] = {"inside_window": not tripped, "tripped": tripped, "i_delivered_a": i, "ts_cmp_avg_v": d["ts_cmp_avg_v"],
                        "vout_min_v": 1.79 if not tripped else 0.0, "vout_avg_v": 1.8 if not tripped else 0.0,
                        "vout_max_v": 1.81 if not tripped else 0.0}
    return {"process": "ss", "kind": kind, "mode": mode, "temp_c": temp, "derived": d}


class TestNetlist(unittest.TestCase):
    def test_seed_nodes_are_hierarchical(self):
        nodes = shs.seed_nodes(BODY)
        self.assertEqual(nodes[:6], ["vin", "en", "vref", "vout", "vesr", "vf"])
        self.assertIn("xldo.nb", nodes)
        self.assertIn("xldo.ea_out", nodes)
        self.assertIn("xldo.ts_cmp", nodes)
        self.assertIn("xldo.ea_cz", nodes)
        self.assertEqual(nodes[-1], "xldo.ts_cmp")
        self.assertNotIn("xldo.vin", nodes)       # a port is the top-level node
        self.assertEqual(len(nodes), len(set(nodes)))

    def test_request_netlist_rewrites_stimulus_and_drops_nodeset(self):
        for kind in shs.KINDS:
            net = shs.request_netlist(BODY, kind, 3.63)
            self.assertEqual(net[0], ".param vsup=3.63")
            self.assertFalse(any(ln.strip().lower().startswith(".nodeset") for ln in net))
            self.assertFalse(any(ln.strip().lower() == ".end" for ln in net))
            self.assertEqual(net.count(".ends"), 1)              # the subckt end is not the deck end
            for prefix, card in shs.source_lines(kind).items():
                self.assertEqual(net.count(card), 1)
                self.assertEqual([ln for ln in net if ln.split(" ")[0] == prefix and ln != card
                                  and not ln.startswith("+")], [])
            for card in shs.extra_lines(kind):
                self.assertEqual(net.count(card), 1)
        self.assertTrue(any(ln.startswith("VEN EN 0 dc 'vsup' pwl(") for ln in shs.request_netlist(BODY, "start", 3.63)))

    def test_start_regulates_the_load_with_the_fault_path_open(self):
        net = shs.request_netlist(BODY, "start", 3.63)
        # No source drives VOUT before the fault: the bench's 1.8 V forcing PWL is gone.
        self.assertFalse(any(ln.startswith("VFORCE") for ln in net))
        self.assertFalse(any("1.8 1m 1.8" in ln for ln in net))
        # The fault is a switch to ground behind RFORCE, open (control 0) until the 1.0 ms edge.
        self.assertIn("SFORCE VF 0 FCTL 0 SWFAULT", net)
        self.assertIn("RFORCE VOUT VF 1m m=1", net)
        self.assertIn("VFCTL FCTL 0 pwl(0 0 1000u 0 1001u 1 10 1)", net)
        self.assertIn(".model SWFAULT SW(vt=0.5 vh=0.1 ron=1u roff=1e12)", net)
        # hold and release keep their own forcing cards and add nothing.
        for kind in ("hold", "release"):
            self.assertEqual(shs.extra_lines(kind), [])

    def test_drain_probe_measures_only_xm_pass_in_all_segments(self):
        net = shs.instrument_pass_drain(BODY)
        probe = net.index("VPASS VOUT PASS_D 0")
        self.assertTrue(net[probe + 1].startswith("XM_PASS PASS_D EA_OUT VIN VIN "))
        self.assertTrue(net[probe + 2].startswith("+ nrs="))  # same device and multiplicity
        self.assertIn("C_COMP VOUT EA_CZ 150p m=1", net)
        self.assertIn("xldo.pass_d", shs.seed_nodes(net))
        for kind in shs.KINDS:
            cards = {m["name"]: m["spice"] for m in shs.cards(kind, shs.seed_nodes(net))}
            currents = {"ish_avg", "ish_min", "ish_max", "p_avg"}
            if kind == "start":
                currents.update({"ipre_avg", "ppre_avg", "ish_1010"})
            for name in currents:
                self.assertIn("i(v.xldo.vpass)", cards[name])
            self.assertFalse(any("i(vvin)" in card for card in cards.values()))
        with self.assertRaisesRegex(ValueError, "XM_PASS"):
            shs.instrument_pass_drain([line for line in BODY if not line.startswith("XM_PASS")])

    def test_missing_stimulus_card_is_refused(self):
        with self.assertRaises(ValueError):
            shs.request_netlist([ln for ln in BODY if not ln.startswith("VFORCE")], "hold", 3.63)

    def test_cards_have_unique_names_and_cover_the_end_state(self):
        nodes = shs.seed_nodes(BODY)
        for kind in shs.KINDS:
            names = [c["name"] for c in shs.cards(kind, nodes)]
            self.assertEqual(len(names), len(set(names)), kind)
            self.assertEqual(sum(n.startswith("n_") for n in names), len(nodes))
        self.assertEqual(shs.cards("hold", nodes)[-1]["spice"], f".meas tran n_{len(nodes)-1} find v({nodes[-1]}) at=300u")

    def test_tran_is_uic_with_explicit_tmax(self):
        self.assertEqual(shs.kind_args("hold"), "500n 300u 0 500n uic")
        self.assertEqual(shs.kind_args("release"), "500n 1000u 0 500n uic")
        self.assertEqual(shs.kind_args("start"), "500n 1300u 0 500n uic")

    def test_build_request_shapes_one_kind(self):
        nodes = shs.seed_nodes(BODY)
        req = shs.build_request("n.spice", "hold", 3.63, ["ss", "tt"], [100.0], nodes, {"pdk": "sky130A"},
                                ["set ngbehavior=hsa"], 600, [shs.nodeset_rule("ss", {"xldo.nb": 0.8})])
        self.assertEqual(req["corners"], {"process": ["ss", "tt"], "temperature_c": [100.0]})
        self.assertEqual(req["options"]["nodeset"], [{"match": {"process": "ss"}, "values": {"xldo.nb": 0.8}}])
        self.assertEqual(req["batch"], {"capacity_wait_s": 600})
        self.assertNotIn("nodeset", shs.build_request("n.spice", "start", 3.63, ["ss"], [85.0], nodes, {}, [], 600)["options"])


class TestThermalModel(unittest.TestCase):
    def test_constant_power_matches_the_rc_solution(self):
        ta, theta, cth = 85.0, 90.0, 0.4e-3
        p = 0.7
        curve = [(0.0, p), (300.0, p)]
        t_eq = ta + p * theta
        tau = theta * cth
        t0, t1 = 100.0, 140.0
        want = tau * math.log((t_eq - t0) / (t_eq - t1))
        got = shs.traverse_time(t0, t1, curve, ta, theta, cth)
        self.assertAlmostEqual(got, want, delta=want * 1e-3)
        self.assertEqual(shs.equilibrium_temp(curve, ta, theta), t_eq)
        # the cooling leg, driven by the ambient alone, is the same RC decaying
        cool = [(0.0, 0.0), (300.0, 0.0)]
        want_c = tau * math.log((t1 - ta) / (t0 - ta))
        self.assertAlmostEqual(shs.traverse_time(t1, t0, cool, ta, theta, cth), want_c, delta=want_c * 1e-3)

    def test_equilibrium_is_none_past_the_measured_range(self):
        self.assertIsNone(shs.equilibrium_temp([(85.0, 1.5), (178.0, 1.4)], 85.0, 90.0))
        self.assertAlmostEqual(shs.equilibrium_temp([(85.0, 0.7), (178.0, 0.6)], 85.0, 90.0), 142.44, delta=0.01)
        self.assertIsNone(shs.equilibrium_temp([], 85.0, 90.0))

    def test_traverse_never_reaches_past_the_balance_point(self):
        curve = [(85.0, 0.7), (178.0, 0.6)]
        t_eq = shs.equilibrium_temp(curve, 85.0, 90.0)
        self.assertTrue(math.isinf(shs.traverse_time(100.0, t_eq + 5.0, curve, 85.0, 90.0, 0.4e-3)))
        # cooling with no dissipation never drops below the ambient either
        self.assertTrue(math.isinf(shs.traverse_time(100.0, 80.0, [(85.0, 0.0), (178.0, 0.0)], 85.0, 90.0, 0.4e-3)))

    def test_dr008_reference_equilibrium_reproduces_148c(self):
        # DR-008(B) / PR #810: the November ss/3.63 V short current, 216.257 mA at
        # 27 C and 197.912 mA at 125 C, extrapolated linearly; 85 C, 90 C/W -> 148.24 C
        i27, i125 = 0.216257, 0.197912
        slope = (i125 - i27) / (125 - 27)
        curve = [(T, 3.63 * (i27 + slope * (T - 27))) for T in range(27, 260, 2)]
        self.assertAlmostEqual(shs.equilibrium_temp(curve, 85.0, 90.0), 148.24, delta=0.1)
        # at 200 C/W the balance sits above the integrated light-load trip floor (161.875 C)
        self.assertGreater(shs.equilibrium_temp(curve, 85.0, 200.0), 161.875)
        # the same assembly still meets DR-008(A): rated load at 200 C/W stays under 125 C
        self.assertLess(85.0 + 0.093413619 * 200.0, 125.0)

    def test_dissipation_interpolates_and_clamps(self):
        curve = [(100.0, 0.7), (110.0, 0.6)]
        self.assertAlmostEqual(shs.dissipation_at(curve, 105.0), 0.65)
        self.assertEqual(shs.dissipation_at(curve, 50.0), 0.7)
        self.assertEqual(shs.dissipation_at(curve, 150.0), 0.6)
        with self.assertRaises(ValueError):
            shs.dissipation_at([], 100.0)

    def test_grids(self):
        g = shs.heat_grid(85.0)
        self.assertEqual((g[0], g[-1], len(g)), (87.0, 179.0, 47))
        c = shs.cool_grid(165.0)
        self.assertEqual((c[0], c[-1], len(c)), (164.0, 140.0, 25))
        self.assertEqual(shs.nearest([160.0, 161.0, 163.0], 162.6), 163.0)
        self.assertEqual(shs.nearest([160.0, 161.0], 160.5), 160.0)


class TestBrackets(unittest.TestCase):
    def test_trip_bracket(self):
        held = {100 + 2 * k: (100 + 2 * k) >= 163 for k in range(40)}
        self.assertEqual(shs.trip_bracket(held), (162.0, 164.0))
        self.assertIsNone(shs.trip_bracket({t: False for t in held}))
        self.assertEqual(shs.reset_bracket({165.0: True, 164.0: True, 163.0: False, 162.0: False}), (163.0, 164.0))
        self.assertIsNone(shs.reset_bracket({165.0: True, 164.0: True}))


class TestPlanning(unittest.TestCase):
    """Drive plan_chain to completion against a monotone oracle (the comparator
    trips above 162.3 C and releases below 150.1 C) and check what it asks."""

    T_TRIP, T_RESET = 162.3, 150.1

    def oracle(self, kind, temp, mode):
        if kind == "start":
            return False
        if mode in ("", "trip"):
            return temp > self.T_TRIP
        return temp > self.T_RESET          # cooling side: tripped while above the reset

    def drive(self, stop_phase=None):
        rec, rounds = {}, []
        for _ in range(60):
            p = shs.plan_chain(rec, shs.TA_C)
            rounds.append((p["phase"], [(k, t, m, s) for k, t, m, s in p["pending"]]))
            if p["phase"] == stop_phase or not p["pending"]:
                return rec, p, rounds
            for kind, temp, mode, seed in p["pending"]:
                pid = shs.point_id(kind, temp, mode)
                self.assertNotIn(pid, rec)
                self.assertIn(seed, rec) if seed else None
                rec[pid] = synth_point(pid, self.oracle(kind, temp, mode), temp)
        raise AssertionError("did not converge")

    def test_rounds_and_final_brackets(self):
        rec, p, rounds = self.drive()
        self.assertEqual([r[0] for r in rounds],
                         ["start", "heat", "trip_bisect", "trip_bisect", "cool", "reset_bisect", "electrical_done"])
        self.assertEqual(p["phase"], "electrical_done")
        s = p["summary"]
        self.assertAlmostEqual(s["t_trip_c"], 162.25, places=6)        # bracket [162, 162.5]
        self.assertEqual(s["t_trip_bracket_c"], [162.0, 162.5])
        self.assertAlmostEqual(s["t_reset_c"], 150.25, places=6)       # bracket [150, 150.5]
        self.assertEqual(s["t_reset_bracket_c"], [150.0, 150.5])
        self.assertEqual(len(rounds[1][1]), 47)                         # the whole heating grid in one round
        self.assertEqual(len(rounds[4][1]), 25)                         # the whole cooling grid in one round
        # the cooling grid is seeded from the tripped edge, the heating grid from the start
        self.assertTrue(all(seed == "hold_162.5C_trip" for *_, seed in rounds[4][1]))
        self.assertTrue(all(seed == "start_85C" for *_, seed in rounds[1][1]))

    def test_curves_split_by_branch(self):
        rec, p, _ = self.drive()
        s = p["summary"]
        self.assertTrue(all(t <= self.T_TRIP for t, _ in s["heat_curve"]))
        self.assertTrue(all(t > self.T_RESET for t, _ in s["cool_curve"]))
        self.assertIn((85.0, 0.7), s["heat_curve"])
        self.assertIn((162.0, 0.7), s["heat_curve"])
        self.assertNotIn((162.0, 0.7), s["cool_curve"])

    def test_resume_asks_the_same_next_point(self):
        rec, _, rounds = self.drive("trip_bisect")
        first = rounds[2][1][0]
        rec2 = {k: v for k, v in rec.items() if k != shs.point_id(*first[:3])}
        again = shs.plan_chain(rec2, shs.TA_C)
        self.assertEqual([(k, t, m) for k, t, m, _ in again["pending"]], [first[:3]])

    def test_no_trip_within_the_grid(self):
        rec = {"start_85C": synth_point("start_85C", False, 85.0)}
        for t in shs.heat_grid(85.0):
            pid = shs.point_id("hold", t)
            rec[pid] = synth_point(pid, False, t)
        p = shs.plan_chain(rec, shs.TA_C)
        self.assertEqual((p["phase"], p["pending"], p["summary"]["t_trip_c"]), ("no_trip", [], None))

    def test_brackets_include_the_seed_temperature_at_each_grid_edge(self):
        self.T_TRIP, self.T_RESET = 86.8, 86.3
        rec, p, _ = self.drive()
        self.assertEqual(p["phase"], "electrical_done")
        self.assertEqual(p["summary"]["t_trip_bracket_c"], [86.5, 87.0])
        self.assertEqual(p["summary"]["t_reset_bracket_c"], [86.0, 86.5])
        start = rec["start_85C"]
        tr = shs.build_trace(p["summary"], shs.CASES["trip85_200_tripped"], start, None)
        self.assertEqual(tr["events"][-1]["event"], "tripped_release_unreachable")
        self.assertGreaterEqual(tr["release_target"][1], p["summary"]["t_reset_c"])

    def test_release_plan_modes(self):
        rec, p, _ = self.drive()
        modes = {c["mode"] for c in shs.CASES.values()}
        plan = shs.release_plan(p["summary"], rec, modes)
        by_mode = {m: (t, seed) for _, t, m, seed in plan}
        self.assertEqual(set(by_mode), {"eq", "reset", "tripped"})
        self.assertLess(by_mode["eq"][0], 162.25)                       # the reference case stays below the trip
        self.assertEqual(by_mode["reset"][0], 150.25)
        self.assertEqual(by_mode["tripped"][0], 157.25)
        for _, t, m, seed in plan:
            self.assertFalse(rec[seed]["derived"]["tripped"]) if m in ("eq", "reset") else self.assertTrue(rec[seed]["derived"]["tripped"])

    def test_released_cool_grid_is_one_round_from_the_tripped_release(self):
        rec, p, _ = self.drive()
        for kind, temp, mode, seed in shs.release_plan(p["summary"], rec, {c["mode"] for c in shs.CASES.values()}):
            pid = shs.point_id(kind, temp, mode)
            rec[pid] = synth_point(pid, temp > self.T_RESET, temp)
        plan = shs.released_cool_plan(rec, {"eq", "reset", "tripped"})
        self.assertEqual(len(plan), int(shs.RELEASED_COOL_SPAN_C))          # the whole grid, one round
        self.assertEqual([t for _, t, _, _ in plan][0], 156.25)
        self.assertEqual([t for _, t, _, _ in plan][-1], 137.25)
        self.assertTrue(all(seed == "release_157.25C_tripped" for *_, seed in plan))
        for kind, temp, mode, seed in plan:
            pid = shs.point_id(kind, temp, mode)
            rec[pid] = synth_point(pid, temp > self.T_RESET, temp)
        self.assertEqual(shs.released_cool_plan(rec, {"eq", "reset", "tripped"}), [])           # complete: nothing pending
        self.assertEqual(shs.released_cool_plan(rec, {"reset"}), [])          # not requested by the cases
        # a partial record asks only for the missing points
        del rec[shs.point_id("release", 150.25, "cool")]
        self.assertEqual([t for _, t, _, _ in shs.released_cool_plan(rec, {"eq", "reset", "tripped"})], [150.25])


class TestPoints(unittest.TestCase):
    NODES = ["VIN", "EN", "xldo.nb"]

    def values(self, kind, **over):
        names = [c["name"] for c in shs.cards(kind, self.NODES)]
        base = {n: (0.0 if n.startswith("n_") else 1.0) for n in names}
        base.update({"ish_avg": -0.19, "ish_min": -0.1901, "ish_max": -0.1899, "vin_avg": 3.63, "vout_avg": 0.0002,
                     "vout_min": 0.0001, "vout_max": 0.0003, "p_avg": 0.69, "ts_cmp_avg": 3.6, "ts_cmp_min": 3.599,
                     "ts_cmp_max": 3.601})
        base.update(over)
        return base

    def test_extract_reports_missing_duplicate_and_nonfinite(self):
        ms = [{"name": "a.ish_avg", "value": -0.19}, {"name": "a.ish_avg", "value": -0.19},
              {"name": "a.p_avg", "value": None}, {"name": "a.bogus", "value": 1.0}]
        got, reasons = shs.extract_values(ms, "hold", self.NODES)
        self.assertEqual(got, {"ish_avg": -0.19})
        self.assertEqual(len(reasons), 4)                            # 3 bad cards + one "missing" list
        self.assertIn("n_2", reasons[-1])

    def test_summarize_and_interruption(self):
        on = shs.summarize("hold", self.values("hold"))
        self.assertFalse(on["tripped"])
        self.assertAlmostEqual(on["i_delivered_a"], 0.19)
        self.assertEqual(shs.interruption(on, 0.19), "reapplied")
        off = shs.summarize("hold", self.values("hold", ish_avg=-3e-5, ish_min=-3.1e-5, ish_max=-2.9e-5,
                                                p_avg=1e-4, ts_cmp_avg=0.01, ts_cmp_min=0.0, ts_cmp_max=0.02))
        self.assertTrue(off["tripped"])
        self.assertEqual(shs.interruption(off, 0.19), "interrupted")
        self.assertEqual(shs.interruption({**on, "i_delivered_a": 0.09}, 0.19), "conducting")

    def test_start_point_reads_the_pre_fault_window(self):
        s = shs.summarize("start", self.values("start", vout_pre_avg=1.8, vout_pre_min=1.799, vout_pre_max=1.801,
                                               ipre_avg=-1.5e-5, ppre_avg=1.4e-4, ish_1010=-0.5, ts_cmp_1000=3.6))
        self.assertAlmostEqual(s["vout_pre_v"], 1.8)
        self.assertAlmostEqual(s["i_pre_a"], 1.5e-5)
        self.assertAlmostEqual(s["i_10us_after_short_a"], 0.5)

    def test_grade_release(self):
        ok = shs.grade_release(self.values("release", vout_min=1.77, vout_max=1.82, vout_avg=1.799,
                                           **{f"vout_{t}": 1.799 for t in (50, 100, 200, 300, 400, 500)}))
        self.assertTrue(ok["inside_window"])
        self.assertEqual(ok["vout_min_v"], 1.77)
        bad = shs.grade_release(self.values("release", vout_min=1.70, vout_max=1.82))
        self.assertFalse(bad["inside_window"])
        held = shs.grade_release(self.values("release", vout_min=0.0, vout_max=0.0, ts_cmp_avg=0.01,
                                             **{f"vout_{t}": 0.0 for t in (50, 100, 200, 300, 400, 500)}))
        self.assertFalse(held["inside_window"])
        self.assertTrue(held["tripped"])

    def test_seed_from_values(self):
        v = self.values("hold", n_0=1.0, n_1=3.63, n_2=0.8)
        self.assertEqual(shs.seed_from_values(v, self.NODES), {"VIN": 1.0, "EN": 3.63, "xldo.nb": 0.8})


class TestTrace(unittest.TestCase):
    """build_trace over a synthetic corner: the clamp dissipates 0.7 W at every
    temperature (so the balance is Ta + 0.7 theta) and the tripped state 0.1 mW."""

    def corner(self, t_trip=162.25, t_reset=150.25):
        rec = {"start_85C": synth_point("start_85C", False, 85.0)}
        for t in shs.heat_grid(85.0):
            pid = shs.point_id("hold", t)
            rec[pid] = synth_point(pid, t > t_trip, t)
        s = shs.curves(rec, 85.0)
        s.update({"t_trip_c": t_trip, "t_reset_c": t_reset, "t_trip_bracket_c": [t_trip-0.25, t_trip+0.25],
                  "reset_point": {"temp_c": t_reset-0.25, "p_pass_w": 0.7, "ts_cmp_avg_v": 3.6,
                                  "i_delivered_a": 0.19, "vout_avg_v": 1.9e-4}})
        return s, rec["start_85C"]

    def test_reference_case_settles_below_the_trip(self):
        s, start = self.corner()
        tr = shs.build_trace(s, shs.CASES["ref85_90"], start, None)
        v = tr["verdict"]
        self.assertFalse(v["tripped"])
        self.assertEqual(v["equilibrium_c"], 85.0 + 0.7 * 90.0)
        self.assertAlmostEqual(v["peak_t_c"], v["equilibrium_c"] - shs.SETTLE_DK)
        self.assertTrue(v["settled"])
        self.assertEqual([e["event"] for e in tr["events"]], ["short_applied"])
        self.assertTrue(all(r["i_a"] > 0.1 for r in tr["samples"] if r["fault"] == "short"))
        self.assertEqual(tr["samples"][0]["phase"], "regulating")
        ts = [r["t_s"] for r in tr["samples"]]
        self.assertEqual(ts, sorted(ts))
        # the pre-fault second is one state: no invented ramp between regulation and the short
        pre = [r for r in tr["samples"] if r["phase"] == "regulating"]
        self.assertEqual(len(pre), 3)                                   # EN low, EN edge, pre-fault second
        self.assertEqual([r["en_v"] for r in pre], [0.0, 3.63, 3.63])
        self.assertTrue(all(r["p_w"] == pre[1]["p_w"] and r["t_c"] == 85.0 for r in pre[1:]))
        self.assertEqual(tr["samples"][3]["phase"], "short_applied")
        self.assertTrue(all(r["en_v"] == 3.63 for r in tr["samples"][1:]))   # EN stays asserted throughout

    def test_trip_case_cycles_and_the_period_scales_with_heat_capacity(self):
        s, start = self.corner()
        tr = shs.build_trace(s, shs.CASES["trip85_200"], start, None)
        kinds = [e["event"] for e in tr["events"]]
        self.assertEqual(kinds[:5], ["short_applied", "trip", "current_interrupted", "reset", "current_reapplied"])
        self.assertEqual(kinds.count("trip"), 2)                         # one trip per cycle
        self.assertEqual(kinds.count("current_reapplied"), 2)
        v = tr["verdict"]
        self.assertTrue(v["tripped"])
        self.assertEqual((v["peak_t_c"], v["valley_t_c"], v["n_trips"]), (162.25, 150.25, 2))
        self.assertGreater(v["period_s"], 0)
        c10 = shs.build_trace(s, shs.CASES["trip85_200_c10"], start, None)
        self.assertAlmostEqual(c10["verdict"]["period_s"], 10 * v["period_s"], delta=0.02 * v["period_s"])
        self.assertEqual(c10["verdict"]["peak_t_c"], v["peak_t_c"])
        # interrupted samples carry ~zero current, reapplied ones the clamp current
        self.assertTrue(all(r["i_a"] < 1e-3 for r in tr["samples"] if r["phase"] in ("tripped", "cooling")))
        self.assertTrue(all(r["i_a"] > 0.1 for r in tr["samples"] if r["phase"] == "reapplied"))

    def test_failed_interruption_and_unreachable_reset(self):
        s, start = self.corner()
        case = shs.CASES["trip85_200"]
        rel = synth_point("release_150.25C_reset", False, 150.25)
        for current, power, can_cool in [(0.05, 0.1815, True), (0.18, 0.6534, False)]:
            with self.subTest(current=current):
                s["cool_current_curve"] = [(t, current) for t, _ in s["cool_current_curve"]]
                s["cool_curve"] = [(t, power) for t, _ in s["cool_curve"]]
                tr = shs.build_trace(s, case, start, rel)
                events = [e["event"] for e in tr["events"]]
                phases = [v["phase"] for v in shs.resample(tr["samples"])]
                self.assertNotIn("current_interrupted", events)
                self.assertIn("interruption_failed", events)
                self.assertIn("interruption_failed", phases)
                self.assertIsNone(tr["verdict"]["period_s"])
                self.assertEqual("reset" in events, can_cool)
                if not can_cool:
                    self.assertEqual(events[-1], "reset_unreachable")
                    self.assertEqual(phases[-1], "reset_unreachable")
                    self.assertNotIn("release", tr["verdict"])

    def test_reset_current_is_graded_independently_and_stops_failed_reapplication(self):
        s, start = self.corner()
        s["reset_point"]["i_delivered_a"] = 0.05
        tr = shs.build_trace(s, shs.CASES["trip85_200"], start, None)
        self.assertEqual(tr["events"][-1]["event"], "reapplication_failed")
        self.assertEqual(tr["events"][-1]["reference_a"], 0.19)
        self.assertEqual(tr["samples"][-1]["i_a"], 0.05)
        self.assertEqual(tr["verdict"]["n_trips"], 1)
        self.assertEqual(tr["verdict"]["outcome"], "reapplication_failed")

    def test_requested_trip_above_powered_equilibrium_does_not_release(self):
        s, start = self.corner()
        case = {**shs.CASES["trip85_200"], "theta_c_per_w": 90.0}
        rel = synth_point("release_150.25C_reset", False, 150.25)
        tr = shs.build_trace(s, case, start, rel)
        self.assertTrue(tr["verdict"]["settled"])
        self.assertFalse(tr["verdict"]["tripped"])
        self.assertEqual(tr["events"][-1]["event"], "trip_unreachable")
        self.assertEqual(tr["samples"][-1]["phase"], "trip_unreachable")
        self.assertNotIn("release", tr["verdict"])

    def test_release_keeps_the_measured_recovery_instants(self):
        s, start = self.corner()
        rel = synth_point("release_148C_eq", False, 148.0, p_on=0.092, i_on=0.05)
        rel["derived"]["release"]["vout_instants_v"] = {"50": 0.4, "100": 1.4, "200": 1.74, "300": 1.79, "400": 1.798, "500": 1.7982}
        tr = shs.build_trace(s, shs.CASES["ref85_90"], start, {**rel, "mode": "eq"})
        rows = shs.resample(tr["samples"], 100)
        self.assertEqual({r["p_w"] for r in rows if r["fault"] == "released"}, {0.092})
        vouts = [(round(r["t_s"] - tr["events"][-1]["t_s"], 7), r["vout_v"], r["phase"]) for r in rows
                 if r["fault"] == "released"]
        self.assertEqual([v for _, v, _ in vouts][:6], [0.0, 0.4, 1.4, 1.74, 1.79, 1.798])   # release instant + 50..400 us
        self.assertEqual([(v, phase) for t, v, phase in vouts if t == 0.0005],
                         [(1.7982, "recovering"), (1.79, "recovered")])
        self.assertEqual(vouts[-1][2], "recovered")                                            # the graded window closes the trace
        self.assertEqual(rows[-1]["vout_v"], rel["derived"]["release"]["vout_avg_v"])
        self.assertEqual(tr["verdict"]["release"]["mode"], "eq")

    def test_resample_preserves_both_resets_through_release(self):
        s, start = self.corner()
        rel = synth_point("release_150.25C_reset", False, 150.25)
        tr = shs.build_trace(s, shs.CASES["trip85_200"], start, rel)
        rows = shs.resample(tr["samples"])
        resets = [e["t_s"] for e in tr["events"] if e["event"] == "reset"]
        self.assertEqual([[r["phase"] for r in rows if r["t_s"] == t] for t in resets],
                         [["cooling", "reapplied"], ["cooling", "reapplied", "released"]])

    def test_resample_emits_the_exact_endpoint_once(self):
        s, start = self.corner()
        rel = synth_point("release_150.25C_reset", False, 150.25)
        samples = shs.build_trace(s, shs.CASES["trip85_200"], start, rel)["samples"]
        rows = shs.resample(samples)
        end = samples[-1]["t_s"]
        self.assertEqual([r for r in rows if abs(r["t_s"] - end) < 1e-12], [samples[-1]])

    def test_tripped_mode_releases_mid_cooling(self):
        s, start = self.corner()
        rel = synth_point("release_157.25C_tripped", True, 157.25)
        tr = shs.build_trace(s, shs.CASES["trip85_200_tripped"], start, {**rel, "mode": "tripped"})
        self.assertEqual(tr["events"][-1]["event"], "released")
        self.assertAlmostEqual(tr["events"][-1]["t_c"], 157.25)
        self.assertFalse(tr["verdict"]["release"]["inside_window"])
        self.assertEqual(tr["samples"][-1]["phase"], "not_recovered")

    def test_resample_keeps_time_monotone_and_boundaries(self):
        s, start = self.corner()
        tr = shs.build_trace(s, shs.CASES["ref85_90"], start, None)
        rows = shs.resample(tr["samples"], 200)
        self.assertGreaterEqual(len(rows), 200)
        ts = [r["t_s"] for r in rows]
        self.assertEqual(ts, sorted(ts))
        self.assertEqual(next(r["t_s"] for r in rows if r["en_v"] > 0), shs.EN_EDGE_US * 1e-6)
        self.assertAlmostEqual(ts[-1], tr["samples"][-1]["t_s"])
        small = tr["samples"][:5]
        self.assertEqual(shs.resample(small, 200), small)


class TestDriverPlanning(unittest.TestCase):
    """The driver's round grouping and result assembly over synthetic points."""

    def setUp(self):
        self.drv = load_script("self_heating_short_909", SIM_DIR / "current-limit" / "self_heating_short.py")

    def finish(self, out, procs, backend="batch", body=BODY):
        pdk = SimpleNamespace(variant="sky130A", dir=out, lib_file=out / "libs.tech/combined/sky130.lib.spice",
                              installed_commit=FIXTURE_PDK_COMMIT)
        with patch.object(self.drv, "tool_versions", return_value={}):
            return self.drv.finish(SimpleNamespace(backend=backend), pdk, {"open_pdks_commit": FIXTURE_PDK_COMMIT},
                                   {"sha": "abc", "branch": "b", "dirty": False}, "r", out, body, shs.seed_nodes(body), procs)

    def finish_synthetic(self, out, procs):
        # These planner and publication tests have synthetic points and no SPICE requests.
        with patch.object(self.drv, "check_retained_points"):
            return self.finish(out, procs)

    def test_unbracketed_crossings_publish_reached_states_and_measured_recovery(self):
        modes = {case["mode"] for case in shs.CASES.values()}
        for phase in ("no_trip", "no_reset"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                (out / "campaign.json").write_text('{"processes":["ss"]}')
                (out / "points").mkdir()
                points = {}
                for _ in range(16):
                    jobs = self.drv.plan_round(points, ["ss"], modes)
                    if not jobs:
                        break
                    for job in jobs:
                        kind, mode = job["kind"], job["mode"]
                        for t, seed in zip(job["temps"], job["seeds"]):
                            if kind == "hold":
                                off = phase == "no_reset" and (mode == "cool" or t > 162.3)
                            elif kind == "release":
                                off = points[("ss", seed)]["derived"]["tripped"]
                            else:
                                off = False
                            pid = shs.point_id(kind, t, mode)
                            point = {**synth_point(pid, off, t), "seed_point": seed,
                                     "remote": {"job_id": "batch-job", "worker_environment": FIXTURE_WORKER}}
                            points[("ss", pid)] = point
                            self.drv.point_path(out, "ss", pid).write_text(json.dumps(point))
                else:
                    self.fail("planner did not terminate")

                missing = self.drv.point_path(out, "ss", "release_148C_eq")
                saved = missing.read_bytes()
                missing.unlink()
                self.assertEqual(self.finish_synthetic(out, ["ss"]), 1)
                self.assertFalse((out / "result.json").exists())
                missing.write_bytes(saved)
                self.assertEqual(self.finish_synthetic(out, ["ss"]), 0)
                corner = json.loads((out / "result.json").read_text())["corners"]["ss"]
                self.assertEqual(corner["phase"], phase)
                self.assertEqual(set(corner["cases"]), set(shs.CASES))
                ref = corner["cases"]["ref85_90"]["verdict"]
                self.assertEqual(ref["equilibrium_c"], 148.0)
                self.assertTrue(ref["release"]["inside_window"])
                trip = corner["cases"]["trip85_200"]
                events = [e["event"] for e in trip["events"]]
                last = next(row for row in reversed(trip["trace"]) if row["fault"] == "short")
                problem = "trip_unbracketed" if phase == "no_trip" else "reset_unbracketed"
                self.assertEqual(events[-2:], [problem, "released"])
                self.assertEqual(last["phase"], problem)
                self.assertNotIn("current_reapplied", events)
                self.assertEqual("current_interrupted" in events, phase == "no_reset")
                e = corner["electrical"]
                limit = e["heat_curve"][-1][0] if phase == "no_trip" else e["cool_curve"][0][0]
                self.assertAlmostEqual(last["t_c"], limit)
                rel = trip["verdict"]["release"]
                self.assertEqual(rel["t_c"], limit)
                self.assertEqual(rel["inside_window"], phase == "no_trip")
                seed = points[("ss", shs.point_id("release", limit, rel["mode"]))]["seed_point"]
                self.assertEqual(points[("ss", seed)]["derived"]["tripped"], phase == "no_reset")
                early = corner["cases"]["trip85_200_tripped"]["verdict"]["release"]
                if phase == "no_reset":
                    self.assertEqual((early["mode"], early["t_c"]), ("tripped", e["t_trip_c"] - 5))
                self.assertIn(problem, (out / "record.md").read_text())
                self.assertIn(problem, (out / "trace_ss_trip85_200.csv").read_text())

    def test_held_voltages_follow_the_measured_branch_in_json_and_csv(self):
        points = self.record()
        for point in points.values():
            d, t = point["derived"], point["temp_c"]
            cmp_base, out_base = (0.02, 1e-8) if d["tripped"] else (3.5, 2e-4)
            d.update(ts_cmp_avg_v=cmp_base + t * 1e-4, vout_avg_v=out_base + t * 1e-8)
        case = self.drv.assemble(points, ["ss"])["ss"]["cases"]["trip85_200"]
        csv_rows = list(csv.DictReader(io.StringIO(self.drv.trace_csv(shs.resample(case["trace"])))))
        for rows, t_key in ((case["trace"], "t_c"), (csv_rows, "t_pass_c")):
            for phase, cmp_base, out_base in (("heating", 3.5, 2e-4), ("cooling", 0.02, 1e-8)):
                interior = [r for r in rows if r["phase"] == phase and 152 < float(r[t_key]) < 158]
                self.assertGreater(len(interior), 5)
                for row in interior:
                    t = float(row[t_key])
                    self.assertAlmostEqual(float(row["ts_cmp_v"]), cmp_base + t * 1e-4, delta=6e-7)
                    self.assertAlmostEqual(float(row["vout_v"]), out_base + t * 1e-8, delta=6e-11)

    def test_narrowed_or_empty_selection_cannot_seal_a_partial_campaign(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "campaign.json").write_text('{"processes":["ss","tt"]}')
            (out / "points").mkdir()
            points = self.record()
            for kind, t, mode, _ in shs.released_cool_plan(self.drv.chain_of(points, "ss"), {"tripped"}):
                pid = shs.point_id(kind, t, mode)
                points[("ss", pid)] = synth_point(pid, False, t)
            points[("tt", "start_85C")] = {**points[("ss", "start_85C")], "process": "tt"}
            for key, point in points.items():
                point["remote"] = {"job_id": "batch-job", "worker_environment": FIXTURE_WORKER}
                self.drv.point_path(out, *key).write_text(json.dumps(point))
            self.assertEqual(self.finish_synthetic(out, ["ss", "tt"]), 1)
            for procs in (["ss"], []):
                with self.assertRaises(ValueError):
                    self.finish_synthetic(out, procs)
                self.assertFalse((out / "result.json").exists())
            saved_points = self.drv.load_points(out)
            for selection in (None, ["tt", "ss"]):
                self.assertEqual(self.drv.recorded_campaign(out, selection, "batch", saved_points),
                                 (["ss", "tt"], "batch"))

    def test_cli_persists_selection_before_simulation_and_reuses_it_on_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            with (patch.object(self.drv, "load_pin"), patch.object(self.drv, "resolve_pdk"),
                  patch.object(self.drv, "git_state", return_value={"sha": "abc"}),
                  patch.object(self.drv, "netlist_body_for_coupling", return_value=(BODY, 0)),
                  patch.object(self.drv, "run_batch", return_value=1) as run):
                for flags in (["--out", str(out), "--processes", "ss,tt"], ["--resume", str(out)]):
                    with patch.object(sys, "argv", ["driver", *flags]):
                        self.assertEqual(self.drv.main(), 1)
                    self.assertEqual(run.call_args.args[-1], ["ss", "tt"])
                    self.assertEqual(json.loads((out / "campaign.json").read_text()),
                                     {"processes": ["ss", "tt"], "backend": "batch"})
                for flags in (["--resume", str(out), "--processes", "ss"], ["--processes", ""]):
                    with patch.object(sys, "argv", ["driver", *flags]), patch.object(sys, "stderr", io.StringIO()):
                        with self.assertRaises(SystemExit):
                            self.drv.main()
                self.assertEqual(run.call_count, 2)

    def test_batch_resume_refuses_all_99_local_points_before_publication(self):
        source = SIM_DIR / "current-limit/diagnostics/20261204-053239-9f2d242f-self-heating-short-regulated-start"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            body = (source / "netlist.spice").read_text().splitlines()
            with (patch.object(sys, "argv", ["driver", "--backend", "local", "--processes", "ss", "--out", str(out)]),
                  patch.object(self.drv, "load_pin"), patch.object(self.drv, "resolve_pdk"),
                  patch.object(self.drv, "git_state", return_value={"sha": "abc"}),
                  patch.object(self.drv, "netlist_body_for_coupling", return_value=(body, 0)),
                  patch.object(self.drv, "run_local", return_value=1)):
                self.assertEqual(self.drv.main(), 1)
            shutil.copytree(source / "requests", out / "requests")
            shutil.copytree(source / "points", out / "points")
            self.assertEqual(len(self.drv.load_points(out)), 99)
            manifest = out / "campaign.json"
            local = json.loads(manifest.read_text())
            self.assertEqual(local, {"processes": ["ss"], "backend": "local"})
            for campaign in (local, {"processes": ["ss"]},
                             {"processes": ["ss"], "backend": "batch"}):
                with self.subTest(campaign=campaign):
                    manifest.write_text(json.dumps(campaign))
                    with (patch.object(sys, "argv", ["driver", "--resume", str(out)]),
                          patch.object(sys, "stderr", new_callable=io.StringIO) as err,
                          patch.object(self.drv, "load_pin", side_effect=AssertionError("started simulator setup")),
                          self.assertRaises(SystemExit)):
                        self.drv.main()
                    self.assertIn("backend", err.getvalue())
                    with self.assertRaisesRegex(ValueError, "backend"):
                        self.finish(out, ["ss"])
                    self.assertFalse((out / "result.json").exists())
                    self.assertFalse((out / "record.md").exists())
            manifest.write_text(json.dumps(local))
            self.assertEqual(self.finish(out, ["ss"], backend="local", body=body), 0)
            result = json.loads((out / "result.json").read_text())
            self.assertEqual(result["backend"], "local")
            self.assertEqual(result["jobs"], [])
            self.assertEqual(result["worker_pdk"], [])
            self.assertEqual(result["corners"], json.loads((source / "result.json").read_text())["corners"])
            for trace in source.glob("trace_*.csv"):
                self.assertEqual(trace.read_bytes(), (out / trace.name).read_bytes())

    def stage_batch_retry(self, source, out, *, start_only=False):
        """Keep real electrical artifacts and supply offline batch receipts for those exact requests."""
        shutil.copy(source / "netlist.spice", out)
        (out / "campaign.json").write_text('{"processes":["ss"],"backend":"batch"}')
        (out / "points").mkdir()
        (out / "responses").mkdir()
        for saved in (source / "requests").glob("round01" if start_only else "round*"):
            folder = shutil.copytree(saved, out / "requests" / saved.name)
            rows = [{"request": path.name, "job_id": f"fixture-{path.stem}"} for path in folder.glob("*.json")]
            (out / "responses" / folder.with_suffix(".json").name).write_text(
                json.dumps({"request_count": len(rows), "requests": rows}))
        for path in (source / "points").glob("*__start_*.json" if start_only else "*.json"):
            point = json.loads(path.read_text())
            point["remote"]["job_id"] = f"fixture-{point['klt_request']}"
            point["remote"]["worker_environment"] = FIXTURE_WORKER
            (out / "points" / path.name).write_text(json.dumps(point))

    def resume_offline(self, out, submit=None):
        body = (out / "netlist.spice").read_text().splitlines()
        pdk = SimpleNamespace(variant="sky130A", dir=out, root=out, lib_file=out / "libs.tech/combined/sky130.lib.spice",
                              installed_commit=FIXTURE_PDK_COMMIT)
        with (patch.object(tempfile, "tempdir", str(out)),
              patch.object(sys, "argv", ["driver", "--resume", str(out), "--capacity-wait-s", "120"]),
              patch.object(self.drv, "load_pin", return_value={"open_pdks_commit": FIXTURE_PDK_COMMIT}),
              patch.object(self.drv, "resolve_pdk", return_value=pdk),
              patch.object(self.drv, "git_state", return_value={"sha": "abc", "branch": "b", "dirty": False}),
              patch.object(self.drv, "netlist_body_for_coupling", return_value=(body, 0)),
              patch.object(self.drv, "klt_cmd", return_value=["klt"]), patch.object(self.drv, "tool_versions", return_value={}),
              patch.object(self.drv.subprocess, "run", side_effect=submit or AssertionError("unexpected fleet submission"))):
            return self.drv.main()

    def test_forced_start_retry_fails_before_planning_or_publication(self):
        source = self.drv.DIAG_DIR / "20261203-233419-287672ba-self-heating-short-drain-probe"
        for start_only in (True, False):
            with self.subTest(start_only=start_only), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                self.stage_batch_retry(source, out, start_only=start_only)
                with (patch.object(self.drv, "plan_round", side_effect=AssertionError("planned from stale points")),
                      patch.object(sys, "stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit)):
                    self.resume_offline(out)
                self.assertIn("ss_start_85C.spice stimulus differs", err.getvalue())
                self.assertIn("start a new campaign", err.getvalue())
                self.assertFalse((out / "result.json").exists())
                with self.assertRaisesRegex(ValueError, "ss_start_85C.spice stimulus differs"):
                    self.finish(out, ["ss"], body=(out / "netlist.spice").read_text().splitlines())
                self.assertFalse((out / "record.md").exists())

    def test_compatible_start_seeds_the_next_batch_round(self):
        source = self.drv.DIAG_DIR / "20261204-053239-9f2d242f-self-heating-short-regulated-start"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.stage_batch_retry(source, out, start_only=True)
            start = json.loads((out / "points/ss__start_85C.json").read_text())

            def refuse_capacity(cmd, **kwargs):
                path = Path(cmd[cmd.index("--batch-set") + 1])
                req = json.loads(path.read_text())
                self.assertEqual(req["corners"], {"process": ["ss"], "temperature_c": list(range(87, 180, 2))})
                self.assertEqual(req["options"]["nodeset"], [shs.nodeset_rule("ss", start["seed"])])
                row = {"request": str(path), "error": {"code": "batch_no_capacity"}}
                return SimpleNamespace(stdout=json.dumps({"requests": [row]}), returncode=1)

            self.assertEqual(self.resume_offline(out, refuse_capacity), 3)
            self.assertTrue((out / "requests/round02/ss_hold.json").exists())
            self.assertFalse((out / "result.json").exists())

    def test_retry_rejects_incompatible_worker_stamps_before_planning_and_publication(self):
        source = self.drv.DIAG_DIR / "20261204-053239-9f2d242f-self-heating-short-regulated-start"
        other_commit = "b" * 40
        for start_only in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                self.stage_batch_retry(source, out, start_only=start_only)
                # A later point can contaminate an otherwise matching, fully measured run.
                pid = "start_85C" if start_only else "hold_87C"
                path = self.drv.point_path(out, "ss", pid)
                point = json.loads(path.read_text())
                body = (out / "netlist.spice").read_text().splitlines()
                for worker, reason in (
                    ({"pdk": {"stamp_scope": "executed", "stamp_text": "open_pdks " + other_commit}}, other_commit),
                    ({}, "unavailable"),
                    ({**FIXTURE_WORKER, "pdk_stamp_comparison": {"status": "mismatch"}}, "mismatch"),
                ):
                    with self.subTest(point=pid, reason=reason):
                        point["remote"]["worker_environment"] = worker
                        path.write_text(json.dumps(point))
                        with (patch.object(self.drv, "plan_round", side_effect=AssertionError("used unverified point")),
                              patch.object(sys, "stderr", new_callable=io.StringIO) as err,
                              self.assertRaises(SystemExit)):
                            self.resume_offline(out)
                        with self.assertRaises(ValueError) as exc:
                            self.finish(out, ["ss"], body=body)
                        for message in (err.getvalue(), str(exc.exception)):
                            self.assertIn(f"ss/{pid}", message)
                            self.assertIn(reason, message)
                            self.assertIn(FIXTURE_PDK_COMMIT, message)
                            self.assertIn("start a new campaign", message)
                        self.assertFalse((out / "result.json").exists())
                        self.assertFalse((out / "record.md").exists())

    def test_compatible_retry_publishes_the_same_four_traces(self):
        source = self.drv.DIAG_DIR / "20261204-053239-9f2d242f-self-heating-short-regulated-start"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.stage_batch_retry(source, out)
            self.assertEqual(self.resume_offline(out), 0)
            result = json.loads((out / "result.json").read_text())
            self.assertTrue(result["complete"])
            self.assertEqual(result["n_points"], 99)
            self.assertEqual(result["worker_pdk"], [json.dumps(FIXTURE_WORKER, sort_keys=True)])
            self.assertIn("1 distinct stamp", (out / "record.md").read_text())
            self.assertEqual(result["corners"], json.loads((source / "result.json").read_text())["corners"])
            for trace in source.glob("trace_*.csv"):
                self.assertEqual((out / trace.name).read_bytes(), trace.read_bytes())

    def test_retry_checks_measurements_in_the_round_that_produced_the_point(self):
        source = self.drv.DIAG_DIR / "20261204-053239-9f2d242f-self-heating-short-regulated-start"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.stage_batch_retry(source, out)
            path = next((out / "requests").glob("round*/ss_release_eq_*.json"))
            # A compatible request with the same name in another round
            # cannot establish how this point was measured.
            retry = out / "requests" / "round99"
            retry.mkdir()
            shutil.copy(path, retry)
            shutil.copy(path.with_suffix(".spice"), retry)
            (out / "responses/round99.json").write_text(json.dumps(
                {"requests": [{"request": path.name, "job_id": "other-job"}]}))
            req = json.loads(path.read_text())
            req["measurements"][0]["spice"] += " from=1u"
            path.write_text(json.dumps(req))
            for problem in ("differs from the current release simulation request", "No such file"):
                with (patch.object(sys, "stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit)):
                    self.resume_offline(out)
                self.assertIn(problem, err.getvalue())
                self.assertFalse((out / "result.json").exists())
                path.unlink(missing_ok=True)

    def test_legacy_resume_recovers_corners_from_the_complete_start_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "responses").mkdir()
            envelope = {"request_count": 2, "requests": [{"request": f"{c}_start.json"} for c in ("ss", "tt")]}
            (out / "responses" / "round01.json").write_text(json.dumps(envelope))
            self.assertEqual(self.drv.recorded_campaign(out, None, "batch", {}), (["ss", "tt"], "batch"))
            with self.assertRaisesRegex(ValueError, "recorded selection"):
                self.drv.recorded_campaign(out, ["ss"], "batch", {})

    def test_empty_and_mixed_campaigns_need_unambiguous_backend_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            manifest = out / "campaign.json"
            manifest.write_text('{"processes":["ss"],"backend":"local"}')
            with self.assertRaisesRegex(ValueError, "local"):
                self.drv.recorded_campaign(out, None, "batch", {})
            manifest.write_text('{"processes":["ss"]}')
            with self.assertRaisesRegex(ValueError, "unknown"):
                self.drv.recorded_campaign(out, None, "batch", {})
            points = {("ss", "start_85C"): {"remote": {"job_id": "batch-job"}},
                      ("ss", "hold_150C"): {"remote": {"job_id": None}}}
            for backend in ("local", "batch"):
                with self.assertRaisesRegex(ValueError, "batch, local"):
                    self.drv.recorded_campaign(out, None, backend, points)
            del points[("ss", "hold_150C")]["remote"]["job_id"]
            with self.assertRaisesRegex(ValueError, "missing backend evidence for ss/hold_150C"):
                self.drv.recorded_campaign(out, None, "batch", points)

    def record(self, t_trip=162.3, t_reset=150.1):
        """A finished ss chain (the TestPlanning oracle) plus its release points."""
        rec = {("ss", shs.point_id("start", 85.0)): synth_point("start_85C", False, 85.0)}

        def oracle(kind, temp, mode):
            if kind == "start":
                return False
            return temp > (t_trip if mode in ("", "trip") else t_reset)

        for _ in range(60):
            chain = {pid: p for (_pr, pid), p in rec.items()}
            p = shs.plan_chain(chain, 85.0)
            if not p["pending"]:
                break
            for kind, temp, mode, _seed in p["pending"]:
                pid = shs.point_id(kind, temp, mode)
                rec[("ss", pid)] = synth_point(pid, oracle(kind, temp, mode), temp)
        for kind, temp, mode, _seed in shs.release_plan(p["summary"], chain, {"eq", "reset", "tripped"}):
            pid = shs.point_id(kind, temp, mode)
            rec[("ss", pid)] = synth_point(pid, temp > t_reset, temp)
        return rec

    def test_plan_round_groups_by_kind_process_mode_and_seed(self):
        jobs = self.drv.plan_round({}, ["ss", "tt"], {"eq"})
        self.assertEqual([(j["kind"], j["proc"], j["mode"], j["temps"]) for j in jobs],
                         [("start", "ss", "", [85.0]), ("start", "tt", "", [85.0])])
        rec = self.record()
        releases = {k: v for k, v in rec.items() if k[1].startswith("release_")}
        rec = {k: v for k, v in rec.items() if not k[1].startswith("release_")}
        jobs = self.drv.plan_round(rec, ["ss"], {"eq", "reset", "tripped", "cool"})
        self.assertEqual([(j["kind"], j["mode"], len(j["temps"])) for j in jobs],
                         [("release", "eq", 1), ("release", "reset", 1), ("release", "tripped", 1)])
        self.assertEqual(len({j["name"] for j in jobs}), 3)
        # once the tripped release is recorded, the released cooling grid is one 20-point request
        rec.update(releases)
        jobs = self.drv.plan_round(rec, ["ss"], {"eq", "reset", "tripped", "cool"})
        self.assertEqual([(j["kind"], j["mode"], len(j["temps"])) for j in jobs],
                         [("release", "cool", int(shs.RELEASED_COOL_SPAN_C))])
        self.assertTrue(all(seed == "release_157.25C_tripped" for seed in jobs[0]["seeds"]))
        self.assertEqual(self.drv.plan_round({}, ["ss", "tt"], {"eq"})[0]["kind"], "start")

    def test_assemble_builds_every_case_with_its_release(self):
        rec = self.record()
        points = {("ss", shs.point_id("release", t, "cool")): synth_point(
            shs.point_id("release", t, "cool"), t > 150.1, t) for t in (156.25, 155.25, 149.25, 148.25)}
        rec.update(points)
        per = self.drv.assemble(rec, ["ss"])
        c = per["ss"]
        self.assertEqual(c["phase"], "electrical_done")
        self.assertEqual(set(c["cases"]), set(shs.CASES))
        self.assertFalse(c["cases"]["ref85_90"]["verdict"]["tripped"])
        self.assertTrue(c["cases"]["trip85_200"]["verdict"]["tripped"])
        self.assertEqual(c["cases"]["trip85_200"]["verdict"]["release"]["mode"], "reset")
        self.assertTrue(c["cases"]["trip85_200_tripped"]["verdict"]["release"]["tripped"])
        self.assertEqual((c["released_cool_recovered_c"], c["released_cool_held_c"]), ([148.25, 149.25], [155.25, 156.25]))
        self.assertEqual(c["electrical"]["t_trip_c"], 162.25)

    def test_record_reports_failed_reset_using_the_independent_heating_branch(self):
        points = self.record()
        for point in points.values():
            if point["kind"] == "hold" and point["mode"] in ("reset", "cool") and not point["derived"]["tripped"]:
                point["derived"]["i_delivered_a"] = 0.05
        corners = self.drv.assemble(points, ["ss"])
        r = {"corners": corners, "cases": shs.CASES, "conditions": {"TA_C": 85.0, "VSUP": 3.63}}
        case = corners["ss"]["cases"]["trip85_200"]
        self.assertEqual(case["events"][-2]["event"], "reapplication_failed")
        self.assertEqual(case["events"][-2]["reference_a"], 0.19)
        self.assertEqual(case["events"][-1]["event"], "released")
        self.assertIn("reapplication_failed", self.drv.trace_csv(shs.resample(case["trace"])))
        table = "\n".join(self.drv.render_results(r, points))
        self.assertIn("reapplication_failed", table)
        self.assertNotIn("trips, cycles", table)

    def test_incomplete_then_retried_finish_publishes_all_artifacts(self):
        points = self.record()
        reset = next(k for k in points if k[1].endswith("_reset") and k[1].startswith("release_"))
        chain = self.drv.chain_of(points, "ss")
        for kind, temp, mode, _ in shs.released_cool_plan(chain, {"tripped"}):
            pid = shs.point_id(kind, temp, mode)
            points[("ss", pid)] = synth_point(pid, temp > 150.1, temp)
        for point in points.values():
            point["remote"] = {"job_id": "batch-job", "worker_environment": FIXTURE_WORKER}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "campaign.json").write_text(json.dumps({"processes": ["ss"]}))
            (out / "points").mkdir()
            (out / "failures.jsonl").write_text('{"failure":"missing measurement"}\n')
            for key, point in points.items():
                if key != reset:
                    self.drv.point_path(out, *key).write_text(json.dumps(point))

            self.assertEqual(self.finish_synthetic(out, ["ss"]), 1)
            self.assertFalse(list(out.glob("trace*.csv")))
            self.assertFalse((out / "result.json").exists())
            partial, = (out / "incomplete").glob("*/result.json")
            self.assertFalse(json.loads(partial.read_text())["complete"])
            self.drv.point_path(out, *reset).write_text(json.dumps(points[reset]))

            # A process death after publishing the record but before
            # publishing result.json must still allow a complete retry.
            replace = Path.replace

            def interrupt_marker(path, dest):
                if dest == out / "result.json":
                    raise OSError("interrupted")
                return replace(path, dest)

            with patch.object(Path, "replace", interrupt_marker), self.assertRaisesRegex(OSError, "interrupted"):
                self.finish_synthetic(out, ["ss"])
            self.assertFalse((out / "result.json").exists())
            self.assertEqual(self.finish_synthetic(out, ["ss"]), 0)
            result = json.loads((out / "result.json").read_text())
            self.assertTrue(result["complete"])
            self.assertIn("## Results", (out / "record.md").read_text())
            self.assertEqual(len(list(out.glob("trace*.csv"))), len(shs.CASES))
            self.assertTrue((out / "failures.jsonl").is_file())

    def test_local_diagnostic_ends_the_default_uncapped_run(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            pdk = SimpleNamespace(root=out, variant="sky130A", dir=out, lib_file=out / "model")
            args = SimpleNamespace(max_rounds=0, backend="local")
            response = SimpleNamespace(stdout="{}", returncode=0)
            with (patch.object(self.drv, "write_request", return_value=out / "req.json"),
                  patch.object(self.drv, "klt_cmd", return_value=["klt"]),
                  patch.object(self.drv.subprocess, "run", return_value=response) as run,
                  patch.object(self.drv, "ingest_report", return_value=(0, ["missing measurement"])),
                  patch.object(self.drv, "finish", return_value=1) as finish):
                self.assertEqual(self.drv.run_local(args, pdk, {}, {}, "r", out, [], [], "ss"), 1)
            run.assert_called_once()
            finish.assert_called_once()
            self.assertIn("missing measurement", (out / "failures.jsonl").read_text())

    def test_trace_csv_columns(self):
        rows = [{"t_s": 1e-3, "en_v": 3.63, "t_c": 100.0, "p_w": 0.7, "i_a": 0.19, "ts_cmp_v": 3.6, "vout_v": 0.0,
                 "fault": "short", "phase": "heating"}]
        lines = self.drv.trace_csv(rows).strip().splitlines()
        self.assertEqual(lines[0].split(","),
                         ["t_s", "en_v", "t_pass_c", "t_sensor_c", "p_pass_w", "i_pass_a", "ts_cmp_v", "vout_v", "fault",
                          "phase"])
        self.assertEqual(lines[1].split(",")[1], "3.630")
        self.assertEqual(lines[1].split(",")[2:4], ["100.0000", "100.0000"])     # one node: sensor = pass

    def test_record_renders_units_and_tool_tokens(self):
        rec = {("ss", shs.point_id("start", 85.0)): synth_point("start_85C", False, 85.0)}
        r = {"record_id": "x", "conditions": {k: getattr(shs, k) for k in self.drv.CONDITION_KEYS}, "cases": shs.CASES,
             "corners": {"ss": {"phase": "start"}}, "n_points": 1, "worker_pdk": [], "complete": False,
             "tools": {"ngspice": "******\n** ngspice-47 : Circuit level simulation program", "xschem": "XSCHEM V3.4.7",
                       "declared": {"ngspice": "42", "xschem": "3.4.4"}, "on_baseline": False},
             "pdk": {"variant": "sky130A", "pinned_commit": "f6ee", "installed_commit": "f6ee", "lib": "l"},
             "repo": {"sha": "abc", "branch": "b", "dirty": False}, "command": "c", "inputs": {}, "netlist_sha256": "n",
             "seed_nodes": [], "timestamp": "t", "light_load_staircase": {}, "backend": "batch"}
        text = self.drv.render_record(r, rec)
        self.assertIn("silicon die (1.63 J/(cm³·K)) is 0.41 mJ/K", text)      # 1 mm^2 x 250 um of silicon
        self.assertIn("ngspice ngspice-47 / xschem XSCHEM V3.4.7", text)
        self.assertIn("Electrical campaign phase: **start**", text)
        self.assertEqual(self.drv._version_token(None), "—")

    def test_portable_request_ignores_the_scratch_directory(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a.json", Path(d) / "b.json"
            a.write_text('{"netlist": "/x/selfheat-batch-abc/round01/n.spice"}')
            b.write_text('{"netlist": "/y/selfheat-batch-xyz/round01/n.spice"}')
            self.assertEqual(self.drv._portable(a), self.drv._portable(b))


if __name__ == "__main__":
    unittest.main()

"""PDK-free verdict tests for the layout evidence renderers (issues #278, #306).

Pins the verdict logic that `record.md` headlines ("Item 11 verdict: MET",
"Overall verdict: MATCH") to one passing case and one negative control per
clause, so a dropped conjunct (e.g. the `bool(ties)` guard) fails CI.

Issue #306 extends the boundary to the cap-rail demonstrator, the folded-resistor
PVT study and qualification renderer, the trivial-cell record and the
official-DRC marker-family summary. Where a committed record can be replayed
without a PDK, the regression classes re-render it and require byte-identical
output; where it cannot (the PVT study's simulations, the KLayout geometry
census), direct behaviour tests pin the extracted helper.

Standard library only; runs in the headless `checks` job (no klayout wheel).
The scripts' filenames contain hyphens, so they are loaded by path.
"""

from __future__ import annotations

import contextlib
import io
import hashlib
import gzip
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock
from _layout_script_loader import load_script  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / "bin"
LAYOUT = BIN.parent
sys.path.insert(0, str(BIN))


def _load(filename: str, name: str):
    return load_script(name, BIN / filename)


erc = _load("render-ldo-erc-record.py", "render_ldo_erc_record")
lvs = _load("render-ldo-lvs-record.py", "render_ldo_lvs_record")
area = _load("render-ldo-area-record.py", "render_ldo_area_record")
cap_rail = _load("render-cap-rail-record.py", "render_cap_rail_record")
fr_pvt = _load("run-folded-res-pvt.py", "run_folded_res_pvt")
fr_qual = _load("render-folded-res-qual-record.py", "render_folded_res_qual_record")
trivial = _load("render-record.py", "render_record")

import _official_drc as od  # noqa: E402
import _layout_record_common as record_common  # noqa: E402

CAP_RAIL_RECORD = LAYOUT / "cap-rail-demo" / "reports" / "20261123-201859-6f2a9f2e"
QUAL_RECORDS = [
    LAYOUT / "folded-res-qual" / "reports" / rid
    for rid in ("20261010-032804-ea209d2", "20261010-033502-704005c")
]
TRIVIAL_RECORD = LAYOUT / "trivial-cell" / "reports" / "20260814-002846-42bbf2e"
OFFICIAL_DRC_RECORD = LAYOUT / "ldo-core" / "reports" / "20261010-045715-e17e713"


class Item11VerdictTests(unittest.TestCase):
    SUPPLIES = ["VIN", "0"]
    TIES = ["substrate_tie", "nwell_tie"]

    def kwargs(self, **over):
        base = dict(
            item_11_findings=[],
            net_work_checked=[f'erc.net_connectivity:["{s}"]' for s in self.SUPPLIES],
            supplies=self.SUPPLIES,
            tie_work_checked=[f'erc.missing_tie:["{t}"]' for t in self.TIES],
            ties=self.TIES,
            tie_work_skipped=[],
        )
        base.update(over)
        return base

    def test_clean_run_is_met(self):
        self.assertTrue(erc.item_11_met(**self.kwargs()))

    def test_any_finding_is_not_met(self):
        self.assertFalse(erc.item_11_met(**self.kwargs(item_11_findings=["erc.supply_short"])))

    def test_unchecked_supply_is_not_met(self):
        self.assertFalse(
            erc.item_11_met(**self.kwargs(net_work_checked=['erc.net_connectivity:["VIN"]']))
        )

    def test_unchecked_tie_is_not_met(self):
        self.assertFalse(
            erc.item_11_met(**self.kwargs(tie_work_checked=['erc.missing_tie:["nwell_tie"]']))
        )

    def test_skipped_tie_work_is_not_met(self):
        self.assertFalse(
            erc.item_11_met(**self.kwargs(tie_work_skipped=[{"id": 'erc.missing_tie:["x"]'}]))
        )

    def test_no_declared_ties_is_not_met(self):
        # Counts match (0 == 0) and nothing fired; only bool(ties) blocks MET.
        self.assertFalse(erc.item_11_met(**self.kwargs(tie_work_checked=[], ties=[])))

    def test_rules_helper_tolerates_missing_findings(self):
        self.assertEqual(erc._rules({}), [])
        self.assertEqual(erc._rules({"erc_findings": [{"rule": "a"}]}), ["a"])


class LvsVerdictTests(unittest.TestCase):
    def test_match_is_match(self):
        self.assertTrue(lvs.lvs_is_match("match"))
        self.assertEqual(lvs.verdict_heading(True), "## Overall verdict: MATCH")

    def test_non_match_statuses_render_mismatch(self):
        for status in ("mismatch", "error", "MATCH", "", None):
            with self.subTest(status=status):
                self.assertFalse(lvs.lvs_is_match(status))
                self.assertEqual(
                    lvs.verdict_heading(lvs.lvs_is_match(status)),
                    "## Overall verdict: MISMATCH -- not LVS-clean",
                )


class LvsToleranceScopeTests(unittest.TestCase):
    """Issue #461: the compare's 0.1 % parameter tolerance is for the
    grid-sized MiM capacitors only; a tolerated parameter anywhere else
    must be surfaced as a failure of the record."""

    def _entry(self, klass):
        return {"category": "device.parameter_tolerated", "severity": "warning",
                "device": {"layout": "$1", "reference": "R_1", "class": klass}}

    def test_tolerated_capacitor_values_are_in_scope(self):
        report = {"mismatches": [self._entry("sky130_fd_pr__model__cap_mim"),
                                 self._entry("SKY130_FD_PR__MODEL__CAP_MIM_M4")]}
        self.assertEqual(lvs.tolerated_outside_capacitors(report), [])

    def test_tolerated_resistor_or_mos_value_is_out_of_scope(self):
        for klass in ("res_xhigh_po", "nfet", None):
            with self.subTest(klass=klass):
                report = {"mismatches": [self._entry("sky130_fd_pr__model__cap_mim"), self._entry(klass)]}
                stray = lvs.tolerated_outside_capacitors(report)
                self.assertEqual(len(stray), 1)
                self.assertEqual(stray[0]["device"]["class"], klass)

    def test_a_per_class_entry_is_read_too(self):
        report = {"mismatches": [{"category": "device.geometry_not_compared", "device": None, "class": "nfet"}]}
        self.assertEqual(lvs._device_class(report["mismatches"][0]), "nfet")

    def test_other_categories_are_never_flagged(self):
        report = {"mismatches": [{"category": "device.bulk_reconciled", "class": "res_xhigh_po"}]}
        self.assertEqual(lvs.tolerated_outside_capacitors(report), [])


class AreaVerdictTests(unittest.TestCase):
    """The area renderer copies `verdict` verbatim; its own logic is the klt
    bbox cross-check. `_gds_area.verdict_for` is covered by test_gds_area."""

    def measurement(self):
        import _gds_area as ga

        dbu = Decimal("0.001")
        return ga.AreaMeasurement(
            "ldo_core", (0, 0, 1000, 2000), dbu, Decimal("1"), Decimal("2"),
            Decimal("2"), Decimal("0.000002"), Decimal("0.1"), "PASS",
        )

    def test_bbox_within_two_dbu_agrees(self):
        m = self.measurement()
        self.assertTrue(area.bbox_agrees(Decimal("1.002"), Decimal("1.998"), m))

    def test_bbox_width_off_alone_disagrees(self):
        m = self.measurement()
        self.assertFalse(area.bbox_agrees(Decimal("1.003"), Decimal("2"), m))

    def test_bbox_height_off_alone_disagrees(self):
        m = self.measurement()
        self.assertFalse(area.bbox_agrees(Decimal("1"), Decimal("2.003"), m))

    def test_unavailable_crosscheck_asserts_no_agreement(self):
        note = area._crosscheck_note({"status": "unavailable", "detail": "x"})
        self.assertIn("no independent agreement is asserted", note)
        self.assertEqual(area._crosscheck_note({"status": "agrees"}), "")
        self.assertIn("DISAGREES", area._crosscheck_note({"status": "DISAGREES"}))


class AreaCoverageTests(unittest.TestCase):
    """Issue #318: every area record discloses what its footprint does not
    cover -- undrawn capacitors, the official-DRC result for that exact
    layout record, LVS freshness against the measured bytes, and the
    standalone capacitor demonstrator cited separately."""

    GDS = b"routed-gds"
    SHA = hashlib.sha256(GDS).hexdigest()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.reports = self.tmp / "reports"
        self.layout_dir = self.reports / "L1"
        self.layout_dir.mkdir(parents=True)
        self.demo = self.tmp / "demo"
        (self.demo / "D1").mkdir(parents=True)
        (self.demo / "LATEST").write_text("D1\n")
        (self.layout_dir / "ldo_core.gds").write_bytes(self.GDS)
        (self.layout_dir / "ldo_core.placed.gds").write_bytes(b"placed-only-gds")
        (self.layout_dir / "floorplan.json").write_text(json.dumps({
            "mos_count": 2, "res_count": 1, "block_count": 3,
            "undrawn_elements": ["C_A X Y 1p m=1", "C_B X 0 2p m=1"],
            "devices": [
                {"name": "M_SMALL", "kind": "mos", "w_total_um": 10.0, "units": 1, "unit_w_um": 10.0, "l_um": 1},
                {"name": "M_BIG", "kind": "mos", "w_total_um": 400.0, "units": 4, "unit_w_um": 100.0, "l_um": 0.5},
                {"name": "R_X", "kind": "res", "w_total_um": None},
            ],
        }))
        lvs_dir = self.reports / "V1"
        lvs_dir.mkdir()
        (lvs_dir / "lvs.json").write_text(json.dumps({"status": "match", "environment": {"layout_sha256": "b" * 64}}))
        (self.reports / "LATEST-LVS").write_text("V1\n")

    def cov(self):
        return area.coverage_disclosure(
            self.layout_dir, self.SHA, "ldo_core", reports=self.reports,
            cap_demo_reports=self.demo, root=self.tmp,
        )

    def test_undrawn_capacitors_and_inventory_are_read_from_floorplan(self):
        c = self.cov()
        self.assertEqual(c["undrawn_elements"], ["C_A", "C_B"])
        self.assertIn("not evidence that a complete, capacitor-inclusive core", c["statement"])
        self.assertEqual((c["inventory"]["mos_count"], c["inventory"]["res_count"]), (2, 1))
        self.assertEqual(c["inventory"]["widest_mos"]["name"], "M_BIG")
        self.assertEqual(c["inventory"]["widest_mos"]["units"], 4)

    def test_lvs_of_other_bytes_is_stale_even_when_it_matched(self):
        c = self.cov()
        self.assertEqual(c["lvs"]["freshness"], "STALE")
        self.assertIn("**STALE**", area.coverage_markdown(c))

    def test_lvs_of_the_same_bytes_is_fresh(self):
        (self.reports / "V1" / "lvs.json").write_text(
            json.dumps({"status": "match", "environment": {"layout_sha256": "sha256:" + self.SHA}}))
        self.assertEqual(self.cov()["lvs"]["freshness"], "fresh")

    NET = b".subckt ldo_core\n"

    def netlist_lvs(self, ext_gds=None, ext_net=None, extract=True, net_bytes=None, dir_id="L1"):
        """A pre-extracted-netlist LVS record (issue #461)."""
        net_sha = hashlib.sha256(self.NET).hexdigest()
        v = self.reports / "V1"
        (v / "lvs.json").write_text(json.dumps({
            "status": "match", "environment": {"layout_sha256": net_sha},
            "provenance": {"input": {"content_hash": "sha256:" + net_sha, "role": "netlist"}},
        }))
        (v / "ldo_core.extract.spice").write_bytes(self.NET if net_bytes is None else net_bytes)
        (v / "layout-record-id.txt").write_text(dir_id + "\n")
        if extract:
            (v / "extract.json").write_text(json.dumps({
                "netlist_sha256": ext_net or net_sha,
                "provenance": {"input": {"content_hash": "sha256:" + (ext_gds or self.SHA), "role": "layout"}},
            }))

    def test_netlist_lvs_is_fresh_when_the_envelope_names_the_measured_gds(self):
        self.netlist_lvs()
        cov = self.cov()
        self.assertEqual(cov["lvs"]["freshness"], "fresh")
        self.assertEqual(cov["lvs"]["compared_artifact"], "extracted_netlist")
        self.assertIn("covers these exact GDS bytes", area.coverage_markdown(cov))

    def test_netlist_lvs_is_stale_when_the_envelope_names_other_bytes(self):
        self.netlist_lvs(ext_gds="c" * 64)
        self.assertEqual(self.cov()["lvs"]["freshness"], "STALE")

    def test_netlist_lvs_directory_name_alone_never_establishes_coverage(self):
        self.netlist_lvs(ext_gds="c" * 64, dir_id="L1")  # names the measured record, bytes differ
        self.assertEqual(self.cov()["lvs"]["freshness"], "STALE")

    def test_netlist_lvs_without_an_envelope_is_stale(self):
        self.netlist_lvs(extract=False)
        self.assertEqual(self.cov()["lvs"]["freshness"], "STALE")

    def test_netlist_lvs_of_a_swapped_netlist_is_stale(self):
        self.netlist_lvs(net_bytes=b".subckt other\n")
        self.assertEqual(self.cov()["lvs"]["freshness"], "STALE")
        self.netlist_lvs(ext_net="d" * 64)
        self.assertEqual(self.cov()["lvs"]["freshness"], "STALE")

    def test_placed_only_gds_inherits_no_record_coverage(self):
        # The record's own files are all fresh for the routed stream; the
        # placed-only stream in the same directory has none of them.
        self.netlist_lvs()
        (self.layout_dir / "mr-drc.run.json").write_text(json.dumps(
            {"deck_present": True, "klayout_found": True, "exit_code": 0, "input_sha256": self.SHA}))
        placed = hashlib.sha256(b"placed-only-gds").hexdigest()
        c = area.coverage_disclosure(
            self.layout_dir, placed, "ldo_core", reports=self.reports,
            cap_demo_reports=self.demo, root=self.tmp,
        )
        self.assertEqual(c["inventory"]["status"], "unavailable")
        self.assertIsNone(c["undrawn_elements"])
        self.assertEqual(c["official_drc"]["state"], "unavailable")
        self.assertEqual(c["lvs"]["freshness"], "unavailable")
        self.assertIn("could not be read", c["statement"])

    def test_official_deck_run_of_other_bytes_is_not_this_layouts(self):
        (self.layout_dir / "mr-drc.run.json").write_text(json.dumps(
            {"deck_present": True, "klayout_found": True, "exit_code": 0, "input_sha256": "e" * 64}))
        self.assertEqual(self.cov()["official_drc"]["state"], "unavailable")

    def test_drawn_capacitors_are_listed_and_complete_the_footprint(self):
        fp = json.loads((self.layout_dir / "floorplan.json").read_text())
        fp.update({
            "undrawn_elements": [],
            "cap_count": 2,
            "capacitors": {"blocks": [
                {"name": "C_A", "rows": 1, "cols": 1, "unit_side_um": 15.625,
                 "planned_total_f": 1.0003e-12, "target_f": 1e-12},
                {"name": "C_B", "rows": 1, "cols": 1, "unit_side_um": 15.625,
                 "planned_total_f": 2.0006e-12, "target_f": 2e-12},
            ]},
        })
        (self.layout_dir / "floorplan.json").write_text(json.dumps(fp))
        c = self.cov()
        self.assertEqual([b["name"] for b in c["capacitors"]["drawn"]], ["C_A", "C_B"])
        self.assertIn("footprint includes the 2 schematic capacitor(s) (C_A, C_B) as a MiM overlay", c["statement"])
        md = area.coverage_markdown(c)
        self.assertIn("Capacitors drawn as a MiM overlay", md)
        self.assertIn("`C_A` 1x1 x 15.625 um, 1.000300e-12 / 1.000000e-12 F", md)
        self.assertNotIn("Not drawn:", md)

    def test_missing_official_run_is_not_clean(self):
        c = self.cov()
        self.assertEqual(c["official_drc"]["state"], "not run")
        (self.layout_dir / "mr-drc.run.json").write_text(json.dumps(
            {"deck_present": True, "klayout_found": True, "exit_code": 0, "input_sha256": self.SHA}))
        self.assertEqual(self.cov()["official_drc"]["state"], "error")  # no lyrdb: fail closed

    def test_demonstrator_cited_separately_and_not_as_core_evidence(self):
        c = self.cov()
        self.assertFalse(c["capacitor_demonstrator"]["certifies_core"])
        self.assertIn("do not certify this core", area.coverage_markdown(c))

    def test_missing_floorplan_is_never_read_as_complete(self):
        (self.layout_dir / "floorplan.json").unlink()
        c = self.cov()
        self.assertEqual(c["inventory"]["status"], "unavailable")
        self.assertIn("could not be read", c["statement"])


# --- issue #306: cap-rail demonstrator ---------------------------------------


class CapRailVerdictTests(unittest.TestCase):
    CORE = {"area_um2": 76813.0, "area_mm2": 0.076813, "below_limit": True, "margin_fraction": 0.23}
    TOTALS = {"cap_block_um2": 50000.0, "overlay_usable_um2": 60000.0, "side_by_side_area_um2": 120000.0}
    SINGLE = 89000.0

    def verdict(self, core=None, totals=None, single=None, gates_ok=True):
        return cap_rail.feasibility_verdict(
            core or self.CORE, totals or self.TOTALS, self.SINGLE if single is None else single, gates_ok
        )

    def test_all_conjuncts_hold_is_feasible(self):
        v = self.verdict()
        self.assertTrue(v["below_limit"])
        self.assertTrue(v["caps_fit_in_overlay"])
        self.assertTrue(v["feasible_geometrically"])

    def test_core_not_below_limit_is_not_feasible(self):
        v = self.verdict(core={**self.CORE, "below_limit": False})
        self.assertTrue(v["caps_fit_in_overlay"])  # other input preserved
        self.assertFalse(v["feasible_geometrically"])

    def test_caps_not_fitting_overlay_is_not_feasible(self):
        v = self.verdict(totals={**self.TOTALS, "cap_block_um2": 60000.1})
        self.assertTrue(v["below_limit"])
        self.assertFalse(v["caps_fit_in_overlay"])
        self.assertFalse(v["feasible_geometrically"])

    def test_overlay_fit_is_inclusive(self):
        v = self.verdict(totals={**self.TOTALS, "cap_block_um2": 60000.0})
        self.assertTrue(v["caps_fit_in_overlay"])
        self.assertTrue(v["feasible_geometrically"])

    def test_failed_gate_is_not_feasible(self):
        v = self.verdict(gates_ok=False)
        self.assertTrue(v["below_limit"])
        self.assertTrue(v["caps_fit_in_overlay"])
        self.assertFalse(v["feasible_geometrically"])

    def test_counterfactual_fields(self):
        v = self.verdict()
        self.assertEqual(v["limit_um2"], cap_rail.plan.LIMIT_UM2)
        self.assertFalse(v["side_by_side_below_limit"])  # 120000 >= 100000
        self.assertFalse(v["single_mim_level_fits_overlay"])  # 89000 > 60000
        self.assertTrue(self.verdict(single=60000.0)["single_mim_level_fits_overlay"])


class CapRailGateTests(unittest.TestCase):
    def kwargs(self, **over):
        base = dict(
            drc={"status": "clean", "violation_count": 0},
            mr={},
            mr_rules=237,
            lvs={"status": "match"},
            neg_value={"status": "mismatch"},
            neg_net={"status": "mismatch"},
        )
        base.update(over)
        return base

    def test_all_gates_hold(self):
        g = cap_rail.gate_flags(**self.kwargs())
        self.assertEqual(
            g, {"drc_clean": True, "mr_clean": True, "lvs_match": True, "negs_ok": True, "gates_ok": True}
        )

    def test_each_gate_negative_control(self):
        cases = {
            "klt_drc_status": dict(drc={"status": "violations", "violation_count": 0}),
            "klt_drc_count": dict(drc={"status": "clean", "violation_count": 1}),
            "official_markers": dict(mr={"m2.5": 1}),
            "official_no_rules": dict(mr_rules=0),
            "lvs_mismatch": dict(lvs={"status": "mismatch"}),
            "neg_value_matched": dict(neg_value={"status": "match"}),
            "neg_net_matched": dict(neg_net={"status": "error"}),
        }
        for name, over in cases.items():
            with self.subTest(name):
                self.assertFalse(cap_rail.gate_flags(**self.kwargs(**over))["gates_ok"])


# --- issue #306: folded-resistor PVT study control check ----------------------


def _q(device, segments, det_ok, control):
    return {"device": device, "segments": segments, "det_ok": det_ok, "control": control}


class FoldedResControlTests(unittest.TestCase):
    CONTROLS = {"R_BIAS": [16], "R_FB_A": []}

    def test_failing_controls_make_a_valid_study(self):
        quals = [_q("R_BIAS", 4, True, False), _q("R_BIAS", 16, False, True)]
        d = fr_pvt.control_decision(quals, self.CONTROLS)
        self.assertTrue(d.ok)
        self.assertEqual(d.exit_code, 0)
        self.assertEqual(
            d.message,
            "The known nonequivalent control(s) R_BIAS N=16 FAILED the deterministic criterion "
            "as required (study valid).",
        )

    def test_one_passing_control_invalidates_the_study(self):
        quals = [_q("R_BIAS", 4, True, False), _q("R_BIAS", 16, True, True)]
        d = fr_pvt.control_decision(quals, self.CONTROLS)
        self.assertFalse(d.ok)
        self.assertEqual(d.exit_code, 1)
        self.assertTrue(d.message.endswith(" PASSED the deterministic criterion: the study is INVALID."))

    def test_passing_non_control_rows_do_not_invalidate(self):
        quals = [_q("R_BIAS", n, True, False) for n in (2, 4, 8)] + [_q("R_FB_A", 6, True, False)]
        d = fr_pvt.control_decision(quals, self.CONTROLS)
        self.assertTrue(d.ok)
        self.assertEqual(d.exit_code, 0)

    def test_no_rows_is_valid(self):
        self.assertEqual(fr_pvt.control_decision([], self.CONTROLS).exit_code, 0)

    def test_multiple_declared_controls_all_named(self):
        controls = {"R_BIAS": [12, 16], "R_FB_A": [6]}
        quals = [_q("R_BIAS", 12, False, True), _q("R_BIAS", 16, False, True), _q("R_FB_A", 6, False, True)]
        d = fr_pvt.control_decision(quals, controls)
        self.assertTrue(d.ok)
        self.assertIn("control(s) R_BIAS N=12, R_BIAS N=16, R_FB_A N=6 FAILED", d.message)
        # Any single one of them passing invalidates the study.
        for i in range(len(quals)):
            with self.subTest(passing=i):
                flipped = [dict(q, det_ok=(j == i)) for j, q in enumerate(quals)]
                d = fr_pvt.control_decision(flipped, controls)
                self.assertFalse(d.ok)
                self.assertEqual(d.exit_code, 1)
                self.assertIn("the study is INVALID", d.message)


# --- issue #306: folded-resistor qualification renderer -----------------------


class FoldedResQualVerdictTests(unittest.TestCase):
    ROW = {"schematic_device": "R_BIAS", "segments": 4, "joints_included": True,
           "delta_frac": 0.00123, "delta_ohm": 1.5, "tolerance_frac": 0.00246, "verdict": "EQUIVALENT"}

    def test_equivalent_row(self):
        self.assertEqual(fr_qual.displayed_verdict(self.ROW), "EQUIVALENT")
        self.assertEqual(fr_qual.electrical_cells(self.ROW), ("+0.123% (+1.5 ohm)", "0.246%", "EQUIVALENT"))

    def test_non_equivalent_row(self):
        row = dict(self.ROW, delta_frac=-0.01, delta_ohm=-12.0, verdict="NOT EQUIVALENT")
        self.assertEqual(fr_qual.displayed_verdict(row), "NOT EQUIVALENT")
        self.assertEqual(fr_qual.electrical_cells(row), ("-1.000% (-12.0 ohm)", "0.246%", "NOT EQUIVALENT"))

    def test_missing_row_is_na(self):
        self.assertEqual(fr_qual.displayed_verdict(None), "n/a")
        self.assertEqual(fr_qual.electrical_cells(None), ("n/a", "n/a", "n/a"))

    def test_drawn_row_matches_device_segments_and_joints(self):
        summary = {"electrical": {"rows": [dict(self.ROW, joints_included=False), self.ROW]}}
        case = {"schematic_device": "R_BIAS", "segments": 4}
        self.assertIs(fr_qual.drawn_row(summary, case), summary["electrical"]["rows"][1])
        self.assertIsNone(fr_qual.drawn_row(summary, {"schematic_device": "R_BIAS", "segments": 8}))

    def test_render_case_without_electrical_row_shows_na(self):
        summary = json.loads((QUAL_RECORDS[-1] / "summary.json").read_text())
        case = summary["cases"][0]
        summary["electrical"]["rows"] = [
            r for r in summary["electrical"]["rows"]
            if not (r["schematic_device"] == case["schematic_device"] and r["segments"] == case["segments"])
        ]
        line = next(ln for ln in fr_qual.render(summary).splitlines() if ln.startswith(f"| `{case['case']}` |"))
        self.assertTrue(line.endswith("| n/a | n/a | **n/a** |"), line)


class FoldedResQualRegressionTests(unittest.TestCase):
    def test_committed_records_render_byte_identically(self):
        for rec in QUAL_RECORDS:
            with self.subTest(rec.name):
                summary = json.loads((rec / "summary.json").read_text())
                self.assertEqual(fr_qual.render(summary), (rec / "record.md").read_text())

    def test_committed_verdict_column_comes_from_the_helper(self):
        for rec in QUAL_RECORDS:
            summary = json.loads((rec / "summary.json").read_text())
            for cs in summary["cases"]:
                with self.subTest(rec=rec.name, case=cs["case"]):
                    verdict = fr_qual.displayed_verdict(fr_qual.drawn_row(summary, cs))
                    self.assertIn(verdict, ("EQUIVALENT", "NOT EQUIVALENT"))
                    self.assertIn(f"| **{verdict}** |", (rec / "record.md").read_text())


# --- issue #306: trivial-cell record -------------------------------------------


class TrivialCellVerdictTests(unittest.TestCase):
    GOOD = dict(
        drc={"status": "clean"},
        lvs_good={"status": "match"},
        lvs_bad_dev={"status": "mismatch"},
        lvs_bad_topo={"status": "mismatch"},
    )

    def checks(self, **over):
        return trivial.trivial_cell_checks(**{**self.GOOD, **over})

    def test_all_pass(self):
        checks = self.checks()
        self.assertEqual(len(checks), 4)
        self.assertTrue(all(ok for _, ok in checks))
        self.assertTrue(trivial.overall_pass(checks))

    def test_each_conjunct_negative_control(self):
        cases = {
            "DRC on trivial_mos_array is clean": dict(drc={"status": "violations"}),
            "LVS matches the known-good reference": dict(lvs_good={"status": "mismatch"}),
            "LVS negative control (device-parameter corruption) reports mismatch":
                dict(lvs_bad_dev={"status": "match"}),
            "LVS negative control (topology corruption) reports mismatch":
                dict(lvs_bad_topo={"status": "match"}),
        }
        for desc, over in cases.items():
            with self.subTest(desc):
                checks = self.checks(**over)
                self.assertEqual([d for d, ok in checks if not ok], [desc])
                self.assertFalse(trivial.overall_pass(checks))

    def test_missing_status_fails(self):
        self.assertFalse(trivial.overall_pass(self.checks(drc={})))
        self.assertFalse(trivial.overall_pass(self.checks(lvs_bad_topo={})))


class TrivialCellRegressionTests(unittest.TestCase):
    PROV = record_common.Provenance(
        "42bbf2e37d1fa12579f62a2fd3072104a52958a8", "feature/issue-2", True, "klt 0.2.0",
        {"variant": "sky130A", "version": "open_pdks c6d73a35f524070e85faff4a6a9eef49553ebc2b"},
    )

    def run_main(self, out_dir: Path):
        argv = ["render-record.py", "--out-dir", str(out_dir), "--record-id", TRIVIAL_RECORD.name,
                "--repo-root", ".", "--klt", "klt", "--pdk-variant", "sky130A"]
        buf = io.StringIO()
        with mock.patch.object(trivial, "provenance", return_value=self.PROV), \
                mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(buf):
            rc = trivial.main()
        return rc, buf.getvalue()

    def test_committed_record_renders_byte_identically(self):
        rc, out = self.run_main(TRIVIAL_RECORD)
        self.assertEqual(rc, 0)
        self.assertEqual(out, (TRIVIAL_RECORD / "record.md").read_text())

    def test_flipped_negative_control_fails_the_record(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            for f in TRIVIAL_RECORD.glob("*.json"):
                shutil.copy(f, d)
            bad = json.loads((d / "lvs.broken-topology.json").read_text())
            bad["status"] = "match"
            (d / "lvs.broken-topology.json").write_text(json.dumps(bad))
            rc, out = self.run_main(d)
        self.assertEqual(rc, 1)
        self.assertIn("## Overall verdict: FAIL", out)
        self.assertIn("- [ ] LVS negative control (topology corruption) reports mismatch", out)


# --- issue #306: cap-rail regression (committed record replay) -----------------


class CapRailRegressionTests(unittest.TestCase):
    INPUTS = ("plan.json", "drc.json", "mr-drc.lyrdb", "extract.json", "pex.json", "lvs.json",
              "lvs-gds-shape.json", "lvs-neg-value.json", "lvs-neg-net.json", "klt-version.json",
              "klayout-version.txt")

    def replay(self, mutate=None):
        committed = json.loads((CAP_RAIL_RECORD / "summary.json").read_text())
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            for name in self.INPUTS:
                shutil.copy(CAP_RAIL_RECORD / name, d)
            if mutate:
                mutate(d)
            argv = ["render-cap-rail-record.py", "--out-dir", str(d), "--record-id", committed["record_id"],
                    "--schematic-sha", committed["schematic_sha"], "--pin", committed["klt_pin"]]
            buf = io.StringIO()
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(buf):
                rc = cap_rail.main()
            return rc, buf.getvalue(), (d / "summary.json").read_text()

    def test_committed_record_replays_byte_identically(self):
        rc, md, summary = self.replay()
        self.assertEqual(rc, 0)
        self.assertEqual(md, (CAP_RAIL_RECORD / "record.md").read_text())
        self.assertEqual(summary, (CAP_RAIL_RECORD / "summary.json").read_text())

    def test_committed_verdict_from_helper(self):
        pl = json.loads((CAP_RAIL_RECORD / "plan.json").read_text())
        committed = json.loads((CAP_RAIL_RECORD / "summary.json").read_text())
        v = cap_rail.feasibility_verdict(pl["core"], pl["totals"],
                                         committed["single_mim_level_counterfactual"]["block_area_um2"],
                                         committed["gates"]["all_ok"])
        self.assertEqual(json.dumps(v, sort_keys=True), json.dumps(committed["verdict"], sort_keys=True))

    def test_failed_negative_control_flips_verdict_and_exit(self):
        def mutate(d):
            neg = json.loads((d / "lvs-neg-net.json").read_text())
            neg["status"] = "match"
            (d / "lvs-neg-net.json").write_text(json.dumps(neg))

        rc, md, summary = self.replay(mutate)
        self.assertEqual(rc, 1)
        s = json.loads(summary)
        self.assertFalse(s["gates"]["all_ok"])
        self.assertFalse(s["verdict"]["feasible_geometrically"])
        self.assertIn("**Verdict: NOT demonstrated**", md)


# --- issue #306: official-DRC marker-family summary ----------------------------


def _marker(rule, cell, kind="polygon", geometry=None):
    geometry = geometry or f"{kind}: (0,0;1,0;1,1;0,1)"
    return od.Marker(rule, cell, kind, geometry, od._bbox(geometry))


class MarkerFamilySummaryTests(unittest.TestCase):
    def report(self):
        long_geom = "edge-pair: " + ";".join(f"({i},{i})" for i in range(100))
        by_rule = {
            "via.1a_b": [_marker("via.1a_b", "ldo_core") for _ in range(4)]
                        + [_marker("via.1a_b", "mos_array$3", "edge-pair", long_geom)],
            "licon.1": [_marker("licon.1", f"cell{c}") for c in "aabbbcdefgh"],
            "m2.5": [_marker("m2.5", "ldo_core", "box", "box: (0,0;2,2)")],
        }
        total = sum(len(v) for v in by_rule.values())
        return od.Report("ldo_core", 3, total, by_rule), long_geom

    def test_family_order_counts_and_cells(self):
        rep, _ = self.report()
        fams = od.summarize_marker_families(rep, 3)
        self.assertEqual(list(fams), ["licon.1", "m2.5", "via.1a_b"])  # sorted, not insertion order
        self.assertEqual({k: v["count"] for k, v in fams.items()}, {"licon.1": 11, "m2.5": 1, "via.1a_b": 5})
        self.assertEqual(fams["via.1a_b"]["deck_cells"], {"ldo_core": 4, "mos_array$3": 1})
        cells = fams["licon.1"]["deck_cells"]
        self.assertEqual(len(cells), 6)  # bounded to the six most frequent
        self.assertEqual(list(cells.items())[:2], [("cellb", 3), ("cella", 2)])
        self.assertEqual(sum(cells.values()), 3 + 2 + 4)

    def test_samples_are_bounded_and_carry_kind_and_geometry(self):
        rep, long_geom = self.report()
        fams = od.summarize_marker_families(rep, 3)
        self.assertEqual(len(fams["licon.1"]["sample_markers"]), 3)
        self.assertEqual(fams["m2.5"]["sample_markers"],
                         [{"cell": "ldo_core", "kind": "box", "geometry": "box: (0,0;2,2)"}])
        full = od.summarize_marker_families(rep, 10)["via.1a_b"]["sample_markers"]
        self.assertEqual(len(full), 5)
        self.assertEqual(full[-1]["kind"], "edge-pair")
        self.assertEqual(full[-1]["geometry"], long_geom[:200])
        self.assertEqual(len(full[-1]["geometry"]), 200)
        self.assertEqual([len(f["sample_markers"]) for f in od.summarize_marker_families(rep, 0).values()],
                         [0, 0, 0])

    def test_empty_report(self):
        self.assertEqual(od.summarize_marker_families(od.Report("ldo_core", 3, 0, {}), 3), {})

    def test_seam_imports_without_klayout(self):
        code = (
            "import sys\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name == 'klayout' or name.startswith('klayout.'):\n"
            "            raise ImportError('klayout blocked')\n"
            "sys.meta_path.insert(0, Block())\n"
            f"sys.path.insert(0, {str(BIN)!r})\n"
            "import _official_drc as od\n"
            "assert callable(od.summarize_marker_families)\n"
            "assert not any(m == 'klayout' or m.startswith('klayout.') for m in sys.modules)\n"
        )
        proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

class MarkerFamilyRegressionTests(unittest.TestCase):
    """The KLayout census can't run headless, but the marker-family part of the
    committed `official-drc-diagnosis.json` is reproducible from its lyrdb."""

    def test_committed_diagnosis_families_reproduce(self):
        report = od.parse_lyrdb(OFFICIAL_DRC_RECORD / "mr-drc.lyrdb")
        fams = od.summarize_marker_families(report, 3)  # the script's --max-samples default
        committed = json.loads((OFFICIAL_DRC_RECORD / "official-drc-diagnosis.json").read_text())["families"]
        expected = {
            fam: {k: body[k] for k in ("count", "deck_cells", "sample_markers")}
            for fam, body in committed.items() if "count" in body
        }
        self.assertEqual(json.dumps(fams, indent=1), json.dumps(expected, indent=1))


class FoldedResPvtSimCmdTests(unittest.TestCase):
    """Issue #416: the n=4000 matrix needs a capacity wait and a job split."""

    def cmd(self, backend="batch", **kw):
        return fr_pvt.sim_cmd("klt", Path("r.json"), backend, wait_s=600, max_units=1500, **kw)

    def test_batch_submit_waits_and_splits(self):
        c = self.cmd()
        self.assertEqual(c[c.index("--wait-for-capacity") + 1], "600")
        self.assertEqual(c[c.index("--max-units-per-job") + 1], "1500")

    def test_attach_does_not_wait_and_local_gets_no_batch_flags(self):
        self.assertNotIn("--wait-for-capacity", self.cmd(attach="klt-sim-x"))
        local = self.cmd(backend="local")
        self.assertNotIn("--wait-for-capacity", local)
        self.assertNotIn("--max-units-per-job", local)


def _passing_report(cmd):
    """A complete, passing report for the request named in a `klt sim` argv."""
    req = json.loads(Path(cmd[cmd.index("sim") + 1]).read_text())
    values = [{"name": m["name"], "value": 1.0} for m in req["measurements"]]
    draws = fr_pvt.pvt.expected_draws(req) if req.get("monte_carlo") else {}
    corners = [{"corner_id": f"c{i}", "status": "pass", "process": p, "temperature_c": t, "supply_v": dict(v),
                "monte_carlo": None if s is None else {"sample_index": s, **draws[(p, t, v, s)]},
                "measurements": values}
               for i, (p, t, v, s) in enumerate(fr_pvt.pvt.expected_units(req))]
    return {"status": "pass", "corner_count": len(corners), "environment": {}, "corners": corners}


class FoldedResPvtBatchTests(unittest.TestCase):
    @contextlib.contextmanager
    def driver(self, *extra, sim=None, version="klt 0.10.16"):
        """argv, a stand-in PDK and a stubbed `sh` for running the n=4000 matrix
        through main(). No test here may reach a real klt: it would submit to
        the fleet. `sim(cmd)` answers `klt sim`; without it such a call fails."""
        def fake_sh(cmd, **kw):
            if "sim" not in cmd:
                return subprocess.CompletedProcess(cmd, 0, version, "")
            if sim is None:
                raise AssertionError(f"unexpected klt sim call: {cmd}")
            return sim(cmd)

        matrix = LAYOUT / "folded-res-qual" / "pvt" / "matrix-n4000.json"
        pin = json.loads((LAYOUT.parent / "sim" / "pdk.json").read_text())
        with tempfile.TemporaryDirectory() as d:
            variant = Path(d) / "pdk" / pin["variant"]
            (variant / "libs.tech" / "combined" / "continuous").mkdir(parents=True)
            (variant / "SOURCES").write_text(f"open_pdks {pin['open_pdks_commit']}\n")
            (variant / "libs.tech" / "combined" / "sky130.lib.spice").write_text("")
            (variant / "libs.tech" / "combined" / "continuous" / "models_global.spice").write_text("")
            out = Path(d) / "out"
            argv = ["x", "--backend", "batch", "--matrix", str(matrix), "--out-root", str(out),
                    "--pdk-root", str(Path(d) / "pdk"), *extra]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(fr_pvt.fra, "tolerance", return_value={"tolerance_frac": 0.01}), \
                    mock.patch.object(fr_pvt, "sh", side_effect=fake_sh), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                yield out

    def test_split_fits_the_job_ceiling(self):
        for n in (1, 29, fr_pvt.DEFAULT_MAX_UNITS):
            self.assertLessEqual(n * fr_pvt.unit_timeout_s(n) + 120, 3600)
        self.assertEqual(fr_pvt.unit_timeout_s(0), 120)
        # above the serial bound the job states its own wall bound instead
        for n in (fr_pvt.DEFAULT_MAX_UNITS + 1, 1500, fr_pvt.MAX_STATED_BOUND_UNITS):
            self.assertEqual(fr_pvt.unit_timeout_s(n), 120)
            self.assertEqual(fr_pvt.job_batch_block(n), {"job_timeout_s": 3600})
        self.assertEqual(fr_pvt.job_batch_block(fr_pvt.DEFAULT_MAX_UNITS), {})
        for n in (-1, fr_pvt.MAX_STATED_BOUND_UNITS + 1, 4000):
            with self.assertRaises(SystemExit):
                fr_pvt.unit_timeout_s(n)

    def test_default_timeout_has_headroom_over_measured_corners(self):
        slowest_s = 16.555  # mc-ll_mm of record 20261017-031511-76e0ba72
        self.assertGreaterEqual(fr_pvt.unit_timeout_s(fr_pvt.DEFAULT_MAX_UNITS), 3 * slowest_s)

    def test_only_a_per_job_wait_client_counts_as_one(self):
        for line in ("klt 0.10.0", "klt 0.10.16.dev346+g0863f12a16ff", "klt 1.0.0.dev1"):
            self.assertTrue(fr_pvt.waits_per_job(line), line)
        for line in ("klt 0.7.1.dev2457+gdc136150a49e", "klt 0.10.0.dev3+gabc", "klt x", ""):
            self.assertFalse(fr_pvt.waits_per_job(line), line)

    def test_run_wide_budget_client_is_refused_before_any_submit(self):
        # the layout pin would give the second wave no wait at all
        with self.driver(version="klt 0.7.1.dev2457+gdc136150a49e") as out:
            with self.assertRaisesRegex(SystemExit, "gives each job its own"):
                fr_pvt.main()
            self.assertFalse(out.exists())

    def test_errored_corner_with_values_stops_before_monte_carlo(self):
        submits = []

        def fake_sim(cmd):
            submits.append(cmd)
            rep = _passing_report(cmd)
            rep["status"] = rep["corners"][0]["status"] = "error"
            rep["corners"][0]["diagnostics"] = [{"severity": "error", "code": "analysis_aborted"}]
            return subprocess.CompletedProcess(cmd, 4, json.dumps(rep), "")

        with self.driver(sim=fake_sim) as out:
            self.assertEqual(fr_pvt.main(), 1)
            self.assertEqual(len(submits), 1)
            (rec,) = out.iterdir()
            self.assertIn("analysis_aborted", (rec / "det.report.json").read_text())
            summary = json.loads((rec / "summary.json").read_text())
            self.assertEqual(summary["status"], "INVALID")
            self.assertIn("1 units did not pass", summary["blocked_reason"])
            self.assertFalse((out / "LATEST").exists())

    def test_report_for_other_units_is_rejected(self):
        baseline = LAYOUT / "folded-res-qual" / "pvt-reports" / "20261017-031511-76e0ba72"
        det = json.loads((baseline / "det.report.json").read_text())
        det_req = json.loads((baseline / "det.request.json").read_text())
        self.assertEqual(fr_pvt.report_problem(det, det_req), "")
        tt = json.loads(gzip.decompress((baseline / "mc-tt_mm.report.json.gz").read_bytes()))
        requests = {p: json.loads((baseline / f"mc-{p}.request.json").read_text()) for p in ("tt_mm", "ss_mm")}
        self.assertEqual(fr_pvt.report_problem(tt, requests["tt_mm"]), "")
        self.assertIn("600 requested units are absent", fr_pvt.report_problem(tt, requests["ss_mm"]))
        tt["corners"][1] = tt["corners"][0]  # same count, one sample twice
        self.assertIn("1 requested units are absent", fr_pvt.report_problem(tt, requests["tt_mm"]))

    def test_bad_resume_manifest_submits_nothing(self):
        processes = ["tt_mm", "ss_mm", "ff_mm", "ll_mm", "hh_mm"]
        good = {p: f"klt-sim-{p}" for p in processes}
        bad = {
            "missing": {p: v for p, v in good.items() if p != "tt_mm"},
            "duplicate": dict(good, ss_mm=good["tt_mm"]),
            "empty": dict(good, tt_mm=""),
            "extra": dict(good, sf_mm="klt-sim-y"),
        }
        for name, ids in bad.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                (Path(d) / "mc-jobs.json").write_text(json.dumps(ids))
                with self.driver("--resume-from", d) as out:
                    with self.assertRaisesRegex(SystemExit, "one distinct job id"):
                        fr_pvt.main()
                    self.assertFalse(out.exists())

    def test_worker_pdk_is_reported_apart_from_the_submitter_pin(self):
        remote = {"worker_environment": {"pdk": {"stamp_text": "open_pdks aaaa"},
                                         "pdk_stamp_comparison": {"status": "mismatch"}}}
        text = fr_pvt.worker_pdk([remote, remote], "bbbb")
        self.assertEqual(text, "open_pdks aaaa (DIFFERS from pin); klt worker/submitter comparison: mismatch")
        self.assertIn("no worker PDK stamp", fr_pvt.worker_pdk(None, "bbbb"))

    def test_timed_out_det_corner_stops_before_monte_carlo(self):
        submits = []

        def fake_sim(cmd):
            submits.append(cmd)
            req = json.loads(Path(cmd[cmd.index("sim") + 1]).read_text())
            full = [{"name": m["name"], "value": 1.0} for m in req["measurements"]]
            corners = [{"corner_id": f"c{i}", "measurements": full if i else []} for i in range(63)]
            rep = {"status": "error", "corner_count": 63, "environment": {}, "corners": corners}
            return subprocess.CompletedProcess(cmd, 4, json.dumps(rep), "")

        with self.driver(sim=fake_sim) as out:
            self.assertEqual(fr_pvt.main(), 1)
            self.assertEqual(len(submits), 1)
            (rec,) = out.iterdir()
            self.assertTrue((rec / "det.report.json").exists())
            summary = json.loads((rec / "summary.json").read_text())
            self.assertEqual(summary["status"], "INVALID")
            self.assertIn("1 units lack a full measurement set", summary["blocked_reason"])
            self.assertFalse((out / "LATEST").exists())

    def test_jobs_in_flight_are_capped_across_all_requests(self):
        lock = threading.Lock()
        live: list[int] = []
        peaks, submits = [], []

        def fake_sim(cmd):
            cap = int(cmd[cmd.index("--max-concurrent-jobs") + 1])
            with lock:
                submits.append(cmd)
                live.append(cap)
                peaks.append(sum(live))
            time.sleep(0.05)  # long enough for concurrent submissions to overlap
            with lock:
                live.remove(cap)
            rep = {"status": "pass", "corner_count": 0, "environment": {}, "corners": []}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(rep), "")

        with self.driver(sim=fake_sim), \
                mock.patch.object(fr_pvt, "report_problem", return_value=""), \
                mock.patch.object(fr_pvt, "failed_controls", return_value=""), \
                mock.patch.object(fr_pvt.pvt, "corner_values", side_effect=SystemExit("all submitted")):
            with self.assertRaisesRegex(SystemExit, "all submitted"):
                fr_pvt.main()
        self.assertEqual(len(submits), 6)  # det + five MC process shards
        self.assertEqual(max(peaks), 8)
        waits = [int(cmd[cmd.index("--wait-for-capacity") + 1]) for cmd in submits]
        self.assertEqual(waits, [600] * 6)  # the configured wait, per launch

    def test_parallel_mc_shares_the_job_cap_and_resumes_a_lost_request(self):
        lock = threading.Lock()
        live: list[int] = []
        peaks, submits = [], []
        lost = {"severity": "error", "code": "lost_shard", "message": "interrupted"}

        def fake_sim(cmd):
            name = Path(cmd[cmd.index("sim") + 1]).name
            cap = int(cmd[cmd.index("--max-concurrent-jobs") + 1])
            with lock:
                submits.append((name, cap, "--resume" in cmd))
                live.append(cap)
                peaks.append(sum(live))
            time.sleep(0.05)
            with lock:
                live.remove(cap)
            rep = {"status": "pass", "corner_count": 1, "environment": {}, "corners": [{}]}
            if name == "mc-ss_mm.request.json" and "--resume" not in cmd:
                rep["corners"] = [{"diagnostics": [lost]}]
            return subprocess.CompletedProcess(cmd, 0, json.dumps(rep), "")

        with self.driver("--parallel-mc", "--max-concurrent-jobs", "20", "--max-units-per-job", "1500",
                         "--resume-retries", "1", sim=fake_sim) as out, \
                mock.patch.object(fr_pvt, "report_problem", return_value=""), \
                mock.patch.object(fr_pvt, "failed_controls", return_value=""), \
                mock.patch.object(fr_pvt.pvt, "corner_values", side_effect=SystemExit("all submitted")):
            with self.assertRaisesRegex(SystemExit, "all submitted"):
                fr_pvt.main()
            (rec,) = out.iterdir()
            req = json.loads((rec / "mc-tt_mm.request.json").read_text())
        self.assertEqual(req["batch"], {"job_timeout_s": 3600})
        self.assertEqual(submits[0], ("det.request.json", 20, False))  # det alone, first
        self.assertEqual({c for _, c, _ in submits[1:]}, {4})
        self.assertLessEqual(max(peaks), 20)
        self.assertEqual([n for n, _, resumed in submits if resumed], ["mc-ss_mm.request.json"])
        self.assertEqual(len(submits), 7)

    def test_passing_control_stops_before_monte_carlo_and_keeps_latest(self):
        submits = []

        def fake_sim(cmd):
            submits.append(cmd)  # every chain equals the unsplit one, controls included
            return subprocess.CompletedProcess(cmd, 0, json.dumps(_passing_report(cmd)), "")

        with self.driver(sim=fake_sim) as out:
            out.mkdir()
            (out / "LATEST").write_text("previous\n")
            self.assertEqual(fr_pvt.main(), 1)
            self.assertEqual(len(submits), 1)
            (rec,) = [p for p in out.iterdir() if p.is_dir()]
            summary = json.loads((rec / "summary.json").read_text())
            self.assertEqual(summary["status"], "INVALID")
            self.assertIn("PASSED the deterministic criterion", summary["blocked_reason"])
            self.assertEqual((out / "LATEST").read_text(), "previous\n")

    def replay_resume(self, mutate=lambda prior: None):
        """Resume the committed n=200 record through main(), answering each
        attach with its archived report. Returns (exit, record summary,
        requests attached, LATEST written)."""
        baseline = LAYOUT / "folded-res-qual" / "pvt-reports" / "20261017-031511-76e0ba72"
        tol = json.loads((baseline / "summary.json").read_text())["tolerance"]
        attached = []

        def fake_sim(cmd):
            name = Path(cmd[cmd.index("sim") + 1]).name.removesuffix(".request.json")
            self.assertIn("--attach", cmd)
            attached.append(name)
            raw = gzip.decompress((baseline / f"{name}.report.json.gz").read_bytes())
            return subprocess.CompletedProcess(cmd, 0, raw.decode(), "")

        with tempfile.TemporaryDirectory() as d:
            prior = Path(d) / "prior"
            shutil.copytree(baseline, prior)
            mutate(prior)
            with self.driver("--matrix", str(prior / "matrix.json"), "--measure-form", "meas",
                             "--resume-from", str(prior), sim=fake_sim) as out, \
                    mock.patch.object(fr_pvt.fra, "tolerance", side_effect=[tol["R_BIAS"], tol["R_FB_A"]]):
                code = fr_pvt.main()
                (rec,) = [p for p in out.iterdir() if p.is_dir()]
                return code, json.loads((rec / "summary.json").read_text()), attached, (out / "LATEST").exists()

    def test_resume_of_the_committed_record_completes(self):
        code, summary, attached, latest = self.replay_resume()
        self.assertEqual((code, summary["status"], len(attached), latest), (0, "COMPLETE", 5, True))

    def test_resume_under_another_seed_is_refused(self):
        def reseed(prior, names=()):
            m = json.loads((prior / "matrix.json").read_text())
            m["monte_carlo"]["seed"] += 1
            (prior / "matrix.json").write_text(json.dumps(m))
            for path in names:
                req = json.loads((prior / path).read_text())
                req["monte_carlo"]["seed"] += 1
                (prior / path).write_text(json.dumps(req))

        # only the matrix changed: the prior requests give it away, nothing is attached
        with self.assertRaisesRegex(SystemExit, "differs from the request"):
            self.replay_resume(reseed)
        # request files rewritten too: the returned draws still give it away
        names = [f"mc-{p}.request.json" for p in ("tt_mm", "ss_mm", "ff_mm", "ll_mm", "hh_mm")]
        code, summary, attached, latest = self.replay_resume(lambda prior: reseed(prior, names))
        self.assertEqual((code, summary["status"], attached, latest), (1, "INVALID", ["mc-tt_mm"], False))
        self.assertIn("600 units were not drawn with the seeds", summary["blocked_reason"])

    def test_cached_det_report_with_a_renamed_measurement_attaches_nothing(self):
        def rename(prior):
            rep = json.loads((prior / "det.report.json").read_text())
            rep["corners"][0]["measurements"][-1]["name"] = "renamed"
            (prior / "det.report.json").write_text(json.dumps(rep))

        code, summary, attached, latest = self.replay_resume(rename)
        self.assertEqual((code, summary["status"], attached, latest), (1, "INVALID", [], False))
        self.assertIn("undeclared ['renamed']", summary["blocked_reason"])

    def test_split_run_worker_stamps_are_read_from_fleet_entries(self):
        def job(stamp):
            return {"worker_environment": {"pdk": {"stamp_text": stamp},
                                           "pdk_stamp_comparison": {"status": "match"}}}

        # det: one split report; MC: one split report per process
        text = fr_pvt.worker_pdk({"fleet": [job("open_pdks aaaa"), job("open_pdks aaaa")]}, "aaaa")
        self.assertEqual(text, "open_pdks aaaa (matches pin); klt worker/submitter comparison: match")
        text = fr_pvt.worker_pdk([{"fleet": [job("open_pdks aaaa"), None]}, {"fleet": [job("open_pdks cccc")]}], "aaaa")
        for part in ("aaaa (matches pin)", "no worker PDK stamp reported", "cccc (DIFFERS from pin)"):
            self.assertIn(part, text)

    def test_uncapped_job_count_is_rejected(self):
        with self.driver("--max-concurrent-jobs", "0"):
            with self.assertRaises(SystemExit):
                fr_pvt.main()

    def test_refused_shard_in_mixed_report_mints_blocked_record(self):
        lost = {"severity": "error", "code": "lost_shard", "cause_code": "batch_no_capacity", "message": "refused"}
        report = {"status": "error", "corner_count": 2, "environment": {},
                  "corners": [{"diagnostics": []}, {"diagnostics": [lost]}]}
        with self.driver() as out, \
                mock.patch.object(fr_pvt, "run_sim", return_value=(report, "", 1)) as run_sim:
            self.assertEqual(fr_pvt.main(), 2)
            self.assertEqual(run_sim.call_count, 1)  # nothing is submitted after a refusal
            (rec,) = out.iterdir()
            summary = json.loads((rec / "summary.json").read_text())
            self.assertEqual(summary["status"], "BLOCKED")
            self.assertIn("batch_no_capacity", summary["blocked_reason"])
            self.assertIn("`layout/folded-res-qual/pvt/matrix-n4000.json`", (rec / "record.md").read_text())
            self.assertFalse((out / "LATEST").exists())

    LOST = {"severity": "error", "code": "lost_shard", "message": "interrupted"}

    @staticmethod
    def stub_report(*diagnostics, **extra):
        """A two-unit report whose second unit carries `diagnostics`."""
        return {"status": "error" if diagnostics else "pass", "corner_count": 2, "environment": {},
                "corners": [{"status": "pass"}, {"diagnostics": list(diagnostics)}], **extra}

    def test_resume_that_mixes_model_libraries_is_invalid_and_keeps_latest(self):
        baseline = LAYOUT / "folded-res-qual" / "pvt-reports" / "20261017-031511-76e0ba72"
        req = json.loads((baseline / "det.request.json").read_text())
        clean = json.loads((baseline / "det.report.json").read_text())
        by_status = dict(clean, environment={"resume": {"models_lib_reuse": {"status": "mismatch"}}})
        by_code = dict(clean, diagnostics=[{"code": "resume_models_lib_mixed", "message": "two"}])
        for rep in (by_status, by_code):
            self.assertIn("resume_models_lib_mixed", fr_pvt.report_problem(rep, req))

        mixed = self.stub_report(environment={"resume": {"models_lib_reuse": {"status": "mismatch"}}})
        with self.driver("--resume-retries", "3") as out, \
                mock.patch.object(fr_pvt, "run_sim",
                                  side_effect=[(self.stub_report(self.LOST), "", 4), (mixed, "", 0)]) as run_sim:
            out.mkdir()
            (out / "LATEST").write_text("previous\n")
            self.assertEqual(fr_pvt.main(), 1)
            self.assertEqual(run_sim.call_count, 2)  # another resume would reuse the same units
            (rec,) = [p for p in out.iterdir() if p.is_dir()]
            summary = json.loads((rec / "summary.json").read_text())
            self.assertEqual(summary["status"], "INVALID")
            self.assertIn("resume_models_lib_mixed", summary["blocked_reason"])
            self.assertTrue((rec / "det.report.json").exists())
            self.assertEqual((out / "LATEST").read_text(), "previous\n")

    def test_failed_retry_keeps_the_partial_report(self):
        partial = self.stub_report(self.LOST)
        replies = [subprocess.CompletedProcess([], 4, json.dumps(partial), ""),
                   subprocess.CompletedProcess([], 1, json.dumps({"error": {"code": "batch_no_capacity"}}),
                                               "submitted klt-sim-retry")]
        with self.driver("--resume-retries", "1", sim=lambda cmd: replies.pop(0)) as out:
            self.assertEqual(fr_pvt.main(), 2)
            (rec,) = out.iterdir()
            kept = json.loads(gzip.decompress((rec / "det.attempt-1.report.json.gz").read_bytes()))
            self.assertEqual(kept, partial)
            reason = json.loads((rec / "summary.json").read_text())["blocked_reason"]
            for part in ("batch_no_capacity", "klt-sim-retry", "det.attempt-1.report.json.gz"):
                self.assertIn(part, reason)

    def test_every_failed_parallel_request_is_recorded(self):
        def fake_sim(cmd):
            name = Path(cmd[cmd.index("sim") + 1]).name.removesuffix(".request.json")
            if name == "det":
                return subprocess.CompletedProcess(cmd, 0, json.dumps(self.stub_report()), "")
            return subprocess.CompletedProcess(cmd, -15, "", f"submitted klt-sim-{name}")

        with self.driver("--parallel-mc", sim=fake_sim) as out, \
                mock.patch.object(fr_pvt, "report_problem", return_value=""), \
                mock.patch.object(fr_pvt, "failed_controls", return_value=""):
            self.assertEqual(fr_pvt.main(), 2)
            (rec,) = out.iterdir()
            reason = json.loads((rec / "summary.json").read_text())["blocked_reason"]
            for process in ("tt_mm", "ss_mm", "ff_mm", "ll_mm", "hh_mm"):
                self.assertIn(f"klt-sim-mc-{process}", reason)
                self.assertIn(f"klt-sim-mc-{process}", (rec / f"mc-{process}.failure.txt").read_text())

    def test_whole_job_failure_gets_the_configured_resume(self):
        failed = {"severity": "error", "code": "batch_job_failed", "message": "job died"}
        report = {"status": "error", "corner_count": 2, "environment": {},
                  "corners": [{"diagnostics": [failed]}, {"diagnostics": [failed]}]}
        submits = []

        def fake_sim(cmd):
            submits.append("--resume" in cmd)
            return subprocess.CompletedProcess(cmd, 4, json.dumps(report), "")

        with self.driver("--resume-retries", "1", sim=fake_sim) as out:
            self.assertEqual(fr_pvt.main(), 2)
            self.assertEqual(submits, [False, True])
            (rec,) = out.iterdir()
            summary = json.loads((rec / "summary.json").read_text())
            self.assertEqual(summary["status"], "BLOCKED")
            self.assertIn("job died", summary["blocked_reason"])
            self.assertTrue((rec / "det.report.json.gz").exists())

    def test_negative_resume_retries_is_rejected_before_any_record(self):
        with self.driver("--resume-retries", "-1") as out:
            with self.assertRaises(SystemExit):
                fr_pvt.main()
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()

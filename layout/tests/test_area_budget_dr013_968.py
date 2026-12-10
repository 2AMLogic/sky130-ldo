"""Tests for layout/bin/ldo-area-budget-dr013-968.py (issue #968): stdlib only.

The #968 study must be the DR-013 method (#467) with only the candidate
changed: the same #459 inputs, the same full-width strip charge and therefore
the same rectangle and scenarios as the #467 record. What is its own: the
candidate's body (one straight `res_xhigh_po` at W=0.35 L=370, 2.24 x the
DR-013 body in the executed model) and the plain yes/no on the Area row without a fold waiver.
"""
import json
import math
import unittest
from pathlib import Path

from _layout_script_loader import load_script  # noqa: E402

BIN = Path(__file__).resolve().parent.parent / "bin"
dr = load_script("area_budget_dr013", BIN / "ldo-area-budget-dr013.py")
b968 = load_script("area_budget_dr013_968", BIN / "ldo-area-budget-dr013-968.py")


class Issue968Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dr013 = dr.build()
        cls.b = b968.build()

    def test_rectangle_strip_and_scenarios_are_the_dr013_method(self):
        self.assertEqual(self.b["rectangle"], self.dr013["rectangle"])
        self.assertEqual(self.b["scenarios"], self.dr013["scenarios"])
        self.assertEqual(self.b["candidate"]["strip_charged_um2"], self.dr013["candidate"]["strip_charged_um2"])
        self.assertEqual(self.b["candidate"]["strip_height_um"], self.dr013["candidate"]["strip_height_um"])
        self.assertEqual(self.b["sources"], self.dr013["sources"])
        self.assertEqual(self.b["limit_um2"], 0.1e6)

    def test_the_candidate_is_one_straight_body_that_fits(self):
        c = self.b["candidate"]
        self.assertEqual(c["body_width_um"], 371.28)
        self.assertLess(c["body_width_um"], c["core_width_um"])
        self.assertEqual(c["body_width_margin_um"], round(c["core_width_um"] - c["body_width_um"], 2))
        self.assertEqual(c["fold_gates"], self.dr013["candidate"]["fold_gates"])

    def test_body_resistance_follows_the_pinned_xhigh_model(self):
        # rbody0 = rsheet * (l - 0.0592) / (w - 0.056 - 0.0672 * max(0.69 - w, 0)), rsheet 2000 ohm/sq
        self.assertAlmostEqual(b968.body_kohm(0.42, 211.0), 2000.0 * (211.0 - 0.0592) / (0.42 - 0.056 - 0.0672 * 0.27) / 1000.0)
        self.assertAlmostEqual(b968.body_kohm(0.69, 211.0), 2000.0 * (211.0 - 0.0592) / (0.69 - 0.056) / 1000.0)  # no crowding at W >= 0.69
        # the resistor-only probe measured 2731 / 1220 kohm at tt/27C (heads included)
        self.assertAlmostEqual(self.b["candidate"]["body_kohm"], 2728.7, places=1)
        self.assertAlmostEqual(self.b["candidate"]["dr013_body_kohm"], 1219.8, places=1)
        self.assertAlmostEqual(self.b["candidate"]["body_resistance_ratio_to_dr013"], 2.2369, places=4)

    def test_report_answers_the_area_row_without_a_fold_waiver(self):
        text = b968.render(self.b, "r")
        self.assertIn("**`< 0.1 mm^2` without a fold waiver: YES**", text)
        self.assertIn("worst scenario (`caps_overlay_single_2fF_nominal`) is 0.0962 mm^2, 3.8% under the limit", text)
        self.assertIn("one straight body, so no #263 fold gate applies", text)
        self.assertEqual(text.count("| yes |"), 4)
        self.assertIn("**Geometric estimate only** -- no DRC/LVS/PEX on a full core with capacitors", text)
        self.assertIn("python3 layout/bin/ldo-area-budget-dr013-968.py --record-id r", text)

    def test_a_body_wider_than_the_core_is_refused(self):
        old = b968.CAND_L_UM
        try:
            b968.CAND_L_UM = self.b["rectangle"]["width_um"]
            with self.assertRaises(SystemExit):
                b968.build()
        finally:
            b968.CAND_L_UM = old

    def test_the_core_edge_is_the_fit_boundary_for_both_calculators(self):
        at_edge = self.b["rectangle"]["width_um"] - dr.b4.SEG_OVERHEAD_UM
        self.assertEqual(at_edge + dr.b4.SEG_OVERHEAD_UM, self.b["rectangle"]["width_um"])
        over_edge = math.nextafter(at_edge, math.inf)
        for calc in (dr, b968):
            with self.subTest(calculator=calc.__name__):
                old = calc.CAND_L_UM
                try:
                    calc.CAND_L_UM = at_edge
                    b = calc.build()
                    self.assertEqual(b["candidate"]["body_width_um"], b["rectangle"]["width_um"])
                    self.assertEqual(b["rectangle"], self.b["rectangle"])
                    self.assertEqual(b["candidate"]["strip_charged_um2"], self.b["candidate"]["strip_charged_um2"])
                    calc.CAND_L_UM = over_edge
                    with self.assertRaises(SystemExit):
                        calc.build()
                finally:
                    calc.CAND_L_UM = old

    def test_an_existing_record_is_never_rewritten(self):
        import contextlib, io, sys, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "study").mkdir()
            (Path(td) / "study" / "report.md").write_text("evidence")
            with mock.patch.object(b968, "REPO", Path(td)), \
                 mock.patch.object(sys, "argv", ["ldo-area-budget-dr013-968.py", "--record-id", "study", "--out-root", "."]), \
                 contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    b968.main()
            self.assertIn("append-only", str(cm.exception))
            self.assertEqual((Path(td) / "study" / "report.md").read_text(), "evidence")

    def test_main_mints_a_new_record_with_budget_and_report(self):
        import contextlib, io, sys, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(b968, "REPO", Path(td)), \
                 mock.patch.object(sys, "argv", ["ldo-area-budget-dr013-968.py", "--record-id", "study", "--out-root", "."]), \
                 contextlib.redirect_stdout(io.StringIO()):
                b968.main()
            out = Path(td) / "study"
            self.assertEqual((out / "report.md").read_text(), b968.render(b968.build(), "study"))
            self.assertEqual(json.loads((out / "budget.json").read_text())["candidate"]["body_kohm"], 2728.7)


if __name__ == "__main__":
    unittest.main()

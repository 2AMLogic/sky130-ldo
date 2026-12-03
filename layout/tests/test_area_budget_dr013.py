"""Tests for layout/bin/ldo-area-budget-dr013.py (issue #902): stdlib only."""
import unittest
from pathlib import Path
from _layout_script_loader import load_script  # noqa: E402

BIN = Path(__file__).resolve().parent.parent / "bin"
b4 = load_script("area_budget_4cap_for_dr013", BIN / "ldo-area-budget-4cap.py")
dr = load_script("area_budget_dr013", BIN / "ldo-area-budget-dr013.py")


class Dr013Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = b4.build()
        cls.b = dr.build()

    def test_scenarios_equal_baseline(self):
        # Holds while the candidate is charged the baseline's full-width strip.
        self.assertEqual(self.b["scenarios"], self.base["scenarios"])

    def test_strip_and_rectangle_from_baseline(self):
        self.assertEqual(self.b["candidate"]["strip_charged_um2"], self.base["resistors"]["r_bias_n4_strip"]["added_area_um2"])
        self.assertEqual(self.b["rectangle"]["area_um2"], self.base["rectangle"]["with_rbias_n4_strip_um2"])

    def test_wide_candidate_still_fails(self):
        old = dr.CAND_L_UM
        try:
            dr.CAND_L_UM = self.base["rectangle"]["width_um"]
            with self.assertRaises(SystemExit):
                dr.build()
        finally:
            dr.CAND_L_UM = old


if __name__ == "__main__":
    unittest.main()

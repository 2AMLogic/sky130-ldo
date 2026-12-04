"""Issue #921: the thermal batch summary reports a corner's dependent points from
the brackets it already recorded instead of planning both staircases again.
Headless, offline: a finished campaign's points are replayed into a scratch
record with stubbed tool provenance; nothing is submitted. Not evidence of
remote execution."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR / "thermal"))
import batch_thermal_staircase as bts  # noqa: E402
import run_hysteresis as rh  # noqa: E402

CAMPAIGN = SIM_DIR / "thermal" / "hysteresis" / "20261112-095143-16b7450c-qual-15corner-dependent"
CORNER = ("tt", 3.30)
SKIPPED = "bracket missing or errored; cold/en/amplitude points not planned"


def replay(mutate=None):
    """Run the batch driver over a scratch copy of the campaign's points, every
    point already recorded so the scheduler submits nothing; `mutate(points dir)`
    may alter the copy first. Returns (exit code, result document, planner calls,
    corner_brackets calls)."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        shutil.copytree(CAMPAIGN / "points", out / "points")
        if mutate:
            mutate(out / "points")
        args = Namespace(tol=0.3125, grid_top_c=dict(bts.GRID_TOP_C), max_in_flight=4,
                         capacity_retries=2, capacity_wait_s=600)
        pdk = Namespace(variant="sky130A", installed_commit="pinned", root=Path("/pdk"), dir=Path("/pdk/sky130A"),
                        lib_file=Path("/pdk/sky130A/libs.tech/sky130.lib.spice"))
        with mock.patch.object(rh, "klt_binary", return_value="klt"), \
             mock.patch.object(rh, "tool_versions", return_value={}), \
             mock.patch.object(rh.subprocess, "run", side_effect=AssertionError("nothing may be submitted")) as submit, \
             mock.patch.object(bts, "plan", wraps=bts.plan) as plan, \
             mock.patch.object(rh, "corner_brackets", wraps=rh.corner_brackets) as brackets, \
             contextlib.redirect_stdout(io.StringIO()):
            rc = rh.run_batch(args, pdk, {"open_pdks_commit": "pinned"}, {}, CAMPAIGN.name, out, [],
                              rh.parse_corners(""))
        submit.assert_not_called()
        (doc,) = [json.loads(p.read_text()) for p in out.glob("result*.json")]
    return rc, doc, plan.call_count, brackets.call_count


def held_throughout(scen):
    """Scratch-copy mutation: `held` True at every temperature of the TT 3.30 V
    corner's `scen` staircase, so that staircase no longer brackets."""
    def mutate(points_dir):
        out = points_dir.parent
        for k in rh.load_points(out):
            if k[:3] == (*CORNER, scen):
                f = rh.point_path(out, *k)
                rec = json.loads(f.read_text())
                rec["held"] = True
                f.write_text(json.dumps(rec, indent=2) + "\n")
    return mutate


class TestFinishedCampaign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rc, cls.doc, cls.plans, cls.brackets = replay()
        cls.archived = json.loads((CAMPAIGN / "result.json").read_text())

    def test_replay_reproduces_the_archived_corner_summaries(self):
        self.assertEqual((self.rc, self.doc["complete"]), (0, True))
        self.assertEqual(self.doc["n_points"], self.archived["n_points"])
        self.assertEqual(self.doc["corners"], self.archived["corners"])

    def test_summary_reuses_the_recorded_brackets(self):
        """15 corners x 2 staircases: the scheduler plans each staircase once and
        asks corner_brackets once per corner; the summary plans each staircase
        once more for its bracket field and does not call the helper again."""
        self.assertEqual((self.plans, self.brackets), (90, 15))


class TestStaircaseWithoutBracket(unittest.TestCase):
    def assert_skipped(self, scen, key, other, error):
        rc, doc, _, _ = replay(held_throughout(scen))
        self.assertEqual((rc, doc["complete"]), (1, False))
        archived = json.loads((CAMPAIGN / "result.json").read_text())["corners"]
        name = f"{CORNER[0]}_{CORNER[1]:.2f}V"
        c = doc["corners"][name]
        self.assertEqual(c[key], {"error": error})
        self.assertEqual(c[other], archived[name][other])
        self.assertEqual(set(c), {key, other, "dependent_points"})
        self.assertEqual(c["dependent_points"], {"skipped": SKIPPED})
        self.assertEqual({k: v for k, v in doc["corners"].items() if k != name},
                         {k: v for k, v in archived.items() if k != name})

    def test_hot_staircase_held_throughout(self):
        self.assert_skipped("hot", "t_reset_falling_c", "t_trip_rising_c",
                            "hot: held already at the coldest grid point 130 C (bracket start)")

    def test_cold_exc_staircase_held_throughout(self):
        self.assert_skipped("cold_exc", "t_trip_rising_c", "t_reset_falling_c",
                            "cold_exc: predicate never flips above 190 C within the grid")


if __name__ == "__main__":
    unittest.main()

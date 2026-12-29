"""Follow-on R_CZ screen (#1068): deck edits, corner frequencies and grading."""

import json
import tempfile
import unittest
from pathlib import Path

from _sim_script_loader import load_script

BIN = Path(__file__).resolve().parents[1] / "bin"
screen = load_script("rcz_followon_1068", BIN / "rcz-followon-1068.py", register=True)
BODY = screen.ORIGINAL + "\n"


def row(pm, gm=20.0, reason=None):
    return dict(
        cap="4.7u", esr="0", load="0mA", process="tt", temp=27.0,
        pm=pm, gm=gm, reason=reason,
    )


def write_tt(out, meta, pm=30):
    """A fully answered typical stage in which every point has the same margins."""
    (out / "campaign.json").write_text(json.dumps(meta))
    values = [("pm", pm), ("gm", 20.0)]
    values += [(f"op_{load}.vout", 1.8) for load in screen.screen.LOADS]
    resp = {
        "environment": {"remote": {"job_id": "j"}},
        "corners": [
            {
                "process": "tt",
                "temperature_c": 27.0,
                "status": "pass",
                "measurements": [
                    {"name": n, "value": v, "status": "pass"} for n, v in values
                ],
            }
        ],
    }
    for design in screen.DESIGNS:
        for key in screen.required_requests("tt", design):
            (out / "responses" / key).mkdir(parents=True)
            (out / "responses" / key / "klt.stdout").write_text(json.dumps(resp))


class Followon(unittest.TestCase):
    def test_each_candidate_edits_only_the_compensation_resistor(self):
        self.assertEqual(screen.variant(BODY, "baseline"), BODY)
        for name, (series, bypassed, cap) in screen.CANDIDATES.items():
            deck = screen.variant(BODY, name)
            self.assertIn(f"L={series} mult", deck)
            self.assertIn(f"L={bypassed} mult", deck)
            self.assertIn(f"C_BYP RZ_MID EA_OUT {cap}p", deck)
        with self.assertRaises(ValueError):
            screen.variant(BODY.replace("L=52", "L=53"), "c143")

    def test_corner_frequencies_interlace(self):
        for name in screen.CANDIDATES:
            pz = screen.poles_zeros(name)
            low, high = pz["zeros"]
            self.assertLess(low, pz["pole"])
            self.assertLess(pz["pole"], high)

    def test_invalid_rows_are_counted_and_never_graded(self):
        base = [row(30), row(60), row(30, None, "no crossing")]
        cand = [row(60), row(30), row(60)]
        self.assertEqual(screen.counts(base), {"pass": 1, "fail": 1, "invalid": 1})
        pair = screen.compare(base, cand)
        self.assertEqual([len(v) for v in pair.values()], [1, 1, 1])
        self.assertEqual(screen.cell(base[2]), "30.00 / — INVALID")

    def test_disposition(self):
        base, better = [row(30), row(60)], [row(60), row(60)]
        self.assertEqual(screen.disposition(base, better, False), "REVISE")
        self.assertEqual(screen.disposition(base, base, False), "REJECT")
        gone = [row(None, None, "no batch response")] * 2
        self.assertEqual(screen.disposition(base, gone, False), "INCOMPLETE")

    def test_unpaired_points_do_not_decide_disposition(self):
        base = [row(60), row(30, None, "no crossing")]
        cand = [row(60), row(60)]
        self.assertEqual(screen.disposition(base, cand, False), "REJECT")

    def test_missing_or_refused_requests_leave_report_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            meta = {"preflight": {"exit": 0, "job_id": "j"}, "errors": {}}
            write_tt(out, meta)
            verdict = screen.render(out)
            self.assertTrue(verdict["measurement_complete"], verdict["missing_requests"])

            refused = screen.screen.key_for("tt", "c143", *next(screen.screen.grid("tt")))
            op = screen.screen.op_key("tt", "c286")
            meta["errors"][refused] = "batch_no_capacity"
            (out / "campaign.json").write_text(json.dumps(meta))
            (out / "responses" / op / "klt.stdout").unlink()
            verdict = screen.render(out)
            self.assertFalse(verdict["measurement_complete"])
            self.assertEqual(verdict["missing_requests"], [refused, op])
            for cand in verdict["candidates"].values():
                self.assertEqual(cand["disposition"], "INCOMPLETE")

    def test_open_gate_requires_the_next_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_tt(out, {"preflight": {"exit": 0, "job_id": "j"}, "errors": {}}, pm=60)
            verdict = screen.render(out)
            self.assertFalse(verdict["measurement_complete"])
            self.assertIn(screen.screen.op_key("pvt", "c143"), verdict["missing_requests"])

    def test_report_refuses_completeness_without_responses(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "campaign.json").write_text(
                '{"preflight": {"exit": 1}, "errors": {}}'
            )
            verdict = screen.render(out)
            self.assertFalse(verdict["measurement_complete"])
            self.assertEqual(
                {v["disposition"] for v in verdict["candidates"].values()},
                {"INCOMPLETE"},
            )


if __name__ == "__main__":
    unittest.main()

"""Tests for the #370 stage-2 adaptive R_CZ driver helpers (pure python; no fleet, no ngspice)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

SIM_DIR = Path(__file__).resolve().parents[1]
ra = load_script(
    "rcz_adaptive_370", SIM_DIR / "bin" / "rcz-adaptive-370.py", register=True
)

BODY = (
    "XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1\n"
    "XR_FB_A VOUT FB 0 sky130_fd_pr__res_xhigh_po W=0.42 L=180 mult=1 m=1\n"
    ".ends\n"
)
# The loop-gain bench cards every request family rewrites before persisting.
BENCH = (
    "XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1\n"
    "COUT VOUT VESR 0.33u m=1\n"
    "HESR VESRS 0 VESRSENSE 0.01\n"
    "RLOAD VOUT 0 1800 m=1\n"
    ".ends\n"
)


class Edits(unittest.TestCase):
    def test_candidate_splits_rcz_and_adds_switch(self):
        out = ra.edit_candidate(BODY, 11)
        self.assertIn("XR_CZ EA_CZ EA_MID", out)
        self.assertIn("XR_CX EA_MID EA_OUT", out)
        self.assertIn("L=780", out)
        self.assertIn(
            "XM_LLP GSW BIASP VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=11 ", out
        )
        self.assertIn("XR_FB_A VOUT FB 0", out)

    def test_candidates_differ_only_in_reference_length(self):
        a, b = ra.variant(BODY, "candA"), ra.variant(BODY, "candB")
        self.assertEqual(a.replace("L=11 ", "L=2.2 "), b)

    def test_instrumentation_resistor_lengths(self):
        self.assertIn("L=832", "\n".join(ra.probe_lines("rcz16")))
        self.assertIn("L=780", "\n".join(ra.probe_lines("candA")))
        self.assertNotIn("L=780", "\n".join(ra.probe_lines("baseline")))


class Requests(unittest.TestCase):
    """The three request families persist through the shared campaign writer
    (`fc.write_request`, issue #1016) and hand `main()` a `(key, request path)`
    job; each keeps the request form its committed record holds."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name).resolve()
        (self.out / "requests").mkdir()
        self.pdk = {"variant": "sky130A", "ngspice_lib": "model"}

    def families(self):
        return [
            ra.req_ac(
                BENCH, "baseline", ra.AC_LEGS[-1], [("tt", 27.0)], self.out, self.pdk
            ),
            ra.req_op(BENCH, "candA", self.out, self.pdk),
            ra.req_tran(BENCH, "baseline", "r0to1mA", self.out, self.pdk),
        ]

    def test_every_family_persists_through_the_shared_writer(self):
        with mock.patch.object(ra.fc, "write_request", wraps=ra.fc.write_request) as w:
            jobs = self.families()
        self.assertEqual(
            [k for k, _ in jobs],
            ["ac__baseline__4.7u_10m_300uA", "op__candA", "tran__baseline__r0to1mA"],
        )
        self.assertEqual([c.args[1] for c in w.call_args_list], [k for k, _ in jobs])
        self.assertEqual(
            [c.args[3:5] for c in w.call_args_list], [(ra.VSUP, self.pdk)] * 3
        )
        for key, path in jobs:
            self.assertEqual(path, self.out / "requests" / f"{key}.json")
            deck = path.with_suffix(".spice")
            self.assertEqual(
                Path(json.loads(path.read_text())["netlist"]), deck.resolve()
            )
            self.assertIn(f".param vsup={ra.VSUP}\n", deck.read_text())

    def test_ac_keeps_the_shape_form_and_the_others_the_multi_step_form(self):
        """AC pairs `analysis` with `measurements` through `shape=`, after
        `options` / `batch` -- not the single-analysis form, which puts them
        before; op and tran carry `analysis_steps`."""
        for (_key, path), tail in zip(
            self.families(),
            [("analysis", "measurements"), ("analysis_steps",), ("analysis_steps",)],
            strict=True,
        ):
            raw = path.read_bytes()
            req = json.loads(raw)
            self.assertEqual(list(req)[4:], ["options", "batch", *tail])
            self.assertEqual(raw, (json.dumps(req, indent=2) + "\n").encode())

    def test_no_family_forwards_an_option_the_writer_does_not_read(self):
        """`req_tran` used to pass `cout_literal=True` to a writer that never
        read it; each family now forwards exactly its `shape`."""
        with mock.patch.object(ra.fc, "write_request", return_value=Path("x")) as w:
            self.families()
        self.assertEqual([sorted(c.kwargs) for c in w.call_args_list], [["shape"]] * 3)


class Grading(unittest.TestCase):
    def test_r_eff(self):
        v = {"g_rcz0": 1 / 3e5, "g_rcx": 1 / 4.5e6, "gds_sw": 0.0}
        self.assertAlmostEqual(ra.r_eff("candA", v), 4.8e6, delta=1)
        v["gds_sw"] = 1e-4
        self.assertLess(ra.r_eff("candA", v), 3.1e5)
        self.assertIsNone(ra.r_eff("candA", {"g_rcz0": 1e-6}))

    def test_regulating_and_iq(self):
        self.assertFalse(ra.regulating(None))
        self.assertFalse(ra.regulating(1.2))
        self.assertTrue(ra.regulating(1.8004))
        self.assertAlmostEqual(ra.iq_ua(14.5e-6 + 1e-3, 1e-3), 14.5)
        self.assertIsNone(ra.iq_ua(None, 0.0))

    def test_tran_missing_data_never_recovers(self):
        g = ra.grade_tran({"pre": 1.8, "vmin": None, "vmax": 1.8, "vfin": 1.8})
        self.assertFalse(g["valid"] or g["recovered"])

    def test_tran_in_band_and_unsettled(self):
        ok = ra.grade_tran({"pre": 1.8, "vmin": 1.79, "vmax": 1.805, "vfin": 1.8})
        self.assertTrue(ok["recovered"] and ok["rec_us"] == 0.0)
        bad = ra.grade_tran(
            {"pre": 1.8, "vmin": 1.7, "vmax": 1.8, "vfin": 1.75, "tlo": 2e-4}
        )
        self.assertTrue(bad["valid"] and not bad["recovered"])

    def test_tran_recovery_time_from_last_crossing(self):
        g = ra.grade_tran(
            {"pre": 1.8, "vmin": 1.7, "vmax": 1.8, "vfin": 1.8, "tlo": 100e-6 + 50e-6}
        )
        self.assertAlmostEqual(g["rec_us"], 50.0)
        self.assertAlmostEqual(g["peak_v"], 0.1)


if __name__ == "__main__":
    unittest.main()

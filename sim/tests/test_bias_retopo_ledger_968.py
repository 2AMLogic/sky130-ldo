"""Tests for the full-LDO Iq branch ledger driver (issue #968).

The ledger is the `sim/iq` deck with a 0 V sense source in series with one pin
of each branch, sent to the batch fleet. What must hold before anything is
submitted: every sense source lands on the pin and node the ledger expects, with
the polarity that makes `i(v)` the branch current; nothing else in the deck
changes; the request declares only the wanted corners (the cross product minus
`exclude`); and the rendered record reconciles the sensed branches against the
deck's own `-i(vvin)`.

Pure python and offline: the netlist replays read the committed
`sim/bias-retopo/20261101-llhh-478/requests/v3.30-tran1.spice`, the driver
replays stub `fc.netlist` / `fc.preamble` / `fc.submit_all`, so nothing is
netlisted, nothing is submitted, and no PDK or `klt` is needed.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR / "bin"))
import _fleet_campaign as fc  # noqa: E402

led = load_script("bias_retopo_ledger", SIM_DIR / "bin" / "bias-retopo-ledger.py", register=True)
COMMITTED = SIM_DIR / "bias-retopo" / "20261101-llhh-478" / "requests" / "v3.30-tran1.spice"
PDK = json.loads((SIM_DIR / "pdk.json").read_text())
# The committed request minus its three head lines (`.param`, `.option`, `.save all`),
# which `deck()` rebuilds itself.
BODY = "\n".join(COMMITTED.read_text().splitlines()[3:]) + "\n"


def xlines(text: str) -> list[list[str]]:
    return [ln.split(" ")[:5] for ln in text.splitlines() if ln.startswith("X")]


class InsertSense(unittest.TestCase):
    def setUp(self):
        self.out, self.names = led.insert_sense(BODY)

    def test_every_sense_source_is_inside_the_subckt_with_the_expected_polarity(self):
        lines = self.out.splitlines()
        ends = [k for k, ln in enumerate(lines) if ln.strip().lower().startswith(".ends")]
        self.assertEqual(len(ends), 1)
        src = lines[ends[0] - len(led.SENSE):ends[0]]
        self.assertEqual(src[-2:], ["V_S_enn gnd__enn 0 dc 0", "V_S_fb gnd__fb 0 dc 0"])
        self.assertEqual(src[0], "V_S_rbias VIN vin__rbias dc 0")  # node -> device
        self.assertEqual(src[1], "V_S_biasp1 biasp__biasp1 BIASP dc 0")  # device -> node
        self.assertEqual(src[15], "V_S_biasn1 NB nb__biasn1 dc 0")  # NMOS drain: node -> device
        self.assertIn("V_S_in1 ea_d1__in1 EA_D1 dc 0", src)  # PMOS input pair: device -> node
        self.assertEqual(self.names[:2], ["v.xldo.v_s_rbias", "v.xldo.v_s_biasp1"])
        self.assertEqual(len(self.names), len(led.SENSE))
        self.assertEqual(len(set(self.names)), len(led.SENSE))

    def test_only_the_sensed_pins_change(self):
        before, after = xlines(BODY), xlines(self.out)
        self.assertEqual(len(before), len(after))
        changed = 0
        for b, a in zip(before, after):
            if b != a:
                changed += 1
                diff = [i for i, (x, y) in enumerate(zip(b, a)) if x != y]
                self.assertEqual(len(diff), 1)
                name = next(n for i, _, n, _, _ in led.SENSE if i == b[0][1:]).lower()
                self.assertTrue(a[diff[0]].endswith("__" + name))
        self.assertEqual(changed, len(led.SENSE))

    def test_a_moved_pin_is_refused_not_silently_reledgered(self):
        bad = BODY.replace("XM_PASS VOUT EA_OUT VIN VIN", "XM_PASS VOUT_X EA_OUT VIN VIN")
        with self.assertRaises(SystemExit) as cm:
            led.insert_sense(bad)
        self.assertIn("XM_PASS pin 0 is on 'VOUT_X'", str(cm.exception))

    def test_a_missing_instance_is_refused(self):
        with self.assertRaises(SystemExit):
            led.insert_sense(BODY.replace("XM_CLP CL_CMP", "XM_CLPX CL_CMP"))


class Request(unittest.TestCase):
    def test_declares_the_cross_product_and_excludes_the_unwanted_corners(self):
        pts = [("ff", 125.0), ("ll", 125.0), ("tt", 27.0)]
        req = led.request(Path("x.spice"), PDK, pts)
        self.assertEqual(req["corners"], {"process": ["tt", "ff", "ll"], "temperature_c": [27.0, 125.0]})
        self.assertEqual(req["exclude"], [{"process": "ff", "temperature_c": 27.0},
                                          {"process": "ll", "temperature_c": 27.0},
                                          {"process": "tt", "temperature_c": 125.0}])
        self.assertEqual(req["analysis"], {"kind": "tran", "args": "10u 200m uic"})
        self.assertEqual(req["options"]["timeout_s"], 1500)
        self.assertEqual(req["options"]["ngspice_init"], led.spiceinit_lines())
        self.assertEqual(req["batch"], {"capacity_wait_s": 10800})

    def test_the_wanted_corners_are_never_excluded(self):
        pts = [("tt", 27.0), ("fs", 125.0), ("ll", 27.0)]
        req = led.request(Path("x.spice"), PDK, pts)
        kept = {(p, t) for p in req["corners"]["process"] for t in req["corners"]["temperature_c"]}
        kept -= {(e["process"], e["temperature_c"]) for e in req["exclude"]}
        self.assertEqual(kept, set(pts))

    def test_every_sense_source_and_probe_has_one_meas_card(self):
        cards = led.measurements()
        names = [c["name"] for c in cards]
        self.assertEqual(names, [n for _, _, n, _, _ in led.SENSE] + [n for n, _, _ in led.PROBES])
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(cards[0]["spice"], ".meas tran rbias avg i(v.xldo.v_s_rbias) from=199m to=200m")
        self.assertEqual(cards[-4]["spice"], ".meas tran vvin avg i(vvin) from=199m to=200m")
        self.assertTrue(all(c["spice"].startswith(".meas tran ") for c in cards))


class Deck(unittest.TestCase):
    def test_head_is_the_corner_runners_own_and_the_load_line_is_rewritten(self):
        out = led.deck(BODY, 3.3, "50ma")
        lines = out.splitlines()
        self.assertEqual(lines[:3], [".param vsup=3.3", ".option wnflag=1", ".save all"])
        self.assertEqual(lines[3], COMMITTED.read_text().splitlines()[3])  # `** sch_path` onward
        self.assertEqual([ln for ln in lines if ln.startswith("ILOAD")], ["ILOAD VOUT 0 50m"])
        self.assertEqual(led.deck(BODY, 2.97, "noload").splitlines()[0], ".param vsup=2.97")

    def test_two_load_lines_are_refused(self):
        with self.assertRaises(SystemExit):
            led.deck(BODY + "\nILOAD VOUT 0 1m\n", 3.3, "noload")


class GradeAndRender(unittest.TestCase):
    PTS = led.ISSUE_POINTS + led.VIN_SERIES

    def row(self, design, p, t, v, load, scale=1.0, vin=None):
        r = {"design": design, "process": p, "temp_c": t, "vsup": v, "load": load, "key": "k",
             "status": "pass", "job_id": "J", "vout": 1.8, "ven": 0.0, "vvref": 0.0}
        for _, _, n, _, _ in led.SENSE:
            r[n] = 0.0
        r["rbias"] = 1.0e-6 * scale
        r["biasp1"] = 1.1e-6 * scale
        r["tail"] = 1.5e-6 * scale
        r["pass"] = 50.0e-3 + 0.6e-6 if load == "50ma" else 0.6e-6
        r["sense"] = 13.0e-6 if load == "50ma" else 0.0
        r["fb"] = 0.6e-6
        r["vvin"] = vin if vin is not None else -(r["pass"] + 3.6e-6 * scale + (13.0e-6 if load == "50ma" else 0))
        return r

    def test_iq_follows_the_sim_iq_definition(self):
        self.assertAlmostEqual(led.iq_ua(self.row("record", "tt", 27.0, 3.3, "noload")), 4.2)
        self.assertAlmostEqual(led.iq_ua(self.row("record", "tt", 27.0, 3.3, "50ma")), 17.2)
        self.assertIsNone(led.iq_ua({"load": "noload"}))

    def test_a_branch_sensed_twice_is_shown_once_and_the_gap_is_checked(self):
        r = self.row("record", "tt", 27.0, 3.3, "50ma")
        r["biasn2"] = r["biasp1"] + 2e-9
        r["fb"] = 0.6e-6
        r["pass"] = 50e-3 + 0.6e-6
        mirror = next(g for g in led.GROUPS if g[0].startswith("mirror branch"))
        self.assertAlmostEqual(led.group_ua(r, mirror[1]), 1.1)  # not 2.2: one branch, one value
        self.assertAlmostEqual(led.check_ua(r, mirror), -0.002)
        pas = next(g for g in led.GROUPS if g[0].startswith("pass device"))
        self.assertAlmostEqual(led.check_ua(r, pas), 0.0)  # the 50 mA load is removed before the check
        # a branch with no series twin has no check to report
        self.assertIsNone(led.check_ua(r, next(g for g in led.GROUPS if g[0].startswith("soft-start"))))
        r["in2s"] = None
        self.assertIsNone(led.check_ua(r, next(g for g in led.GROUPS if g[0].startswith("error-amplifier"))))

    def test_record_reconciles_the_sensed_branches_against_the_deck_probe(self):
        rows = [self.row(d, p, t, v, load, scale=s, vin=-(4.2e-6 * s + (13.6e-6 if load == "50ma" else 0)))
                for s, d in enumerate(("record", "dr013", "k2h"), start=1)
                for p, t, v in self.PTS for load in led.LOADS]
        text = led.render("r", ["record", "dr013", "k2h"], self.PTS, rows, [])
        self.assertIn("| `-i(vvin)` (the deck's own probe) | 17.800 | 17.800 | 17.800 | 17.800 |", text)
        self.assertIn("| remainder: unsensed VIN paths", text)
        # 0.6 uA of the 4.2 uA at k2h (scale 3) comes from paths the ledger does not sense
        self.assertIn("| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.600 |", text)
        self.assertIn("| check: largest gap between a branch's two sense points (nA) |", text)
        self.assertIn("## What moves with VIN (tt/27C)", text)
        self.assertIn("| branch | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V minus 2.97V |", text)
        self.assertIn("## What moves with the resistor change (50 mA; each candidate minus `record`)", text)
        self.assertIn("Rows returned: 42 of 42; failed submits: 0.", text)
        self.assertIn("--designs record,dr013,k2h", text)

    def test_issue_points_only_drops_the_vin_series_and_says_so(self):
        rows = [self.row("record", p, t, v, load) for p, t, v in led.ISSUE_POINTS for load in led.LOADS]
        text = led.render("r", ["record"], led.ISSUE_POINTS, rows, [])
        self.assertNotIn("What moves with VIN", text)
        self.assertNotIn("What moves with the resistor change", text)
        self.assertNotIn("plus tt/27C", text)
        self.assertIn("--issue-points-only", text)

    def test_errors_and_missing_points_are_reported_not_inferred(self):
        rows = [self.row("record", "ff", 125.0, 3.30, "noload")]
        text = led.render("r", ["record"], self.PTS, rows, [{"key": "record-v3.63-noload", "error": "boom"}])
        self.assertIn("- NOT ESTABLISHED: `record-v3.63-noload` submit failed: 'boom'", text)
        self.assertIn("| reference branch, `R_BIAS` | 1.000 | n/a | n/a | n/a | n/a | n/a | n/a |", text)
        self.assertIn("Rows returned: 1 of 14; failed submits: 1.", text)


class Main(unittest.TestCase):
    def test_dry_run_writes_one_request_per_design_supply_load_and_submits_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "record"
            baseline = Path(td) / "pre-adoption"
            with mock.patch.object(fc, "preamble", return_value=(PDK, "/pdk", {})), \
                 mock.patch.object(fc, "netlist", return_value=BODY) as netlist, \
                 mock.patch.object(led, "historical_worktree", return_value=contextlib.nullcontext(baseline)) as checkout, \
                 mock.patch.object(led, "REPO", Path(td)), \
                 mock.patch.object(sys, "argv", ["bias-retopo-ledger.py", "--record-id", "record",
                                                 "--out-root", ".", "--dry-run"]), \
                 mock.patch.object(fc, "submit_all") as submit, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(led.main(), 0)
            checkout.assert_called_once_with(Path(td))
            netlist.assert_has_calls([
                mock.call("tb_iq", out / "requests", "/pdk", patch=None, repo=baseline),
                mock.call("tb_iq", out / "requests", "/pdk", patch=baseline / led.DR013_PATCH, repo=baseline),
                mock.call("tb_iq", out / "requests", "/pdk", patch=baseline / led.K2H_PATCH, repo=baseline),
            ])
            submit.assert_not_called()
            reqs = sorted((out / "requests").glob("*.json"))
            self.assertEqual(len(reqs), 3 * 3 * 2)
            k2h = json.loads((out / "requests" / "k2h-v3.63-50ma.json").read_text())
            self.assertEqual(k2h["corners"]["process"], ["tt", "fs", "ll"])
            self.assertEqual(len(k2h["exclude"]), 3)
            spice = (out / "requests" / "k2h-v3.63-50ma.spice").read_text()
            self.assertTrue(spice.startswith(".param vsup=3.63\n.option wnflag=1\n.save all\n"))
            self.assertIn("V_S_rbias VIN vin__rbias dc 0", spice)
            self.assertIn("ILOAD VOUT 0 50m", spice)

    def test_unknown_design_is_refused_before_anything_is_written(self):
        with mock.patch.object(sys, "argv", ["x", "--designs", "record,bogus"]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                led.main()

    def test_workers_over_the_host_cap_are_refused_by_the_shared_preamble(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(led, "REPO", Path(td)), \
             mock.patch.object(sys, "argv", ["x", "--record-id", "r", "--out-root", ".", "--workers", "3"]), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                led.main()


if __name__ == "__main__":
    unittest.main()

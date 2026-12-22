"""Tests for the shared batch-fleet campaign core, sim/bin/_fleet_campaign.py
(issues #574 / #1016). Pure python: nothing is netlisted, nothing is submitted."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

SIM_DIR = Path(__file__).resolve().parents[1]
BIN = SIM_DIR / "bin"
sys.path.insert(0, str(BIN))
import _fleet_campaign as fc  # noqa: E402

PDK = {"variant": "sky130A", "ngspice_lib": "libs.tech/combined/sky130.lib.spice"}


def resp(job="job-1", status="pass", corners=2):
    return {
        "status": status,
        "corner_count": corners,
        "environment": {"remote": {"job_id": job}},
        "corners": [
            {
                "process": "tt",
                "temperature_c": 27.0,
                "status": "pass",
                "measurements": [{"name": "pm", "value": 60.0}],
            }
        ],
    }


class SubmitAll(unittest.TestCase):
    """The failed-submit branch is the one that had drifted between the three
    copies, so it is the one pinned here."""

    def _run(self, results, workers=2):
        jobs = [(k, {"leg": k}, Path(f"/nonexistent/{k}.json")) for k in results]
        errors: list = []
        buf = io.StringIO()
        with mock.patch.object(fc, "submit", lambda k, rp, out, env: results[k]):
            with contextlib.redirect_stdout(buf):
                got = list(
                    fc.submit_all(jobs, Path("/nonexistent"), {}, workers, errors)
                )
        return got, errors, buf.getvalue()

    def test_failed_submit_is_recorded_and_never_yielded(self):
        got, errors, printed = self._run(
            {
                "ok": {"key": "ok", "resp": resp()},
                "bad": {"key": "bad", "error": "batch_no_capacity"},
            }
        )
        self.assertEqual([k for k, _m, _r, _j in got], ["ok"])
        self.assertEqual(errors, [{"key": "bad", "error": "batch_no_capacity"}])
        self.assertIn(
            "bad: SUBMIT FAILED (no local fallback): batch_no_capacity", printed
        )
        self.assertNotIn("ok: SUBMIT FAILED", printed)

    def test_error_text_is_truncated_in_the_status_line_only(self):
        got, errors, printed = self._run({"bad": {"key": "bad", "error": "x" * 900}})
        self.assertEqual(got, [])
        self.assertEqual(len(errors[0]["error"]), 900)  # the record keeps it all
        self.assertIn("x" * 300 + "\n", printed)
        self.assertNotIn("x" * 301, printed)

    def test_every_submit_can_fail_without_raising(self):
        got, errors, _ = self._run(
            {k: {"key": k, "error": "refused"} for k in ("a", "b", "c")}
        )
        self.assertEqual(got, [])
        self.assertEqual([e["key"] for e in errors], ["a", "b", "c"])

    def test_yields_in_job_order_with_meta_and_job_id(self):
        got, errors, printed = self._run(
            {
                "a": {"key": "a", "resp": resp("J1")},
                "b": {"key": "b", "resp": resp("J2")},
            }
        )
        self.assertEqual(
            [(k, m["leg"], j) for k, m, _r, j in got],
            [("a", "a", "J1"), ("b", "b", "J2")],
        )
        self.assertEqual(errors, [])
        self.assertIn("a: pass (2 corners) job J1", printed)

    def test_missing_remote_block_yields_a_none_job_id(self):
        r = resp()
        del r["environment"]
        got, _errors, _ = self._run({"a": {"key": "a", "resp": r}})
        self.assertIsNone(got[0][3])


class SubmitErrorEnvelope(unittest.TestCase):
    """A JSON error envelope without a `corners` list is a refused submit, not
    a sim result: `run_klt_sim`'s default `require_corners` must refuse it
    AFTER persisting the raw `klt.stdout`/`klt.stderr`, so `submit()` returns
    `{"key": ..., "error": ...}` and `submit_all()` never formats it (issue
    #728 -- `require_corners=False` used to leak the envelope into the
    progress formatter's `resp['status']` as a KeyError)."""

    ENVELOPE = '{"error": "batch_no_capacity", "detail": "fleet full"}'

    def _envelope_proc(self):
        return subprocess.CompletedProcess(
            args=["klt", "sim"], returncode=1, stdout=self.ENVELOPE, stderr="refused at launch"
        )

    def _patches(self):
        return (
            mock.patch.object(fc, "klt_binary", return_value="/nonexistent/klt"),
            mock.patch.object(subprocess, "run", return_value=self._envelope_proc()),
        )

    def test_submit_refuses_envelope_after_persisting_raw_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            p1, p2 = self._patches()
            with p1, p2:
                r = fc.submit(
                    "case1", Path("/nonexistent/req.json"), out, {"PDK_ROOT": "/pdk"}
                )
            od = out / "responses" / "case1"
            self.assertEqual((od / "klt.stdout").read_text(), self.ENVELOPE)
            self.assertEqual((od / "klt.stderr").read_text(), "refused at launch")
        self.assertEqual(r["key"], "case1")
        self.assertIn("error envelope", r["error"])
        self.assertIn("batch_no_capacity", r["error"])
        self.assertNotIn("resp", r)

    def test_submit_all_records_the_error_and_yields_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            jobs = [("case1", {}, Path("/nonexistent/case1.json"))]
            errors: list = []
            buf = io.StringIO()
            p1, p2 = self._patches()
            with p1, p2, contextlib.redirect_stdout(buf):
                got = list(fc.submit_all(jobs, out, {"PDK_ROOT": "/pdk"}, 2, errors))
            od = out / "responses" / "case1"
            self.assertEqual((od / "klt.stdout").read_text(), self.ENVELOPE)
        self.assertEqual(got, [])
        self.assertEqual([e["key"] for e in errors], ["case1"])
        self.assertIn("batch_no_capacity", errors[0]["error"])
        self.assertIn("case1: SUBMIT FAILED (no local fallback)", buf.getvalue())


class Request(unittest.TestCase):
    def test_default_shape_keeps_analysis_and_measurements_inline(self):
        req = fc.base_request(
            Path("/n/x.spice"),
            PDK,
            [("ss", 125.0), ("tt", -40.0)],
            {"kind": "ac"},
            [{"name": "pm"}],
        )
        self.assertEqual(
            list(req),
            [
                "netlist",
                "engine",
                "models",
                "corners",
                "analysis",
                "measurements",
                "options",
                "batch",
            ],
        )
        # process order follows PROCESS, temperatures sort numerically
        self.assertEqual(
            req["corners"], {"process": ["tt", "ss"], "temperature_c": [-40.0, 125.0]}
        )

    def test_shape_replaces_the_pair_and_lands_after_options(self):
        """The `analysis_steps` callers used to build an `op` request and pop it
        back out; `shape=` replaces that, in the same emitted key order."""
        req = fc.base_request(
            Path("/n/x.spice"),
            PDK,
            [("tt", 27.0)],
            shape={"analysis_steps": [{"name": "op_0"}]},
        )
        self.assertEqual(
            list(req),
            [
                "netlist",
                "engine",
                "models",
                "corners",
                "options",
                "batch",
                "analysis_steps",
            ],
        )
        self.assertNotIn("analysis", req)
        self.assertNotIn("measurements", req)

    def test_order_defaults_to_PROCESS_for_every_existing_caller(self):
        """The three #574 drivers pass no `order=`, so their requests must stay
        byte-identical to the ones their committed records hold (issue #586)."""
        cs = [("fs", 27.0), ("tt", 27.0), ("ss", 27.0)]
        self.assertEqual(
            fc.base_request(Path("/n/x.spice"), PDK, cs, {"kind": "op"}, []),
            fc.base_request(
                Path("/n/x.spice"), PDK, cs, {"kind": "op"}, [], order=fc.PROCESS
            ),
        )

    def test_an_extended_order_tabulates_the_extra_corners_last(self):
        """`bias-retopo-grid.py`'s grid is `PROCESS` plus the resistor-only skew
        corners ll/hh, which `PROCESS.index` cannot order."""
        order = [*fc.PROCESS, "ll", "hh"]
        req = fc.base_request(
            Path("/n/x.spice"),
            PDK,
            [(p, 27.0) for p in ("hh", "ss", "ll", "tt")],
            {"kind": "op"},
            [],
            order=order,
        )
        self.assertEqual(req["corners"]["process"], ["tt", "ss", "ll", "hh"])

    def test_a_process_outside_the_ordering_is_named_not_a_bare_ValueError(self):
        with self.assertRaises(SystemExit) as cm:
            fc.base_request(
                Path("/n/x.spice"), PDK, [("tt", 27.0), ("ll", 27.0)], {"kind": "op"}, []
            )
        self.assertIn("'ll'", str(cm.exception))
        self.assertIn("not in the ordering", str(cm.exception))


class WriteRequest(unittest.TestCase):
    """`write_request()` is the one persistence routine behind the campaign
    drivers' paired `requests/<key>.spice` + `<key>.json` (issue #1016): it had
    five hand-written copies, drifted in argument order, one carrying an option
    it never read. The request bytes are reproducibility evidence, so the
    serialization is pinned exactly."""

    ANALYSIS = {"kind": "ac", "args": "dec 30 1e-2 1e9"}
    MEAS = [
        {
            "name": "pm",
            "unit": "deg",
            "transfer": {
                "num": "v(xldo.fb)",
                "den": "v(xldo.lg_den)",
                "metric": "phase_margin_deg",
            },
        }
    ]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name).resolve() / "record"
        (self.out / "requests").mkdir(parents=True)

    def write(self, key="base__0.33u_10m_1mA", body="R1 a b 1k\n", vsup=3.3, **req_kw):
        return fc.write_request(
            self.out, key, body, vsup, PDK, [("tt", 27.0)], **req_kw
        )

    def test_persists_the_paired_deck_and_request_and_returns_the_request_path(self):
        rp = self.write(vsup=2.97, analysis=self.ANALYSIS, meas=self.MEAS)
        deck = rp.with_suffix(".spice")
        self.assertEqual(rp, self.out / "requests" / "base__0.33u_10m_1mA.json")
        self.assertEqual(
            sorted(p.name for p in rp.parent.iterdir()),
            ["base__0.33u_10m_1mA.json", "base__0.33u_10m_1mA.spice"],
        )
        self.assertEqual(deck.read_bytes(), fc.deck("R1 a b 1k\n", 2.97).encode())
        self.assertEqual(json.loads(rp.read_bytes())["netlist"], str(deck.resolve()))

    def test_request_file_is_two_space_indented_json_with_one_final_newline(self):
        rp = self.write(key="k", analysis={"kind": "op"}, meas=[])
        netlist = json.dumps(str(rp.with_suffix(".spice").resolve()))
        self.assertEqual(
            rp.read_bytes(),
            (
                "{\n"
                f'  "netlist": {netlist},\n'
            '  "engine": "ngspice",\n'
            '  "models": {\n'
            '    "pdk": "sky130A",\n'
            '    "lib": "libs.tech/combined/sky130.lib.spice"\n'
            "  },\n"
            '  "corners": {\n'
            '    "process": [\n'
            '      "tt"\n'
            "    ],\n"
            '    "temperature_c": [\n'
            "      27.0\n"
            "    ]\n"
            "  },\n"
            '  "analysis": {\n'
            '    "kind": "op"\n'
            "  },\n"
            '  "measurements": [],\n'
            '  "options": {\n'
            '    "timeout_s": 300,\n'
            '    "keep_artifacts": true\n'
            "  },\n"
            '  "batch": {\n'
            '    "capacity_wait_s": 10800\n'
            "  }\n"
                "}\n"
            ).encode(),
        )

    def test_each_caller_keeps_its_own_request_form_and_key_order(self):
        """The single-analysis form and the explicit `shape=` form build equal
        dictionaries in a different key order, and the committed records hold
        both: the writer forwards whichever one the caller passes."""
        inline = self.write(key="k", analysis=self.ANALYSIS, meas=self.MEAS).read_text()
        shaped = self.write(
            key="k", shape={"analysis": self.ANALYSIS, "measurements": self.MEAS}
        ).read_text()
        self.assertEqual(
            [list(json.loads(t)) for t in (inline, shaped)],
            [
                [
                    "netlist",
                    "engine",
                    "models",
                    "corners",
                    "analysis",
                    "measurements",
                    "options",
                    "batch",
                ],
                [
                    "netlist",
                    "engine",
                    "models",
                    "corners",
                    "options",
                    "batch",
                    "analysis",
                    "measurements",
                ],
            ],
        )
        self.assertEqual(json.loads(inline), json.loads(shaped))

    def test_a_key_with_a_dot_names_both_files_by_the_whole_key(self):
        """Keys carry capacitor and supply labels (`psrr-1ma-v2.97`,
        `tt__baseline__0.33u_0_0mA`); the former #691 copy derived the request
        name from the deck path's suffix."""
        rp = self.write(key="psrr-1ma-v2.97", analysis=self.ANALYSIS, meas=self.MEAS)
        self.assertEqual(rp.name, "psrr-1ma-v2.97.json")
        self.assertEqual(rp.with_suffix(".spice").name, "psrr-1ma-v2.97.spice")

    def test_the_netlist_entry_is_the_resolved_absolute_deck_path(self):
        """The fleet resolves `netlist` on its own host, so a relative `out`
        must not leak a repo-relative path into the request."""
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.out.parent)
        rp = fc.write_request(
            Path("record"),
            "k",
            "R1 a b 1k\n",
            3.3,
            PDK,
            [("tt", 27.0)],
            analysis={"kind": "op"},
            meas=[],
        )
        self.assertEqual(
            json.loads(rp.read_text())["netlist"],
            str((self.out / "requests" / "k.spice").resolve()),
        )


class GoldenRequestTrees(unittest.TestCase):
    """Each driver's committed `requests/` tree is append-only evidence, so it
    is the golden reference for the shared writer (the #586 golden check, for
    the four drivers that persist through `write_request()`): replaying the
    driver offline against the netlist body embedded in its own decks must
    rebuild every committed file byte-for-byte -- the `netlist` entry aside,
    which names the absolute deck path of the worktree that minted the record.
    """

    PDK = json.loads((SIM_DIR / "pdk.json").read_text())
    BANNER = 3  # the lines `fc.deck()` puts ahead of the body
    PVT = {  # bench -> (record id, a committed deck, carries the loop-gain probe?)
        "psrr": ("20261101-psrr-pvt-467", "psrr-1ma-v3.30.spice", False),
        "loop": ("20261101-loop-pvt-467", "loop-c033-esr10m-50ma-v3.30.spice", True),
    }
    CONFIRM = "20261105-080222-a45f37b-fleet-confirm-365"
    ADAPTIVE = "20261105-125812-89a1200-adaptive-rcz"
    # The shelf record holds the tt stage only; its gate stopped the run there.
    SHELF = "20261221-150121-05f0458-rcz-shelf"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def gold(self, *parts):
        return SIM_DIR.joinpath(*parts, "requests")

    def netlist_body(self, deck: Path, probed: bool) -> str:
        """The body `fc.netlist` returned, recovered from a committed deck: the
        text between the banner and `.end`, less the loop-gain probe the driver
        inserts again."""
        lines = deck.read_text().splitlines(keepends=True)
        self.assertEqual(lines[-1], ".end\n")
        body = "".join(lines[self.BANNER : -1])
        if probed:
            self.assertEqual(body.count(fc.LOOP_GAIN_PROBE + "\n"), 1)
            body = body.replace(fc.LOOP_GAIN_PROBE + "\n", "")
        return body

    def run_driver(self, mod, argv: list[str], body: str, *overrides):
        """`main()` offline: a constant netlist body, nothing submitted."""
        with (
            mock.patch.object(fc, "netlist", lambda *a, **k: body),
            mock.patch.object(fc, "submit_all", lambda *a: iter(())),
            mock.patch.object(sys, "argv", argv),
            contextlib.ExitStack() as stack,
        ):
            for o in overrides:
                stack.enter_context(o)
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            self.assertEqual(mod.main(), 0)

    def assert_rebuilt_byte_for_byte(self, gold: Path, out: Path):
        def raw(p: Path, reqs: Path) -> bytes:
            """The file's bytes; in a JSON request only the encoded `netlist`
            value is normalized, so every other byte is compared as written."""
            data = p.read_bytes()
            if p.suffix == ".json":
                enc = json.dumps(str(reqs)).encode()[1:-1]
                self.assertEqual(data.count(enc), 1, p.name)
                data = data.replace(enc, b"<requests>")
            return data

        gold_reqs = Path(json.loads(next(gold.glob("*.json")).read_bytes())["netlist"]).parent
        new_reqs = (out / "requests").resolve()
        names = sorted(p.name for p in gold.iterdir())
        self.assertEqual(names, sorted(p.name for p in (out / "requests").iterdir()))
        for name in names:
            with self.subTest(file=name):
                self.assertEqual(
                    raw(out / "requests" / name, new_reqs),
                    raw(gold / name, gold_reqs),
                )

    def test_bias_pvt_requests(self):
        pvt = load_script("bias_retopo_pvt", BIN / "bias-retopo-pvt.py", register=True)
        for kind, (rid, deck, probed) in self.PVT.items():
            with self.subTest(kind=kind):
                gold = self.gold("bias-retopo", rid)
                out = self.tmp / kind / "repo"
                self.run_driver(
                    pvt,
                    ["bias-retopo-pvt.py", kind, "--record-id", "gold"],
                    self.netlist_body(gold / deck, probed),
                    mock.patch.object(pvt, "REPO", out),
                    mock.patch.object(
                        pvt,
                        "historical_worktree",
                        side_effect=lambda r: contextlib.nullcontext(r),
                    ),
                )
                self.assert_rebuilt_byte_for_byte(
                    gold, out / "sim" / "bias-retopo" / "gold"
                )

    def test_fleet_confirm_requests(self):
        rc = load_script(
            "rcz_fleet_confirm", BIN / "rcz-fleet-confirm.py", register=True
        )
        gold = self.gold("loop-gain", "diagnostics", self.CONFIRM)
        out = self.tmp / "confirm"
        self.run_driver(
            rc,
            ["rcz-fleet-confirm.py", "--outdir", str(out)],
            self.netlist_body(gold / "baseline__0.33u_10m_0mA.spice", True),
        )
        self.assert_rebuilt_byte_for_byte(gold, out)

    def test_adaptive_requests(self):
        ra = load_script("rcz_adaptive_370", BIN / "rcz-adaptive-370.py", register=True)
        gold = self.gold("loop-gain", "diagnostics", self.ADAPTIVE)
        out = self.tmp / "adaptive"
        self.run_driver(
            ra,
            ["rcz-adaptive-370.py", "--outdir", str(out)],
            self.netlist_body(gold / "ac__baseline__0.33u_10m_10uA.spice", True),
        )
        self.assert_rebuilt_byte_for_byte(gold, out)

    def test_shelf_requests(self):
        screen = load_script("rcz_shelf_691", BIN / "rcz-shelf-691.py", register=True)
        gold = self.gold("loop-gain", "diagnostics", self.SHELF)
        # The op deck is the one request that leaves the netlist's own COUT and
        # HESR in place, so it is where the netlist body survives.
        body = self.netlist_body(gold / "tt__baseline__op.spice", True)
        out = self.tmp / "shelf"
        (out / "requests").mkdir(parents=True)
        for design in screen.DESIGNS:
            screen.ac_requests(out, self.PDK, body, "tt", design)
            screen.op_requests(out, self.PDK, body, "tt", design)
        self.assert_rebuilt_byte_for_byte(gold, out)

    # The production R_CZ card every candidate edit below keys on, plus the
    # loop-gain bench's three cards, inside the LDO subckt.
    LEG_BODY = (
        "XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1\n"
        "COUT VOUT VESR 1u m=1\n"
        "HESR VESRS 0 VESRSENSE 0.01\n"
        "RLOAD VOUT 0 1800 m=1\n"
        ".ends\n"
    )

    def test_every_ac_driver_edits_its_leg_cards_through_the_shared_helper(self):
        """The four AC drivers share one COUT / HESR / RLOAD edit (issue #1022):
        every AC deck comes out of `fc.edit_loop_gain_leg`, with its leg's cap /
        load / ESR on a body that already carries the loop-gain probe and the
        driver's own candidate edit."""
        edit = mock.patch.object(
            fc, "edit_loop_gain_leg", wraps=fc.edit_loop_gain_leg
        )

        def check(e, decks: Path, legs: set, candidate, n_candidate: int):
            calls = e.call_args_list
            self.assertEqual(len(calls), len(list(decks.glob("*.spice"))))
            self.assertEqual({c.args[1:] for c in calls}, legs)
            bodies = [c.args[0] for c in calls]
            self.assertTrue(
                all(fc.LOOP_GAIN_PROBE in b for b in bodies), "probe missing"
            )
            self.assertEqual(sum(candidate(b) for b in bodies), n_candidate)

        pvt = load_script("bias_retopo_pvt", BIN / "bias-retopo-pvt.py", register=True)
        rid, deck, _ = self.PVT["loop"]
        out = self.tmp / "route-pvt" / "repo"
        with edit as e:
            self.run_driver(
                pvt,
                ["bias-retopo-pvt.py", "loop", "--record-id", "gold"],
                self.netlist_body(self.gold("bias-retopo", rid) / deck, True),
                mock.patch.object(pvt, "REPO", out),
                mock.patch.object(
                    pvt,
                    "historical_worktree",
                    side_effect=lambda r: contextlib.nullcontext(r),
                ),
            )
        check(  # the DR-013 candidate is netlisted from a patch, not text-edited
            e,
            out / "sim" / "bias-retopo" / "gold" / "requests",
            {
                (cv, lr, ev)
                for cv in pvt.LOOP_COUT.values()
                for ev in pvt.LOOP_ESR.values()
                for lr in pvt.LOOP_LOAD.values()
            },
            lambda b: False,
            0,
        )

        rc = load_script("rcz_fleet_confirm", BIN / "rcz-fleet-confirm.py", register=True)
        out = self.tmp / "route-confirm"
        with edit as e:
            self.run_driver(
                rc, ["rcz-fleet-confirm.py", "--outdir", str(out)], self.LEG_BODY
            )
        check(
            e,
            out / "requests",
            {(cv, rl, esr) for _cl, cv, esr, _ll, rl, _ in rc.LEGS},
            lambda b: "L=832 " in b,
            len(rc.LEGS),
        )

        ra = load_script("rcz_adaptive_370", BIN / "rcz-adaptive-370.py", register=True)
        out = self.tmp / "route-adaptive"
        with edit as e:
            self.run_driver(
                ra,
                ["rcz-adaptive-370.py", "--outdir", str(out), "--only", "ac"],
                self.LEG_BODY,
            )
        baseline = sum(  # the one design with no candidate edit
            p.name.split("__")[1] == "baseline"
            for p in (out / "requests").glob("*.spice")
        )
        check(
            e,
            out / "requests",
            {(leg[1], leg[4], leg[2]) for leg in ra.AC_LEGS},
            lambda b: "L=832 " in b or "XM_RZSW" in b,
            e.call_count - baseline,
        )

        screen = load_script("rcz_shelf_691", BIN / "rcz-shelf-691.py", register=True)
        out = self.tmp / "route-shelf"
        (out / "requests").mkdir(parents=True)
        with edit as e:
            for design in screen.DESIGNS:
                screen.ac_requests(out, self.PDK, self.LEG_BODY, "tt", design)
        check(
            e,
            out / "requests",
            {
                (cap, screen.LOADS[load], screen.ESRS[esr])
                for cap, esr, load in screen.grid("tt")
            },
            lambda b: "C_BYP" in b,
            len(list(screen.grid("tt"))),
        )

class NetlistEdits(unittest.TestCase):
    BODY = ".subckt inner a b\nR1 a b 1k\n.ends\n.subckt ldo vin vout\nR2 vin vout 1k\n.ends\n"
    BENCH = "COUT VOUT VESR 1u m=1\nHESR VESRS 0 VESRSENSE 0.01\nRLOAD VOUT 0 1800 m=1\n"

    def test_probe_goes_inside_the_last_subckt(self):
        out = fc.insert_loop_gain_probe(self.BODY).splitlines()
        self.assertEqual(out[out.index(fc.LOOP_GAIN_PROBE) + 1], ".ends")
        self.assertEqual(out.index(fc.LOOP_GAIN_PROBE), len(out) - 2)

    def test_sub_line_rewrites_exactly_one_card(self):
        body = "RLOAD VOUT 0 36 m=1\nRLOADX VOUT 0 36 m=1\n"
        self.assertEqual(
            fc.sub_line(body, "RLOAD", "RLOAD VOUT 0 1.8k m=1"),
            "RLOAD VOUT 0 1.8k m=1\nRLOADX VOUT 0 36 m=1\n",
        )

    def test_sub_line_exits_when_the_card_is_missing(self):
        with self.assertRaises(SystemExit):
            fc.sub_line("R1 a b 1k\n", "RLOAD", "RLOAD VOUT 0 36 m=1")

    def test_edit_loop_gain_leg_rewrites_the_three_cards_in_place(self):
        """The one copy of the per-leg COUT / HESR / RLOAD edit the four AC
        drivers shared (issue #1022): each card keeps its position and every
        other line is untouched."""
        body = "COUT VOUT VESR 1u m=1\nX1 a b c d\nHESR VESRS 0 VESRSENSE 0.01\nRLOAD VOUT 0 1800 m=1\n"
        self.assertEqual(
            fc.edit_loop_gain_leg(body, "4.7u", "36", 0.5),
            "COUT VOUT VESR 4.7u m=1\nX1 a b c d\nHESR VESRS 0 VESRSENSE 0.5\nRLOAD VOUT 0 36 m=1\n",
        )

    def test_edit_loop_gain_leg_keeps_the_g_literal_on_esr(self):
        """ESR arrives as a number and leaves as the `:g` literal the committed
        decks hold, however a driver's grid spells it."""
        for esr, literal in ((0.010, "0.01"), (0.0, "0"), (0.5, "0.5"), (0.500, "0.5"), (0, "0")):
            with self.subTest(esr=esr):
                self.assertEqual(
                    fc.edit_loop_gain_leg(self.BENCH, "0.33u", "1e12", esr),
                    "COUT VOUT VESR 0.33u m=1\n"
                    f"HESR VESRS 0 VESRSENSE {literal}\n"
                    "RLOAD VOUT 0 1e12 m=1\n",
                )

    def test_edit_loop_gain_leg_exits_when_a_card_is_missing(self):
        """A bench without one of the three cards is refused, never left with
        the netlist's own value under a leg label that says otherwise."""
        for body in ("COUT a b c\nHESR a b c\n", "COUT a b c\nRLOAD a b c\n"):
            with self.subTest(body=body), self.assertRaises(SystemExit):
                fc.edit_loop_gain_leg(body, "4.7u", "36", 0.5)

    def test_loop_transfer_meas_is_the_four_klt_metrics(self):
        self.assertEqual(
            [(m["name"], m["transfer"]["metric"]) for m in fc.LOOP_TRANSFER_MEAS],
            [
                ("pm", "phase_margin_deg"),
                ("gm", "gain_margin_db"),
                ("fc", "unity_crossing_hz"),
                ("dc", "low_frequency_magnitude"),
            ],
        )


class Preamble(unittest.TestCase):
    def test_worker_cap_is_the_host_rule(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit) as cm:
                fc.preamble(fc.MAX_WORKERS + 1, Path(d) / "new")
            self.assertIn("no more than 2 workers", str(cm.exception))

    def test_refuses_to_overwrite_an_existing_record(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit) as cm:
                fc.preamble(2, Path(d))
            self.assertIn("refusing to overwrite", str(cm.exception))

    def test_resume_may_reuse_an_existing_record_dir(self):
        with tempfile.TemporaryDirectory() as d:
            pdk, pdk_root, env = fc.preamble(2, Path(d), allow_existing=True)
            self.assertEqual(pdk["variant"], "sky130A")
            self.assertEqual(env["PDK_ROOT"], pdk_root)


class Rows(unittest.TestCase):
    def test_corner_base_carries_meta_then_the_shared_fields(self):
        row = fc.corner_base(
            "k1",
            {"design": "candA", "leg": "0.33u/10m/0mA"},
            {"process": "ss", "temperature_c": 125.0, "status": "fail"},
            "J9",
        )
        self.assertEqual(
            row,
            {
                "design": "candA",
                "leg": "0.33u/10m/0mA",
                "key": "k1",
                "process": "ss",
                "temp_c": 125.0,
                "status": "fail",
                "job_id": "J9",
            },
        )
        self.assertEqual(list(row)[:2], ["design", "leg"])


if __name__ == "__main__":
    unittest.main()

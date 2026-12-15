"""Report-identification tests for the full-loop PSRR / stability PVT driver
(issue #928).

The driver's Markdown record hard-coded the default candidate's issue and
resistor, so a record minted with `--patch <another candidate>` introduced the
measured circuit as the DR-013 `R_BIAS` resistor;
`sim/bias-retopo/20261104-ratio-a-492/record.md` documents the two reports that
were hand-corrected for exactly that. The title and `Design:` line now name the
circuit from the patch the netlister received.

The report tests replay archived responses offline. When xschem, klt and
sky130A are available, the ratio-A deck test also runs the real netlister.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

SIM_DIR = Path(__file__).resolve().parents[1]
REPO = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
import _fleet_campaign as fc  # noqa: E402

pvt = load_script(
    "bias_retopo_pvt", SIM_DIR / "bin" / "bias-retopo-pvt.py", register=True
)
RECORDS = SIM_DIR / "bias-retopo"
# Tracked candidate patches, by the repository-relative path a report names.
DR013 = "sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch"
K2H = "sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch"
RATIO_A = "sim/bias-retopo/20261104-ratio-a-492/candidate-ratio-a.patch"
# The default candidate's resistor geometry, and the study it belongs to: what
# the old header attached to every run, whatever patch was netlisted.
DR013_RESISTOR = ("res_xhigh_po", "W=0.42", "L=211")
DR013_STUDY = ("Issue #467", "DR-013")

PSRR_ROW = {
    "key": "psrr-1ma-v2.97",
    "vsup": 2.97,
    "load": "1ma",
    "process": "tt",
    "temp_c": 27.0,
    "status": "pass",
    "job_id": "J1",
    "p1k": -60.0,
    "p100k": -30.0,
}
LOOP_ROW = {
    "key": "loop-c033-esr0-50ma-v2.97",
    "vsup": 2.97,
    "cout": "c033",
    "esr": "esr0",
    "load": "50ma",
    "process": "tt",
    "temp_c": 27.0,
    "status": "pass",
    "job_id": "J1",
    "pm": 50.0,
    "gm": 12.0,
    "fc": 1e5,
    "dc": 1000.0,
}
PTS = [("tt", 27.0, 2.97)]
# bench mode -> (one returned row, the title's bench name)
BENCH = {"psrr": (PSRR_ROW, "PSRR"), "loop": (LOOP_ROW, "Loop-gain stability")}


def report(kind, patch):
    row, _ = BENCH[kind]
    args = argparse.Namespace(kind=kind, record_id="r", design="dr013")
    return pvt.render(args, patch, [dict(row)], [], PTS)


class ReportHeader(unittest.TestCase):
    """`render()` names the circuit from the patch it is handed, in both bench
    modes, and states nothing else about it."""

    def test_an_alternate_patch_is_named_and_the_default_candidate_is_not(self):
        for kind, (_row, title) in BENCH.items():
            with self.subTest(kind=kind):
                out = report(kind, REPO / RATIO_A)
                self.assertEqual(
                    out.splitlines()[0], f"# {title} PVT grid, `{RATIO_A}`: r"
                )
                self.assertIn(f"Design: `{RATIO_A}` (candidate patch applied ", out)
                for stale in DR013_STUDY + DR013_RESISTOR + ("dr013",):
                    self.assertNotIn(stale, out)

    def test_the_default_candidate_is_named_by_its_patch_not_its_resistor(self):
        for kind, (_row, title) in BENCH.items():
            with self.subTest(kind=kind):
                out = report(kind, REPO / DR013)
                self.assertEqual(
                    out.splitlines()[0], f"# {title} PVT grid, `{DR013}`: r"
                )
                self.assertIn(f"Design: `{DR013}` (candidate patch applied ", out)
                for stale in DR013_RESISTOR + ("dr013",):
                    self.assertNotIn(stale, out)

    def test_no_patch_is_the_schematic_of_record(self):
        for kind, (_row, title) in BENCH.items():
            with self.subTest(kind=kind):
                out = report(kind, None)
                self.assertEqual(
                    out.splitlines()[0], f"# {title} PVT grid, schematic of record: r"
                )
                self.assertIn(
                    "Design: schematic of record (no candidate patch applied", out
                )
                self.assertNotIn(".patch", out)
                for stale in DR013_STUDY + DR013_RESISTOR + ("dr013",):
                    self.assertNotIn(stale, out)

    def test_a_patch_outside_the_repo_is_named_by_its_absolute_path(self):
        out = report("psrr", Path("/nonexistent/candidate.patch"))
        self.assertEqual(
            out.splitlines()[0], "# PSRR PVT grid, `/nonexistent/candidate.patch`: r"
        )


class ReplayAgainstTheCommittedRecords(unittest.TestCase):
    """The whole driver, replayed offline against the records it minted.

    `fc.netlist` records the patch it is handed and returns a token body;
    `fc.submit_all` answers every request with responses synthesized from the
    committed `summary.json`. The replay runs with `REPO` pointed at a temporary
    copy of the tracked patch locations, so `--patch` takes the same
    repository-relative form the ratio-a study used.
    """

    RATIO_A_RUNS = {
        "20261104-psrr-ratio-a-492": "psrr",
        "20261104-loop-ratio-a-492": "loop",
    }
    DR013_RUNS = {"20261101-psrr-pvt-467": "psrr", "20261101-loop-pvt-467": "loop"}
    RECORD_RUN = ("20261121-165832-rczL52", "loop")
    BODY = (
        "RLOAD VOUT 0 1.8k m=1\nCOUT VOUT VESR 0.33u m=1\n"
        "HESR VESRS 0 VESRSENSE 0.01\n.ends\n"
    )

    def replay(self, rid, kind, *extra, historical=False):
        """Run `main()` for committed record `rid` in bench `kind`.

        `extra` is the rest of the command line (`--patch ...`, `--design ...`);
        `historical` expects the netlister to use the pinned checkout.
        Returns `(the patch the netlister received, the temporary repo, the
        committed record dir, the replayed record dir)`.
        """
        committed = json.loads((RECORDS / rid / "summary.json").read_text())
        rows_of = {}
        for r in committed["rows"]:
            rows_of.setdefault(r["key"], []).append(r)
        netlisted = []

        def netlist(tb, outdir, pdk_root, patch=None, *, repo):
            netlisted.append((repo, patch))
            return self.BODY

        def submit_all(jobs, out, env, workers, errors):
            for key, meta, req in jobs:
                names = [m["name"] for m in json.loads(req.read_text())["measurements"]]
                rows = rows_of[key]
                yield (
                    key,
                    meta,
                    {
                        "status": "pass",
                        "corner_count": len(rows),
                        "environment": {"remote": {"job_id": rows[0]["job_id"]}},
                        "corners": [
                            {
                                "process": r["process"],
                                "temperature_c": r["temp_c"],
                                "status": r["status"],
                                "measurements": [
                                    {"name": n, "value": r[n]} for n in names if n in r
                                ],
                            }
                            for r in rows
                        ],
                    },
                    rows[0]["job_id"],
                )

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name).resolve()
        baseline = repo / "pre-adoption"
        for rel in (DR013, K2H, RATIO_A):
            (repo / rel).parent.mkdir(parents=True)
            (repo / rel).write_bytes((REPO / rel).read_bytes())
        cwd = Path.cwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, cwd)

        overrides = [
            mock.patch.object(fc, "netlist", netlist),
            mock.patch.object(fc, "submit_all", submit_all),
            mock.patch.object(pvt, "REPO", repo),
            mock.patch.object(
                pvt, "historical_worktree", return_value=contextlib.nullcontext(baseline)
            ),
        ]
        overrides.append(
            mock.patch.object(
                sys, "argv", ["bias-retopo-pvt.py", kind, "--record-id", rid, *extra]
            )
        )
        with contextlib.ExitStack() as stack:
            for o in overrides:
                stack.enter_context(o)
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            rc = pvt.main()
        self.assertEqual(rc, 0)
        self.assertEqual(len(netlisted), 1)
        netlist_repo, netlist_patch = netlisted[0]
        self.assertEqual(netlist_repo, baseline if historical else repo)
        out = repo / "sim" / "bias-retopo" / rid
        return netlist_patch, repo, RECORDS / rid, out

    def assert_only_the_identification_changed(self, out, rec):
        """`summary.json` is byte-identical to the committed one, and so is the
        record from `Points requested:` on -- the grading (a committed record may
        carry hand-appended notes after that text). Returns the new record's
        lines, whose title, attribution sentence and `Design:` line are the
        caller's to check."""
        self.assertEqual(
            (out / "summary.json").read_text(), (rec / "summary.json").read_text()
        )
        got, committed = (
            (out / "record.md").read_text().splitlines(),
            (rec / "record.md").read_text().splitlines(),
        )
        self.assertGreaterEqual(len(committed), len(got))
        self.assertEqual(got[4:], committed[4 : len(got)])
        return got

    def test_the_ratio_a_patch_is_named_not_the_default_candidate(self):
        for rid, kind in self.RATIO_A_RUNS.items():
            with self.subTest(record=rid):
                patch, repo, rec, out = self.replay(
                    rid, kind, "--patch", RATIO_A, historical=True
                )
                self.assertEqual(patch, repo / "pre-adoption" / RATIO_A)
                g = self.assert_only_the_identification_changed(out, rec)
                self.assertEqual(
                    g[0], f"# {BENCH[kind][1]} PVT grid, `{RATIO_A}`: {rid}"
                )
                self.assertTrue(
                    g[3].startswith(f"Design: `{RATIO_A}` (candidate patch applied"),
                    g[3],
                )
                for stale in DR013_STUDY + DR013_RESISTOR + ("dr013",):
                    self.assertNotIn(stale, "\n".join(g))

    def test_patch_override_does_not_carry_over_to_the_next_replay(self):
        # A new patch with the archived basename still targets the current design.
        custom = "candidate-ratio-a.patch"
        patch, repo, _, _ = self.replay(
            "20261104-psrr-ratio-a-492", "psrr", "--patch", custom
        )
        self.assertEqual(patch, repo / custom)
        self.doCleanups()
        self.assertFalse(repo.exists())

        patch, repo, _, _ = self.replay("20261101-psrr-pvt-467", "psrr", historical=True)
        self.assertEqual(patch, repo / "pre-adoption" / DR013)

    def test_the_default_candidate_is_named_by_its_patch(self):
        for rid, kind in self.DR013_RUNS.items():
            with self.subTest(record=rid):
                patch, repo, rec, out = self.replay(rid, kind, historical=True)
                self.assertEqual(patch, repo / "pre-adoption" / DR013)
                g = self.assert_only_the_identification_changed(out, rec)
                self.assertEqual(g[0], f"# {BENCH[kind][1]} PVT grid, `{DR013}`: {rid}")
                self.assertTrue(
                    g[3].startswith(f"Design: `{DR013}` (candidate patch applied"), g[3]
                )
                for stale in DR013_RESISTOR + ("dr013",):
                    self.assertNotIn(stale, "\n".join(g))

    def test_the_k2h_reproduction_uses_the_historical_patch_in_both_modes(self):
        for kind in BENCH:
            with self.subTest(kind=kind):
                rid = f"20261207-{kind}-k2h-968"
                patch, repo, rec, out = self.replay(rid, kind, "--patch", K2H, historical=True)
                self.assertEqual(patch, repo / "pre-adoption" / K2H)
                self.assertEqual((out / "summary.json").read_bytes(), (rec / "summary.json").read_bytes())
                self.assertIn(f"Design: `{K2H}`", (out / "record.md").read_text())

    def test_an_unpatched_run_is_the_schematic_of_record_even_with_a_patch(self):
        rid, kind = self.RECORD_RUN
        for extra in (
            ("--design", "record"),
            ("--design", "record", "--patch", RATIO_A),
        ):
            with self.subTest(argv=extra):
                patch, _repo, rec, out = self.replay(rid, kind, *extra)
                self.assertIsNone(patch)  # `--design record` nets no patch at all
                g = self.assert_only_the_identification_changed(out, rec)
                title = f"# {BENCH[kind][1]} PVT grid, schematic of record: {rid}"
                self.assertEqual(g[0], title)
                self.assertTrue(
                    g[3].startswith("Design: schematic of record (no candidate patch"),
                    g[3],
                )
                self.assertNotIn(".patch", "\n".join(g))
                for stale in DR013_STUDY + DR013_RESISTOR + ("dr013",):
                    self.assertNotIn(stale, "\n".join(g))

    def test_the_attribution_sentence_carries_no_issue_or_decision_record(self):
        for rid, kind in self.RATIO_A_RUNS.items():
            with self.subTest(record=rid):
                _patch, _repo, rec, out = self.replay(
                    rid, kind, "--patch", RATIO_A, historical=True
                )
                committed = (rec / "record.md").read_text().splitlines()
                g = (out / "record.md").read_text().splitlines()
                self.assertEqual(
                    g[2],
                    "Executed through " + committed[2].split("Executed through ", 1)[1],
                )


class RatioADecks(unittest.TestCase):
    def test_documented_replays_netlist_the_ratio_a_devices(self):
        pdk_root = Path(os.environ.get("PDK_ROOT") or Path.home() / ".ciel")
        if os.environ.get("KLT_NETLIST_BACKEND") == "batch":
            self.skipTest("requires local netlisting")
        if not (
            shutil.which("klt")
            and shutil.which("xschem")
            and (pdk_root / "sky130A/libs.tech/xschem/xschemrc").is_file()
        ):
            self.skipTest("requires klt, xschem and the sky130A PDK")

        with tempfile.TemporaryDirectory(dir=RECORDS) as tmp:
            for kind, expected in (("psrr", 2), ("loop", 18)):
                with self.subTest(kind=kind):
                    record = Path(tmp) / kind
                    argv = [
                        "bias-retopo-pvt.py", kind,
                        "--patch", str(REPO / RATIO_A),
                        "--record-id", str(record.relative_to(RECORDS)),
                        "--corners", "tt:27:3.30",
                    ]
                    with (
                        mock.patch.object(sys, "argv", argv),
                        mock.patch.object(fc, "submit_all", return_value=()),
                    ):
                        self.assertEqual(pvt.main(), 0)
                    decks = list((record / "requests").glob("*.spice"))
                    self.assertEqual(len(decks), expected)
                    for deck in decks:
                        body = deck.read_text().replace("\n+", " ")
                        self.assertRegex(
                            body,
                            r"(?m)^XR_BIAS .* sky130_fd_pr__res_high_po W=0\.42 L=750 mult=1(?: |$)",
                            deck.name,
                        )
                        self.assertRegex(
                            body, r"(?m)^XM_BIASN2 .* W=2 .* mult=1(?: |$)",
                            deck.name,
                        )


class PsrrGrading(unittest.TestCase):
    """`render()` reads PSRR column headings and strict pass/fail bounds from
    `PSRR_MEAS` (issue #937)."""

    @staticmethod
    def _psrr_table(row):
        args = argparse.Namespace(kind="psrr", record_id="r", design="dr013")
        text = pvt.render(args, REPO / DR013, [row], [], PTS)
        lines = text.splitlines()
        all_points = lines.index("## All points")
        header = lines[all_points + 2]
        data = lines[all_points + 4]
        return header, [cell.strip() for cell in data.strip("|").split("|")]

    def test_boundaries_and_missing_values_for_both_columns(self):
        cases = [
            # (p1k_raw, p100k_raw, expected_1k_text, grade_1k, expected_100k_text, grade_100k)
            (-49.99, -25.0, "49.99", "FAIL", "25.00", "PASS"),
            (-50.0, -25.0, "50.00", "FAIL", "25.00", "PASS"),
            (-50.01, -25.0, "50.01", "PASS", "25.00", "PASS"),
            (-60.0, -19.99, "60.00", "PASS", "19.99", "FAIL"),
            (-60.0, -20.0, "60.00", "PASS", "20.00", "FAIL"),
            (-60.0, -20.01, "60.00", "PASS", "20.01", "PASS"),
            (None, -25.0, "n/a", "FAIL", "25.00", "PASS"),
            (-60.0, None, "60.00", "PASS", "n/a", "FAIL"),
            (None, None, "n/a", "FAIL", "n/a", "FAIL"),
            (60.0, 25.0, "-60.00", "FAIL", "-25.00", "FAIL"),
        ]
        for p1k, p100k, t1k, g1k, t100k, g100k in cases:
            with self.subTest(p1k=p1k, p100k=p100k):
                row = {**PSRR_ROW, "p1k": p1k, "p100k": p100k}
                header, cells = self._psrr_table(row)
                self.assertEqual(
                    header,
                    "| load | VIN | process | T(C) | PSRR 1k (dB) | >50 | PSRR 100k (dB) | >20 |",
                )
                self.assertEqual(cells[4:], [t1k, g1k, t100k, g100k])

        for missing_key in ("p1k", "p100k"):
            with self.subTest(absent_key=missing_key):
                row = {k: v for k, v in PSRR_ROW.items() if k != missing_key}
                _, cells = self._psrr_table(row)
                if missing_key == "p1k":
                    self.assertEqual(cells[4:], ["n/a", "FAIL", "30.00", "PASS"])
                else:
                    self.assertEqual(cells[4:], ["60.00", "PASS", "n/a", "FAIL"])

    def test_headings_and_grades_follow_overridden_psrr_minima(self):
        row_60_25 = {**PSRR_ROW, "p1k": -60.0, "p100k": -25.0}
        header, cells = self._psrr_table(row_60_25)
        self.assertEqual(
            header,
            "| load | VIN | process | T(C) | PSRR 1k (dB) | >50 | PSRR 100k (dB) | >20 |",
        )
        self.assertEqual(cells[4:], ["60.00", "PASS", "25.00", "PASS"])

        raised = [("p1k", 1e3, 70.0), ("p100k", 1e5, 30.0)]
        with mock.patch.object(pvt, "PSRR_MEAS", raised):
            header, cells = self._psrr_table(row_60_25)
            self.assertEqual(
                header,
                "| load | VIN | process | T(C) | PSRR 1k (dB) | >70 | PSRR 100k (dB) | >30 |",
            )
            self.assertEqual(cells[4:], ["60.00", "FAIL", "25.00", "FAIL"])

            _, eq_cells = self._psrr_table({**PSRR_ROW, "p1k": -70.0, "p100k": -30.0})
            self.assertEqual(eq_cells[4:], ["70.00", "FAIL", "30.00", "FAIL"])

            _, above_cells = self._psrr_table(
                {**PSRR_ROW, "p1k": -70.01, "p100k": -30.01}
            )
            self.assertEqual(above_cells[4:], ["70.01", "PASS", "30.01", "PASS"])

    def test_reordered_and_fractional_psrr_minima_preserve_frequency_order(self):
        reordered = [("p100k", 1e5, 21.5), ("p1k", 1e3, 52.5)]
        with mock.patch.object(pvt, "PSRR_MEAS", reordered):
            header, cells = self._psrr_table({**PSRR_ROW, "p1k": -52.5, "p100k": -21.6})
            self.assertEqual(
                header,
                "| load | VIN | process | T(C) | PSRR 1k (dB) | >52.5 | PSRR 100k (dB) | >21.5 |",
            )
            self.assertEqual(cells[4:], ["52.50", "FAIL", "21.60", "PASS"])


if __name__ == "__main__":
    unittest.main()

"""Item 5 envelopes (issue #449) must agree with the rollup they wrap.

Needs nothing but python3: on a host with `klt` + store access a store-held
record's currency check fetches its twin from the broker; without them the
store-backed citation chain is verified structurally instead (no fetch), so a
missing binary is never a silent skip.
 Checks that signoff/make_item5_envelope.py's
committed output is current and that each envelope's verdict equals the
verdict measurements/characterization.md gives the record it wraps -- a wrap
must never grade a row differently from the evidence it copies. Which record
stands for each bench is itself read from that rollup (issue #962); the
CitationSelection cases below pin that reading against synthetic tables.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "signoff"))
import make_item5_envelope as m  # noqa: E402

# characterization.md verdict -> envelope status. A PVT-subset FAIL is still fail.
_ROW_BENCH = {
    "Dropout @ 50 mA": "dropout-vs-load", "Line regulation": "line-regulation",
    "Load regulation (0–50 mA)": "load-regulation", "Load transient": "load-transient",
    "PSRR": "psrr-dc", "Iq (excl. load current)": "iq", "Current limit": "current-limit",
    "Startup / soft-start": "startup", "Enable / shutdown": "enable-shutdown",
    "Thermal": "thermal", "Stability": "loop-gain",
}


def _rollup() -> dict[str, tuple[str, str]]:
    out = {}
    for line in (ROOT / "measurements" / "characterization.md").read_text().splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) >= 4 and cells[0] in _ROW_BENCH:
            # `/records/<id>.md` (harness record) or `/<bench>/hysteresis/<id>/` (directory record)
            rec = re.search(r"/records/([\w-]+)\.md|/hysteresis/([\w-]+)/", cells[3])
            status = {"FAIL": "fail", "PARTIAL": "pass_partial", "PASS": "pass"}
            verdict = re.search(r"\*\*(\w+)\*\*", cells[2]).group(1)
            if cells[0] == "Current limit":
                # This envelope grades the electrical clause of the compound row.
                verdict = re.search(r"electrical clamp \*\*(PASS|FAIL)\*\*", cells[2]).group(1)
            elif cells[0] == "Thermal":
                # This envelope wraps the comparator floors across the matrix.
                verdict = re.search(r"comparator bounds \*\*(\w+)\*\*", cells[2]).group(1)
            out[_ROW_BENCH[cells[0]]] = (rec.group(1) or rec.group(2), status[verdict])
    return out


# Synthetic per-spec-row tables in the generator's shape, so the CitationSelection
# cases are built from structure rather than from whichever record ids happen
# to be committed today (issue #962).
_RIDS = {bench: f"20260101-000000-{i:08x}" for i, bench in enumerate(_ROW_BENCH.values(), 1)}
_RIDS["thermal"] += "-qual-15corner"
_EXPECTED = [(bench, _RIDS[bench]) for bench in _ROW_BENCH.values()]


def _cite(bench: str, rid: str, *, directory: bool = False) -> str:
    link = f"../sim/{bench}/hysteresis/{rid}/" if directory else f"../sim/{bench}/records/{rid}.md"
    return f"[`{rid}`]({link})"


def _row(param: str, cell: str) -> str:
    return f"| {param} | < target | **PASS** | {cell} | fresh | fresh |"


def _rows(overrides: dict[str, str] | None = None) -> list[str]:
    """A table row per supported bench (Thermal as the directory link the
    generator emits), preceded by the Output row the report carries but the
    wrapper does not wrap. `overrides` replaces a bench's Evidence cell."""
    overrides = overrides or {}
    rows = [_row("Output", _cite("mc-output-accuracy", "20260101-000000-000000ff"))]
    for param, bench in _ROW_BENCH.items():
        cell = overrides.get(bench) or _cite(bench, _RIDS[bench], directory=(bench == "thermal"))
        rows.append(_row(param, cell))
    return rows


def _report(rows: list[str]) -> str:
    """A rollup text in the generator's section layout. Besides the table it
    repeats an iq citation in an Evidence-detail bullet and names the Iq row in
    the layout table: neither may be read as a citation."""
    return "\n".join([
        "# LDO characterization report (against the ratified spec)", "",
        "## Per-spec-row characterization", "",
        "| Parameter | Ratified target | Verdict (vs ratified target) | Evidence | Inputs | Freshness |",
        "|---|---|---|---|---|---|",
        *rows, "",
        "### Evidence detail", "",
        f"- **Iq (excl. load current)**: **FAIL** (vs the ratified spec row) — `sim/iq` record "
        f"{_cite('iq', _RIDS['iq'])}, 40/45 corner(s) PASS.",
        "",
        m._report.LAYOUT_SECTION_HEADING, "",
        "| Check | Verdict (record's own) | Record | Freshness |",
        "|---|---|---|---|",
        "| Iq (excl. load current) | **PASS** | [`20260101-000000-000000ee`](../layout/ldo-core/reports/20260101-000000-000000ee/record.md) | fresh |",
        "",
    ])


class Item5Envelopes(unittest.TestCase):
    def test_committed_envelopes_are_current(self):
        if shutil.which("klt") is None:
            # Headless CI (no klt, no store access): records committed on
            # disk still get the full byte-exact rebuild, and the store-held
            # records get their manifest digest chain verified instead of a
            # fetch -- real coverage of the store-backed citation path, not a
            # skip (issue #503 pattern).
            problems = m.offline_check()
            self.assertEqual(problems, [], "\n".join(problems))
            return
        for bench, rid in m.cited_records():
            path = m.output_path(bench, rid)
            self.assertTrue(path.is_file(), path)
            self.assertEqual(path.read_text(), m.envelope_text(bench, rid), path.name)

    def test_records_and_verdicts_match_characterization(self):
        rollup = _rollup()
        self.assertEqual(set(rollup), set(_ROW_BENCH.values()))
        for bench, rid in m.cited_records():
            char_rid, verdict = rollup[bench]
            self.assertEqual(rid, char_rid, bench)
            env = json.loads(m.output_path(bench, rid).read_text())
            self.assertEqual(env["status"], verdict, bench)

    def test_tagged_measurements_carry_ratified_bounds(self):
        # The ratified row's own fields must match exactly; a record may add
        # its own extra guards (iq's `min: 0`, kept verbatim by the wrapper).
        for bench, rid in m.cited_records():
            env = json.loads(m.output_path(bench, rid).read_text())
            for meas in env["measurements"]:
                if "spec_row" in meas:
                    name = meas["name"]
                    if bench == "thermal":
                        name = m.COMPARATOR_METRICS[name]
                    row, bound = m.RATIFIED[bench][name]
                    if bench == "thermal":
                        row = "thermal-comparator"  # floors grade the comparator clause only
                    self.assertEqual(meas["spec_row"], row)
                    lim = meas["limits"] or {}
                    for k, v in bound.items():
                        self.assertEqual(lim.get(k), v, f"{bench}/{meas['name']}:{k}")

    def test_thermal_envelope_names_comparator_edges(self):
        names = {"ts_cmp_trip_lower_c", "ts_cmp_hysteresis_lower_c"}
        for rid in (m._report.THERMAL_HYSTERESIS_RECORD, "20261105-202028-97cd9a9e-qual-15corner"):
            with self.subTest(record=rid):
                env = m.build_envelope("thermal", rid)
                for entry in [env, *env["corners"]]:
                    self.assertEqual({metric["name"] for metric in entry["measurements"]}, names)
                self.assertEqual({x["spec_row"] for x in env["measurements"]}, {"thermal-comparator"})

    def test_every_saved_thermal_staircase_credits_only_the_comparator_clause(self):
        records = sorted((ROOT / "sim/thermal/hysteresis").glob("*/result.json"))
        self.assertTrue(records)
        for path in records:
            rid = path.parent.name
            with self.subTest(record=rid):
                try:
                    env = m.build_envelope("thermal", rid)
                except (m.WrapError, KeyError):
                    continue  # a record the wrapper cannot read mints no envelope
                self.assertEqual({x["spec_row"] for x in env["measurements"]}, {"thermal-comparator"})

    def test_item8_carries_both_thermal_grades_from_the_rollup(self):
        report = (ROOT / "measurements/characterization.md").read_text()
        thermal = next(line for line in report.splitlines() if line.startswith("| Thermal |"))
        verdict = thermal.split("|")[3].strip().replace("**", "")
        envelope = json.loads((ROOT / "signoff/evidence/characterization.generic.json").read_text())
        for summary in (envelope["summary"], (ROOT / "signoff/README.md").read_text()):
            self.assertIn(verdict, summary)

    def test_current_limit_grade_only_credits_the_electrical_clause(self):
        # check.sh compares this report with a fresh run of the pinned grader.
        report = json.loads((ROOT / "signoff/records/t1-tier-report.json").read_text())
        item = next(item for item in report["items"] if item["id"] == 5)
        met = {
            row
            for citation in item["citations_graded"] if citation["status"] == "met"
            for row in citation["rows"]
        }
        # #1069: the cited record fails on solver diagnostics at 6 of 45
        # corners, so neither mapped row is credited; the mapping is unchanged.
        cited = [c for c in item["citations_graded"] if "current-limit-electrical" in c["rows"]]
        self.assertEqual([set(c["rows"]) for c in cited], [{"current-limit-electrical", "output"}])
        self.assertEqual([c["status"] for c in cited], ["unmet"])
        self.assertNotIn("current-limit-electrical", met)
        self.assertNotIn("output", met)
        self.assertNotIn("current-limit", met)
        gaps = {gap["id"] for gap in item["detail"]["declared_gaps"]}
        self.assertIn("current-limit", gaps)

    def test_thermal_comparator_floors_never_credit_the_full_thermal_row(self):
        env = m.build_envelope("thermal", m._report.THERMAL_HYSTERESIS_RECORD)
        self.assertEqual({x["spec_row"] for x in env["measurements"]}, {"thermal-comparator"})
        report = json.loads((ROOT / "signoff/records/t1-tier-report.json").read_text())
        item = next(item for item in report["items"] if item["id"] == 5)
        met = {row for c in item["citations_graded"] if c["status"] == "met" for row in c["rows"]}
        self.assertNotIn("thermal", met)
        gaps = {gap["id"] for gap in item["detail"]["declared_gaps"]}
        self.assertIn("thermal", gaps)

    def test_shutdown_citation_uses_the_record_graded_in_the_rollup(self):
        report = json.loads((ROOT / "signoff/records/t1-tier-report.json").read_text())
        item5 = next(item for item in report["items"] if item["id"] == 5)
        record_id, verdict = _rollup()["enable-shutdown"]
        self.assertNotEqual(record_id, "20260825-111526-933dfdd")
        cited = [entry for entry in item5["citations_graded"] if "enable-shutdown" in entry["rows"]]
        self.assertEqual(len(cited), 1)
        expected = m.output_path("enable-shutdown", record_id).relative_to(ROOT).as_posix()
        self.assertEqual(cited[0]["citation"], expected)
        self.assertEqual(cited[0]["status"], "met" if verdict == "pass" else "unmet")

    def test_every_citation_has_its_own_manifest_pin(self):
        man = json.loads((ROOT / "signoff" / "block-manifest.json").read_text())
        pins = json.loads((ROOT / "signoff" / "artifact-pins.json").read_text())["pins"]
        cited = {c["file"]: c["content_hash"] for c in man["evidence"]["5"]}
        self.assertEqual(set(cited), {m.output_path(b, r).relative_to(ROOT).as_posix() for b, r in m.cited_records()})
        for f, h in cited.items():
            self.assertTrue(
                any(p["item"] == "5" and p["cited_envelope"] == f and p["sha256"] == h and p["manifest_pinned"] for p in pins), f)

    def test_subset_record_is_never_a_full_pass(self):
        env = json.loads(m.output_path("dropout-vs-load", "20261011-092557-7a4e0cc").read_text())
        self.assertTrue(env["source_record"]["matrix_is_subset"])
        self.assertNotEqual(env["status"], "pass")

    def test_iq_envelope_cites_the_full_matrix_record(self):
        # Operator ruling on issue #503 (r27, option a): the Iq row's evidence
        # is the full 45-corner PVT matrix record, never a PVT subset. Reads
        # the committed envelope, so it needs nothing but python3.
        rid = dict(m.cited_records())["iq"]
        env = json.loads(m.output_path("iq", rid).read_text())
        self.assertEqual(env["status"], "fail")
        self.assertEqual(env["corner_count"], 45)
        self.assertFalse(env["source_record"]["matrix_is_subset"])
        self.assertEqual(env["coverage"]["skipped"], [])

    def test_limit_disagreeing_with_ratified_bound_is_refused(self):
        orig = m.RATIFIED["iq"]["iq_no_load_ua"]
        m.RATIFIED["iq"]["iq_no_load_ua"] = ("iq", {"max": 29})
        try:
            with self.assertRaises(m.WrapError):
                m.build_envelope("iq", "20260910-034648-6c0436d")
        finally:
            m.RATIFIED["iq"]["iq_no_load_ua"] = orig


class CitationSelection(unittest.TestCase):
    """The (bench, record) pairs are read from the rollup's per-spec-row table
    at every entry point (issue #962) -- there is no hand-kept list to fall out
    of step with it. Each case must select exactly the cited records or refuse
    with WrapError, which every entry point turns into "nothing written"."""

    IQ = "Iq (excl. load current)"

    def _refused(self, text: str, *fragments: str) -> None:
        with self.assertRaises(m.WrapError) as caught:
            m.parse_citations(text)
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))

    def test_one_citation_per_supported_bench_in_row_order(self):
        self.assertEqual(m.parse_citations(_report(_rows())), _EXPECTED)

    def test_row_the_wrapper_does_not_wrap_is_passed_over(self):
        # Output's Monte Carlo record stays the report's (item 8): never
        # selected here, and not a missing citation either.
        self.assertEqual([b for b, _ in m.parse_citations(_report(_rows()))], [b for b, _ in _EXPECTED])

    def test_only_the_per_spec_row_table_is_read(self):
        # _report() repeats an iq citation in an Evidence-detail bullet and
        # names the Iq row in the layout table; with the table's own row gone
        # iq is still refused, so neither was taken as its citation.
        rows = [r for r in _rows() if not r.startswith(f"| {self.IQ} |")]
        self._refused(_report(rows), "no table row cites a record for iq")

    def _check_entry_points_refuse(self, report: str, problem: str) -> None:
        for args in ([], ["--check"], ["--check", "--offline"]):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / "sim").symlink_to(ROOT / "sim", target_is_directory=True)
                rollup = root / m.CHARACTERIZATION_REL
                rollup.parent.mkdir()
                rollup.write_text(report)
                out = root / "signoff" / "evidence"
                with (
                    mock.patch.object(m, "REPO_ROOT", root),
                    mock.patch.object(m, "OUT_DIR", out),
                    mock.patch.object(m, "fetch_entry_bytes", side_effect=AssertionError("fetched from the store")),
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()) as err,
                ):
                    self.assertEqual(m.main(args), 1)
                self.assertFalse(out.exists())
                self.assertIn(problem, err.getvalue())

    def test_detail_table_cannot_supply_a_missing_row(self):
        report = (ROOT / m.CHARACTERIZATION_REL).read_text()
        row = next(line for line in report.splitlines() if line.startswith(f"| {self.IQ} |"))
        header = next(line for line in report.splitlines() if line.startswith("| Parameter |"))
        detail_table = f"### Evidence detail\n\n{header}\n|---|---|---|---|---|---|\n{row}\n"
        moved = report.replace(row + "\n", "").replace("### Evidence detail", detail_table)
        self._check_entry_points_refuse(moved, "no table row cites a record for iq")

    def test_evidence_header_must_label_the_citation_column(self):
        report = (ROOT / m.CHARACTERIZATION_REL).read_text()
        for headers in ("| Previous evidence | Evidence |", "| Evidence | Evidence |"):
            with self.subTest(headers=headers):
                mislabeled = report.replace("| Evidence | Inputs |", headers, 1)
                self._check_entry_points_refuse(mislabeled, "expected exactly one Evidence header in column 4")

    def test_swapped_source_kind_is_refused(self):
        report = (ROOT / m.CHARACTERIZATION_REL).read_text()
        for bench in ("iq", "thermal"):
            with self.subTest(bench=bench):
                rid, _ = _rollup()[bench]
                original = _cite(bench, rid, directory=(bench == "thermal"))
                swapped = _cite(bench, rid, directory=(bench != "thermal"))
                self._check_entry_points_refuse(report.replace(original, swapped, 1), f"expected a citation of sim/{bench}/")

    def test_cited_source_must_exist(self):
        report = (ROOT / m.CHARACTERIZATION_REL).read_text()
        for bench in ("iq", "thermal"):
            with self.subTest(bench=bench):
                rid, _ = _rollup()[bench]
                original = _cite(bench, rid, directory=(bench == "thermal"))
                missing = _cite(bench, "missing-record", directory=(bench == "thermal"))
                self._check_entry_points_refuse(report.replace(original, missing, 1), f"missing cited source sim/{bench}/")

    def test_markdown_only_source_is_refused_before_writing(self):
        report = (ROOT / m.CHARACTERIZATION_REL).read_text()
        rid = "20261121-042335-db9f161a-i706-paired"
        dropout_row = next(line for line in report.splitlines() if line.startswith("| Dropout @ 50 mA |"))
        for bench in ("iq", "current-limit"):
            with self.subTest(bench=bench):
                original = _cite(bench, _rollup()[bench][0])
                row = next(line for line in report.splitlines() if line.startswith("|") and original in line)
                orphan_row = row.replace(original, _cite(bench, rid))
                reordered = report.replace(row + "\n", "").replace(dropout_row, f"{dropout_row}\n{orphan_row}")
                self._check_entry_points_refuse(
                    reordered, f"sim/{bench}/records/{rid}.json: no local JSON twin or store manifest entry"
                )

    def test_check_modes_use_the_cited_kind_when_record_ids_overlap(self):
        bench = "dropout-vs-load"
        rid, _ = _rollup()[bench]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rollup = root / m.CHARACTERIZATION_REL
            rollup.parent.mkdir()
            rollup.symlink_to(ROOT / m.CHARACTERIZATION_REL)
            sim = root / "sim" / bench
            other = sim / "hysteresis" / rid
            other.mkdir(parents=True)
            (other / "result.json").write_text("{}")
            for name in ("records", "netlist-snapshots"):
                (sim / name).symlink_to(ROOT / "sim" / bench / name, target_is_directory=True)
            out = root / "evidence"
            out.symlink_to(m.OUT_DIR, target_is_directory=True)
            with mock.patch.object(m, "REPO_ROOT", root), mock.patch.object(m, "OUT_DIR", out), \
                 mock.patch.object(m, "RATIFIED", {bench: m.RATIFIED[bench]}):
                for args in (["--check"], ["--check", "--offline"]):
                    with self.subTest(args=args), contextlib.redirect_stdout(io.StringIO()):
                        # the online check fetches a store-held twin with `klt`, which CI lacks
                        twin = sim / "records" / f"{rid}.json"
                        if "--offline" not in args and not twin.is_file() and not shutil.which("klt"):
                            self.skipTest("store-held record: the online check needs `klt`")
                        self.assertEqual(m.main(args), 0)

    def test_rollup_without_the_table_is_refused(self):
        self._refused("# a rollup with no per-spec-row table\n", "no per-spec-row table between")

    def test_missing_citation_is_refused(self):
        # the generator's N/A and no-record cells
        for cell in ("—", "no record found under `sim/iq/records/`"):
            with self.subTest(cell=cell):
                self._refused(_report(_rows({"iq": cell})), f"'{self.IQ}' row", "is not one citation of a sim/iq record")

    def test_every_missing_bench_is_named(self):
        # Output and Dropout kept: the other ten are named at once, in RATIFIED order
        text = _report(_rows()[:2])
        rest = [b for b in m.RATIFIED if b != "dropout-vs-load"]
        self._refused(text, "no table row cites a record for " + ", ".join(rest))

    def test_duplicate_citation_is_refused(self):
        rows = _rows()
        (iq_row,) = [r for r in rows if r.startswith(f"| {self.IQ} |")]
        self._refused(_report(rows + [iq_row]), f"'{self.IQ}' and '{self.IQ}' rows both map to sim/iq")
        # a second spec row mapped onto the same bench is the same defect
        with mock.patch.dict(m._report.EVIDENCE_MAP, {"Iq (full load)": "iq"}):
            self._refused(
                _report(rows + [_row("Iq (full load)", _cite("iq", _RIDS["iq"]))]),
                f"'{self.IQ}' and 'Iq (full load)' rows both map to sim/iq",
            )

    def test_wrong_bench_citation_is_refused(self):
        self._refused(
            _report(_rows({"iq": _cite("psrr-dc", _RIDS["iq"])})),
            f"'{self.IQ}' row cites sim/psrr-dc but maps to sim/iq",
        )
        self._refused(
            _report(_rows({"thermal": _cite("loop-gain", _RIDS["thermal"], directory=True)})),
            "'Thermal' row cites sim/loop-gain but maps to sim/thermal",
        )

    def test_malformed_citation_is_refused(self):
        rid = _RIDS["iq"]
        for cell in (
            f"{_cite('iq', rid)} and {_cite('iq', rid)}",  # two citations in one cell
            f"[{rid}](../sim/iq/records/{rid}.md)",  # link text is not the record id
            f"`sim/iq/records/{rid}.json`",  # a path, not a citation (the Thermal ERROR shape)
            _cite("iq", rid) + " (PVT subset)",
        ):
            with self.subTest(cell=cell):
                self._refused(_report(_rows({"iq": cell})), f"'{self.IQ}' row", "is not one citation")
        self._refused(
            _report(_rows({"iq": f"[`20260101-000000-ffffffff`](../sim/iq/records/{rid}.md)"})),
            f"'{self.IQ}' row: link text '20260101-000000-ffffffff' differs from the cited record '{rid}'",
        )

    def test_thermal_hysteresis_directory_link_is_selected(self):
        self.assertEqual(
            [pair for pair in m.parse_citations(_report(_rows())) if pair[0] == "thermal"],
            [("thermal", _RIDS["thermal"])],
        )

    def test_single_citation_change_moves_only_that_source(self):
        new = "20261207-000000-deadbeef"
        got = m.parse_citations(_report(_rows({"iq": _cite("iq", new)})))
        self.assertEqual([b for b, _ in got], [b for b, _ in _EXPECTED])
        self.assertEqual([r for b, r in got if b != "iq"], [r for b, r in _EXPECTED if b != "iq"])
        self.assertEqual(dict(got)["iq"], new)

    def test_committed_rollup_selects_what_its_rows_cite(self):
        # the real rollup, against this file's own independent parse of it
        self.assertEqual(m.cited_records(), [(b, _rollup()[b][0]) for b in _ROW_BENCH.values()])

    def test_unreadable_rollup_is_refused(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(m, "REPO_ROOT", Path(td)):
            with self.assertRaises(m.WrapError) as caught:
                m.cited_records()
        self.assertIn(f"{m.CHARACTERIZATION_REL}: cannot read the rollup", str(caught.exception))

    def test_write_refuses_before_writing_on_a_broken_rollup(self):
        # Output and Dropout cited, ten benches missing: the write entry point
        # exits 1 and creates nothing -- not even the evidence directory.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "measurements").mkdir()
            (root / "measurements" / "characterization.md").write_text(_report(_rows()[:2]))
            out = root / "signoff" / "evidence"
            err = io.StringIO()
            with mock.patch.object(m, "REPO_ROOT", root), mock.patch.object(m, "OUT_DIR", out), \
                 contextlib.redirect_stderr(err):
                rc = m.main([])
            self.assertEqual(rc, 1)
            self.assertFalse(out.exists())
        self.assertIn("FATAL: measurements/characterization.md: no table row cites a record for", err.getvalue())


class LoadTransientLegMapping(unittest.TestCase):
    """The load-transient record grades each direction's excursion and recovery
    on every declared C_out/ESR leg, as `<name>__<leg>` (issue #945), so the
    ratified-bound tags must follow the record the rollup cites: a mapping left
    on the pre-grid unsuffixed names either cannot wrap that record or leaves
    its leg measurements untagged. Needs nothing but python3 (reads the
    committed envelope)."""

    BOUNDS = {
        "undershoot_rise_v": {"max": 0.15}, "overshoot_rise_v": {"max": 0.15},
        "undershoot_fall_v": {"max": 0.15}, "overshoot_fall_v": {"max": 0.15},
        "recovery_rise_us": {"max": 20}, "recovery_fall_us": {"max": 20},
    }

    def test_every_leg_measurement_of_the_cited_record_is_tagged(self):
        rid = _rollup()["load-transient"][0]
        env = json.loads(m.output_path("load-transient", rid).read_text())
        seen = set()
        for meas in env["measurements"]:
            base = meas["name"].split("__")[0]
            if base not in self.BOUNDS:
                continue
            seen.add(meas["name"])
            self.assertEqual(meas.get("spec_row"), "load-transient", meas["name"])
            for field, value in self.BOUNDS[base].items():
                self.assertEqual((meas["limits"] or {}).get(field), value, meas["name"])
        self.assertEqual(seen, set(m.RATIFIED["load-transient"]))

    def test_pre_grid_record_is_refused(self):
        # 20260926-013955-6449a98 measured a single C_out/ESR point under the
        # unsuffixed names: it must not wrap as if it had graded the legs.
        with self.assertRaises(m.WrapError):
            m.build_envelope("load-transient", "20260926-013955-6449a98")


class StoreHeldRecordFetchContract(unittest.TestCase):
    """A store-held record is fetched exactly once per artifact (issue #729).

    `build_envelope()` used to fetch the record JSON twice -- `_load()`
    parsed and discarded the bytes, then the caller fetched them again solely
    to hash them -- and hashed an on-disk netlist snapshot with
    `read_bytes()` instead of leaving `_envelope()`'s chunked
    `sha256_file_prefixed` default to do it. These tests pin the
    single-fetch contract headlessly: `fetch_entry_bytes` and the manifest
    lookup are mocked, so no `klt` or store access is needed.
    """

    BENCH = "test-bench"
    RID = "20260101-000000-deadbeef"
    REC_NAME = f"sim/{BENCH}/records/{RID}.json"
    SNAP_REL = f"sim/{BENCH}/netlist-snapshots/{RID}.spice"
    SNAP_BYTES = b"* test netlist snapshot\n"

    def _record(self) -> dict:
        return {
            "links": {"netlist_snapshot": self.SNAP_REL},
            "tools": {"ngspice": "test", "platform": "test"},
            "pdk": {"pinned_commit": "test"},
            "overall_pass": True,
            "corners": [{
                "corner_id": "tt_1v98", "process": "tt", "supply_v": 1.98,
                "temperature_c": 27, "pass": True,
                "measurements": [{
                    "name": "probe_v", "value": 1.8, "unit": "V",
                    "min": 1.764, "max": 1.836, "pass": True,
                }],
            }],
        }

    def _build(self, snapshot_on_disk: bool) -> tuple[dict, list[str], str, str]:
        """Wrap a store-held record against a throwaway tree; returns
        (envelope, fetched entry names, expected record sha, expected
        snapshot sha)."""
        rec_raw = (json.dumps(self._record()) + "\n").encode()
        manifest = Path(f"manifests/artifacts/{self.BENCH}-{self.RID}.manifest.json")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            snap = root / self.SNAP_REL
            snap.parent.mkdir(parents=True)
            expected_snap = "sha256:" + hashlib.sha256(self.SNAP_BYTES).hexdigest()
            if snapshot_on_disk:
                snap.write_bytes(self.SNAP_BYTES)
                expected_snap = m.sha256_file_prefixed(snap)
            fetch = mock.Mock(side_effect=lambda _m, name: {
                self.REC_NAME: rec_raw, self.SNAP_REL: self.SNAP_BYTES}[name])
            with mock.patch.object(m, "REPO_ROOT", root), \
                 mock.patch.object(m._report, "_store_manifest_entry",
                                   return_value=(manifest, self.REC_NAME)), \
                 mock.patch.object(m, "fetch_entry_bytes", fetch), \
                 mock.patch.dict(m.RATIFIED, {self.BENCH: {
                     "probe_v": ("output", {"min": 1.764, "max": 1.836})}}):
                env = m.build_envelope(self.BENCH, self.RID)
            names = [c.args[1] for c in fetch.call_args_list]
            return (env, names, "sha256:" + hashlib.sha256(rec_raw).hexdigest(),
                    expected_snap)

    def test_store_held_record_and_snapshot_fetch_once_each(self):
        env, names, rec_sha, snap_sha = self._build(snapshot_on_disk=False)
        self.assertEqual(names.count(self.REC_NAME), 1)  # never re-fetched just to hash it
        self.assertEqual(names.count(self.SNAP_REL), 1)
        self.assertEqual(env["source_record"]["sha256"], rec_sha)
        self.assertEqual(env["provenance"]["input"]["content_hash"], snap_sha)

    def test_store_held_record_with_on_disk_snapshot_fetches_once(self):
        env, names, rec_sha, snap_sha = self._build(snapshot_on_disk=True)
        self.assertEqual(names, [self.REC_NAME])  # only the JSON twin; snapshot hashed from disk
        self.assertEqual(env["source_record"]["sha256"], rec_sha)
        self.assertEqual(env["provenance"]["input"]["content_hash"], snap_sha)


if __name__ == "__main__":
    unittest.main()

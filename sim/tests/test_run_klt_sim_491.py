"""Issue #491: the one shared `klt sim` wrapper in `_klt_sim.run_klt_sim`.

Headless: subprocess.run and time.sleep are mocked; nothing is submitted.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import _klt_sim  # noqa: E402
import _record_common  # noqa: E402
import _thermal_staircase  # noqa: E402


class Boom(Exception):
    pass


def done(rc_, out="", err=""):
    return subprocess.CompletedProcess(["klt"], rc_, stdout=out, stderr=err)


class RecordModuleLayout(unittest.TestCase):
    def test_extracted_modules_only_import_the_standard_library(self):
        for module in (_klt_sim, _thermal_staircase):
            tree = ast.parse(Path(module.__file__).read_text())
            with self.subTest(module=module.__name__):
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertIn(alias.name.split(".")[0], sys.stdlib_module_names)
                    elif isinstance(node, ast.ImportFrom):
                        self.assertEqual(node.level, 0)
                        self.assertIn(node.module.split(".")[0], sys.stdlib_module_names)

    def test_record_common_reexports_public_names(self):
        for module in (_klt_sim, _thermal_staircase):
            for name in module.__all__:
                with self.subTest(module=module.__name__, name=name):
                    self.assertIs(getattr(_record_common, name), getattr(module, name))


class RunKltSim(unittest.TestCase):
    def call(self, result, **kw):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        req = tmp / "r.json"
        req.write_text("{}")
        run = mock.Mock(side_effect=result if isinstance(result, list) else [result])
        with mock.patch.object(_klt_sim.subprocess, "run", run), mock.patch.object(_klt_sim.time, "sleep"):
            try:
                out, err = _klt_sim.run_klt_sim(
                    req, tmp / "out", "batch", tmp, klt_exe="/fake/klt", error_cls=Boom, **kw
                ), None
            except Boom as exc:
                out, err = None, str(exc)
        return out, err, run, tmp

    def test_success_persists_output_and_reports_meta(self):
        body = json.dumps({"corners": []})
        out, err, run, tmp = self.call(done(0, body, "job klt-sim-abc123"))
        self.assertIsNone(err)
        response, meta = out
        self.assertEqual(response, {"corners": []})
        self.assertEqual(meta["returncode"], 0)
        self.assertEqual(meta["job_ids_seen"], ["klt-sim-abc123"])
        self.assertEqual(meta["cmd"][:2], ["/fake/klt", "sim"])
        self.assertEqual((tmp / "out" / "klt.stdout").read_text(), body)
        self.assertIs(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs["env"]["PDK_ROOT"], str(tmp))

    def test_error_envelope_refused_unless_corners_not_required(self):
        envelope = json.dumps({"error": "bad request"})
        _, err, _, _ = self.call(done(2, envelope))
        self.assertIn("error envelope", err)
        out, err, _, _ = self.call(done(0, envelope), require_corners=False)
        self.assertIsNone(err)
        self.assertEqual(out[0], {"error": "bad request"})

    def test_empty_and_non_json_stdout_raise_error_cls(self):
        self.assertIn("no stdout", self.call(done(1, "", "boom"))[1])
        self.assertIn("non-JSON", self.call(done(0, "not json"))[1])

    def test_capacity_retry_only_when_requested(self):
        cap = "launch failed: 9 exceeds BATCH_MAX_CONCURRENT_INSTANCES=8"
        _, err, run, _ = self.call(done(1, "", cap))
        self.assertEqual(run.call_count, 1)
        self.assertIsNotNone(err)
        out, err, run, _ = self.call(
            [done(1, "", cap), done(0, json.dumps({"corners": []}))], retry_capacity=True
        )
        self.assertIsNone(err)
        self.assertEqual(run.call_count, 2)

    def test_extra_args_and_resolve_paths(self):
        _, _, run, _ = self.call(
            done(0, json.dumps({"corners": []})), extra_args=("--max-workers", "2"), resolve_paths=True
        )
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[-2:], ["--max-workers", "2"])
        self.assertTrue(Path(cmd[cmd.index("-o") + 1]).is_absolute())


if __name__ == "__main__":
    unittest.main()

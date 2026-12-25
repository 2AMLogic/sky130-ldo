"""Unit tests for the shared `run_klt_json` / `git` helpers (issue #273).

PDK-free: a stub executable stands in for `klt`.
"""

from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BIN_DIR = Path(__file__).resolve().parents[1] / "bin"
SIM_BIN_DIR = BIN_DIR.parent.parent / "sim" / "bin"
sys.path.insert(0, str(BIN_DIR))

from _layout_record_common import git, run_klt_json  # noqa: E402
from _layout_script_loader import load_script  # noqa: E402


def _load(name: str, filename: str):
    return load_script(name, BIN_DIR / filename)


class RunKltJsonTest(unittest.TestCase):
    def _stub(self, body: str) -> str:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name) / "klt"
        p.write_text("#!/bin/sh\n" + body + "\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return str(p)

    def test_success_parses_json_and_appends_format(self):
        klt = self._stub('echo "{\\"args\\": \\"$*\\"}"')
        self.assertEqual(run_klt_json(klt, "gen", "x"), {"args": "gen x --format json"})

    def test_nonzero_exit_raises_error_cls_with_stderr(self):
        klt = self._stub("echo boom >&2; exit 3")

        class MyErr(Exception):
            pass

        with self.assertRaises(MyErr) as cm:
            run_klt_json(klt, "gen", "res_array", error_cls=MyErr)
        self.assertEqual(str(cm.exception), "klt gen res_array failed: boom")

    def test_both_generators_fail_identically(self):
        klt = self._stub("echo boom >&2; exit 1")
        for fname in ("gen-folded-res-qual.py", "gen-ldo-blocks.py"):
            mod = _load("g_" + fname.replace("-", "_").replace(".", "_"), fname)
            with self.assertRaises(mod.GenError) as cm:
                mod.run_klt_json(klt, "gen", "r", error_cls=mod.GenError)
            self.assertEqual(str(cm.exception), "klt gen r failed: boom", fname)


class GitTest(unittest.TestCase):
    def test_git_strips_and_raises(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(len(git(root, "rev-parse", "HEAD")), 40)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(Exception):
                git(Path(d), "rev-parse", "HEAD")


class ImportNameCoexistenceTest(unittest.TestCase):
    """Regression for issue #829: `layout/bin` and `sim/bin` both used to hold a
    `_record_common.py`, so whichever was cached first under that bare name
    broke every later `from _record_common import ...` aimed at the other."""

    def test_sim_bin_helpers_import_after_the_layout_helper(self):
        import _layout_record_common as layout_rc
        self.assertEqual(Path(layout_rc.__file__).resolve(), (BIN_DIR / "_layout_record_common.py").resolve())
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(SIM_BIN_DIR)] + sys.path):
            for name in ("_record_common", "_batch_backend", "_pdk_env"):
                sys.modules.pop(name, None)
            import _record_common
            import _batch_backend
            import _pdk_env
            for mod in (_record_common, _batch_backend, _pdk_env):
                self.assertEqual(Path(mod.__file__).resolve().parent, SIM_BIN_DIR.resolve())
            self.assertTrue(callable(_record_common.is_finite_number))
            self.assertFalse(hasattr(layout_rc, "is_finite_number"))
            self.assertTrue(callable(_batch_backend.spiceinit_lines))
            self.assertTrue(callable(_pdk_env.load_pin))

    def test_layout_bin_and_sim_bin_share_no_py_basenames(self):
        layout_py = {p.name for p in BIN_DIR.glob("*.py")}
        sim_py = {p.name for p in SIM_BIN_DIR.glob("*.py")}
        self.assertEqual(layout_py & sim_py, set())


if __name__ == "__main__":
    unittest.main()

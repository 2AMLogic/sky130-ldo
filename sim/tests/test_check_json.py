"""Tests for scripts/check_json.py (issue #958): the one-process JSON lint."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from _sim_script_loader import load_script  # noqa: E402

_p = Path(__file__).resolve().parents[2] / "scripts" / "check_json.py"
chk = load_script("check_json", _p)


class CheckJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, name: str, data: bytes) -> Path:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def run_cli(self, *args: str, stdin: bytes | None = None) -> tuple[int, str]:
        proc = subprocess.run([sys.executable, str(_p), *args], input=stdin,
                              capture_output=True)
        return proc.returncode, proc.stderr.decode("utf-8", "replace")

    def nul_stream(self, *paths: Path) -> bytes:
        return b"\0".join(os.fsencode(str(p)) for p in paths) + b"\0"

    def test_valid_files_pass(self):
        a = self.write("a.json", b'{"k": [1, 2]}')
        b = self.write("sub/b.json", b"[]\n")
        self.assertEqual(chk.check([str(a), str(b)]), [])
        self.assertEqual(self.run_cli(str(a), str(b)), (0, ""))

    def test_truncated_file_is_named(self):
        good = self.write("good.json", b"{}")
        bad = self.write("sim/bad.json", b'{"a": ')
        rc, err = self.run_cli(str(good), str(bad))
        self.assertEqual(rc, 1)
        self.assertIn(f"{bad}: ", err)
        self.assertNotIn("good.json", err)

    def test_every_bad_file_is_reported(self):
        a = self.write("a.json", b'{"a": ')
        b = self.write("b.json", b"[1,")
        rc, err = self.run_cli(str(a), str(b))
        self.assertEqual(rc, 1)
        self.assertEqual(len(err.strip().splitlines()), 2)
        for p in (a, b):
            self.assertIn(f"{p}: ", err)

    def test_missing_file_fails(self):
        rc, err = self.run_cli(str(self.root / "missing.json"))
        self.assertEqual(rc, 1)
        self.assertIn("missing.json", err)

    def test_directory_named_json_fails(self):
        (self.root / "dir.json").mkdir()
        self.assertEqual(len(chk.check([str(self.root / "dir.json")])), 1)

    def test_stdin_nul_list(self):
        good = self.write("good.json", b"{}")
        bad = self.write("with space.json", b"{")
        rc, err = self.run_cli(stdin=self.nul_stream(good, bad))
        self.assertEqual(rc, 1)
        self.assertIn(f"{bad}: ", err)
        self.assertNotIn("good.json", err)

    def test_stdin_newline_in_name(self):
        odd = self.write("line\nbreak.json", b"{")
        rc, err = self.run_cli(stdin=self.nul_stream(odd))
        self.assertEqual(rc, 1)
        self.assertIn("line\nbreak.json: ", err)

    def test_stdin_empty_list_passes(self):
        self.assertEqual(self.run_cli(stdin=b""), (0, ""))

    def test_stdin_valid_list_passes(self):
        a = self.write("a.json", b"{}")
        b = self.write("b.json", b"[1]")
        self.assertEqual(self.run_cli(stdin=self.nul_stream(a, b)), (0, ""))

    def test_non_utf8_text_rejected_like_json_tool(self):
        cases = {
            "bom.json": b"\xef\xbb\xbf{}",
            "utf16.json": "{}".encode("utf-16"),
            "bad_utf8.json": b'{"a": "\xff"}',
        }
        for name, data in cases.items():
            with self.subTest(name):
                p = self.write(name, data)
                self.assertEqual(len(chk.check([str(p)])), 1)

    def test_deeply_nested_file_is_named_not_fatal(self):
        good = self.write("good.json", b"{}")
        deep = self.write("deep.json", b"[" * 100_000 + b"]" * 100_000)
        rc, err = self.run_cli(str(deep), str(good))
        self.assertEqual(rc, 1)
        self.assertIn(f"{deep}: ", err)
        self.assertNotIn("good.json", err)

    def test_verdict_matches_json_tool(self):
        cases = {
            "object.json": b'{"a": 1}',
            "array.json": b"[1, 2, 3]\n",
            "nan.json": b'{"a": NaN}',
            "bom.json": b"\xef\xbb\xbf{}",
            "utf16.json": "{}".encode("utf-16"),
            "garbage.json": b"not json at all",
            "trailing.json": b"{} {}",
            "empty.json": b"",
            "bad_utf8.json": b'{"a": "\xff"}',
        }
        for name, data in cases.items():
            with self.subTest(name):
                p = self.write(name, data)
                tool = subprocess.run(
                    [sys.executable, "-m", "json.tool", str(p)], capture_output=True
                )
                self.assertEqual(bool(chk.check([str(p)])), tool.returncode != 0)


if __name__ == "__main__":
    unittest.main()

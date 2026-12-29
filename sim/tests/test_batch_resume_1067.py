"""Issue #1067: finishing a batch run that failed partway (`--resume-from`).

PDK-free and headless: klt is the FakeKlt of _batch_test_harness, so nothing is
submitted anywhere. Uses the iq adapter's quick subset (six requests).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

from _batch_test_harness import QUICK, corner_run
from test_batch_iq_213 import RAW, IqHarness, mutate_values
from test_batch_load_regulation_381 import FakeLoadRegKlt


class FlakyKlt(FakeLoadRegKlt):
    """Each request gets its own job id; call number `fail_at` fails to launch,
    and call number `lose_at` comes back with its corners never delivered."""

    def __init__(self, test, pin, fail_at=None, lose_at=None):
        super().__init__(test, pin, mutate=mutate_values(RAW))
        self.fail_at, self.lose_at = fail_at, lose_at

    def __call__(self, cmd, **kw):
        self.JOB_ID = "klt-sim-" + hashlib.sha256(Path(cmd[2]).stem.encode()).hexdigest()[:12]
        if len(self.calls) + 1 == self.fail_at:
            self.calls.append((cmd, kw))
            out = json.dumps({"error": {"code": "batch_launch_unknown", "job_id": self.JOB_ID}})
            return subprocess.CompletedProcess(cmd, 1, stdout=out, stderr="")
        done = super().__call__(cmd, **kw)
        if len(self.calls) != self.lose_at:
            return done
        resp = json.loads(done.stdout)
        for corner in resp["corners"]:
            corner["status"] = "error"
            corner["diagnostics"] = [{"severity": "error", "code": "batch_poll_timeout"}]
        return subprocess.CompletedProcess(cmd, 4, stdout=json.dumps(resp), stderr="")

    def keys(self):
        return [Path(cmd[2]).stem for cmd, _ in self.calls]


class TestResume(IqHarness):
    def run_batch_cli(self, fake, *extra):
        self.fake = fake
        return self.run_main("--backend", "batch", *QUICK, *extra)

    def fail_first_run(self, **kw) -> tuple[FlakyKlt, Path, str]:
        fake = FlakyKlt(self, self.pin, **kw)
        with self.assertRaises(corner_run.HarnessError) as ctx:
            self.run_batch_cli(fake, "--no-write")
        message = str(ctx.exception)
        run_dir = Path(re.search(r"--resume-from (\S+)", message).group(1))
        return fake, run_dir, message

    def records_json(self):
        return sorted(self.exp_dir.glob("records/*.json"))

    def records(self):
        return sorted((self.exp_dir / "records").glob("*.md"))

    def test_resume_submits_only_the_requests_without_a_usable_response(self):
        first, run_dir, _ = self.fail_first_run(fail_at=3)
        self.assertEqual(len(first.calls), 3)
        self.assertEqual(self.records(), [])

        second = FlakyKlt(self, self.pin)
        rc, out, _ = self.run_batch_cli(second, "--resume-from", str(run_dir))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(second.calls), 4)
        self.assertEqual(second.keys()[0], first.keys()[2])
        self.assertFalse(set(first.keys()[:2]) & set(second.keys()))
        # Resubmissions run under klt's own --resume, in the earlier outdir.
        for cmd, _ in second.calls:
            self.assertIn("--resume", cmd)
            self.assertEqual(Path(cmd[cmd.index("-o") + 1]).parent, run_dir.resolve() / "klt-out")
        self.assertNotIn("--resume", first.calls[0][0])
        # One record, listing the job of every request from both invocations.
        (record,) = self.records()
        text = record.read_text()
        (twin,) = self.records_json()
        requests = json.loads(twin.read_text())["execution"]["requests"]
        self.assertEqual(len({r["job_id"] for r in requests}), 6, text)
        self.assertEqual([r.get("reused_response", False) for r in requests],
                         [True, True, False, False, False, False])

    def test_undelivered_corners_are_not_usable_and_write_no_record(self):
        first, run_dir, message = self.fail_first_run(lose_at=2)
        self.assertIn("batch_poll_timeout", message)
        second = FlakyKlt(self, self.pin)
        rc, out, _ = self.run_batch_cli(second, "--resume-from", str(run_dir), "--no-write")
        self.assertEqual(rc, 0, out)
        self.assertEqual(second.keys()[0], first.keys()[1])
        self.assertEqual(len(second.calls), 5)

    def test_a_saved_response_for_a_different_request_is_refused(self):
        first, run_dir, _ = self.fail_first_run(fail_at=3)
        for suffix in ("spice", "json"):
            with self.subTest(changed=suffix):
                path = run_dir / "klt-requests" / f"{first.keys()[0]}.{suffix}"
                original = path.read_text()
                if suffix == "spice":
                    path.write_text(original + "* another schematic\n")
                else:
                    request = json.loads(original)
                    request["corners"]["temperature_c"] = [85]
                    path.write_text(json.dumps(request))
                second = FlakyKlt(self, self.pin)
                with self.assertRaises(corner_run.HarnessError) as ctx:
                    self.run_batch_cli(second, "--resume-from", str(run_dir), "--no-write")
                self.assertIn("no longer matches", str(ctx.exception))
                self.assertEqual(second.calls, [])
                path.write_text(original)

    def test_an_interrupted_launch_without_a_receipt_is_not_resubmitted(self):
        first, run_dir, _ = self.fail_first_run(fail_at=3)
        outdir = run_dir / "klt-out" / first.keys()[2]
        (outdir / "report.json").write_text(json.dumps(
            {"error": {"code": "batch_client_interrupted", "message": "job klt-sim-abc"}}))
        second = FlakyKlt(self, self.pin)
        with self.assertRaises(corner_run.HarnessError) as ctx:
            self.run_batch_cli(second, "--resume-from", str(run_dir), "--no-write")
        self.assertIn("klt-sim-abc", str(ctx.exception))
        self.assertEqual(second.calls, [])

    def test_resume_needs_the_batch_backend_and_a_run_dir(self):
        for args in (["--backend", "batch", "--resume-from", str(self.tmp)],
                     ["--resume-from", str(self.tmp)]):
            with self.assertRaises(corner_run.HarnessError):
                self.run_main(*QUICK, *args)


if __name__ == "__main__":
    unittest.main()

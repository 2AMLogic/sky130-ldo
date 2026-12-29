"""Issue #345: bounded caller-side retry of a fleet-cap refusal in run_klt_batch.

Headless: subprocess.run and time.sleep are mocked; nothing is submitted.
Only the `exceeds BATCH_MAX_CONCURRENT_INSTANCES` refusal with no job id is
retried; every other failure stays fatal and unretried.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import _batch_backend, corner_run

CAP = (
    "batch-fleet-provision.sh launch failed (exit 1): 8 instance(s) already "
    "running + 1 requested exceeds BATCH_MAX_CONCURRENT_INSTANCES=8"
)
OK = json.dumps({"status": "pass", "corners": []})


def done(rc, out="", err=""):
    return subprocess.CompletedProcess(["klt"], rc, stdout=out, stderr=err)


JOB = "klt-sim-0123456789ab"
UNKNOWN = json.dumps({"schema_version": 1, "error": {
    "command": "sim", "code": "batch_launch_unknown", "job_id": JOB,
    "message": f"launch timed out. Job {JOB} may still start.",
}}, indent=2)
COLLECTED = json.dumps({"corners": [], "environment": {"remote": {"job_id": JOB}}})


class CapacityRetry(unittest.TestCase):
    def run_with(self, results, **kwargs):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        self.tmp = tmp
        req = tmp / "r.json"
        req.write_text("{}")
        run = mock.Mock(side_effect=results)
        sleep = mock.Mock()
        with mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"), \
                mock.patch.object(corner_run.subprocess, "run", run), \
                mock.patch.object(corner_run.time, "sleep", sleep):
            try:
                out = corner_run.run_klt_batch(req, tmp / "out", tmp, **kwargs)
                err = None
            except corner_run.HarnessError as exc:
                out, err = None, str(exc)
        return out, err, run, sleep

    def test_refusal_then_success_retries_once(self):
        out, err, run, sleep = self.run_with([done(1, "", CAP), done(0, OK)])
        self.assertIsNone(err)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args, run.call_args_list[1].args)
        sleep.assert_called_once_with(corner_run.CAPACITY_RETRY_BACKOFF_S)
        self.assertEqual(out[0]["status"], "pass")

    def test_refusal_beyond_budget_aborts(self):
        attempts = corner_run.CAPACITY_RETRY_BUDGET_S // corner_run.CAPACITY_RETRY_BACKOFF_S + 1
        out, err, run, sleep = self.run_with([done(1, CAP)] * (attempts + 5))
        self.assertIsNone(out)
        self.assertEqual(run.call_count, attempts)
        self.assertIn(f"all {attempts} attempt(s)", err)
        self.assertIn("NOT falling back to a local run", err)

    def test_cap_text_with_job_id_is_not_retried(self):
        out, err, run, sleep = self.run_with([done(1, "job klt-sim-0123abcd " + CAP)])
        self.assertIsNone(out)
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()
        self.assertIn("klt-sim-0123abcd", err)

    def test_other_failure_is_not_retried(self):
        out, err, run, sleep = self.run_with([done(1, "", "batch_runner_version_mismatch")])
        self.assertIsNone(out)
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    def test_unknown_launch_is_not_recovered_by_default(self):
        out, err, run, sleep = self.run_with([done(1, "", UNKNOWN)])
        self.assertIsNone(out)
        self.assertEqual(run.call_count, 1)
        self.assertIn(f"--attach {JOB}", err)
        sleep.assert_not_called()

    def test_unknown_launch_attaches_to_the_original_job_only(self):
        out, err, run, _ = self.run_with(
            [done(1, "", UNKNOWN), done(1, "", "not yet"), done(0, COLLECTED)], launch_attaches=3
        )
        self.assertIsNone(err)
        cmds = [c.args[0] for c in run.call_args_list]
        self.assertNotIn("--attach", cmds[0])
        self.assertEqual([c[-2:] for c in cmds[1:]], [["--attach", JOB]] * 2)
        self.assertEqual(out[1]["job_ids_seen"], [JOB])
        self.assertEqual(out[1]["launch_attaches"], 2)
        history = json.loads((self.tmp / "out" / "launch-attempts.json").read_text())
        self.assertEqual(
            [(h["job_id"], h["disposition"]) for h in history],
            [(JOB, "launch outcome unknown"), (JOB, "not collected"), (JOB, "collected")],
        )
        self.assertTrue((self.tmp / "out" / "klt.attempt-1.stderr").read_text())

    def test_attaches_are_bounded_and_never_relaunch(self):
        refused = done(1, "", "exceeds BATCH_MAX_CONCURRENT_INSTANCES")
        out, err, run, _ = self.run_with(
            [done(1, "", UNKNOWN), refused, refused, done(0, OK)], launch_attaches=2
        )
        self.assertIsNone(out)
        self.assertEqual(run.call_count, 3)
        self.assertIn(JOB, err)

    def test_poll_timeout_response_is_not_collected(self):
        running = done(2, json.dumps({
            "corners": [{"diagnostics": [{"code": "batch_poll_timeout"}]}],
            "environment": {"remote": {"job_id": JOB}},
        }))
        out, err, run, _ = self.run_with(
            [done(1, "", UNKNOWN), running, done(0, COLLECTED)], launch_attaches=2
        )
        self.assertIsNone(err)
        self.assertEqual(run.call_count, 3)

        out, err, run, _ = self.run_with([done(1, "", UNKNOWN), running], launch_attaches=1)
        self.assertIsNone(out)
        self.assertIn(f"job {JOB} was not collected", err)


if __name__ == "__main__":
    unittest.main()

"""With `--batch-concurrency` above 1, the first failed request stops submission."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import _batch_backend, corner_run


class FirstFailureStopsSubmission(unittest.TestCase):
    def test_no_request_is_submitted_after_a_failure(self):
        """Request 1 stays open while request 2 fails: requests 3+ never start."""
        started: list[str] = []
        stop_seen = threading.Event()

        def fake(request_path, outdir, pdk_root, launch_attaches=0, stop=None, **_):
            started.append(request_path.name)
            outdir.mkdir(parents=True, exist_ok=True)
            if request_path.name == "r0":
                # Released only by the stop signal, so the order is fixed.
                if stop.wait(10):
                    stop_seen.set()
                return {}, {"returncode": 0, "job_ids_seen": ["klt-sim-aaaa"]}
            raise corner_run.HarnessError("boom")

        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        prepared = [
            (mock.Mock(key=f"k{i}"), tmp / f"r{i}", {}) for i in range(8)
        ]
        exp = corner_run.Experiment(dir=tmp / "startup", raw={"slug": "startup"})
        with mock.patch.object(_batch_backend, "run_klt_batch", fake):
            with self.assertRaises(corner_run.HarnessError) as caught:
                _batch_backend.run_batch(
                    exp, mock.Mock(root=tmp), {}, prepared, [], tmp, 1, False, concurrency=2
                )
        self.assertTrue(stop_seen.is_set())
        self.assertEqual(sorted(started), ["r0", "r1"])
        self.assertIn("request k1 failed", str(caught.exception))
        self.assertIn("klt-sim-aaaa", str(caught.exception))


def _envelope(code, job):
    error = {"error": {"code": code, "job_id": job, "message": f"Job {job}"}}
    return subprocess.CompletedProcess(["klt"], 1, stdout="", stderr=json.dumps(error))


class ConcurrentFailurePaths(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))
        self.exp = corner_run.Experiment(dir=self.tmp / "startup", raw={"slug": "startup"})

    def prepared(self, n):
        return [(mock.Mock(key=f"k{i}"), self.tmp / f"r{i}", {}) for i in range(n)]

    def run_batch(self, prepared, **kwargs):
        with self.assertRaises(corner_run.HarnessError) as caught:
            _batch_backend.run_batch(
                self.exp, mock.Mock(root=self.tmp), {}, prepared, [], self.tmp, 1, False,
                concurrency=2, **kwargs
            )
        return str(caught.exception)

    def test_sibling_fails_while_a_response_is_being_validated(self):
        started: list[str] = []
        validating = threading.Event()
        stops: list[threading.Event] = []

        def fake(request_path, outdir, pdk_root, launch_attaches=0, stop=None, **_):
            started.append(request_path.name)
            outdir.mkdir(parents=True, exist_ok=True)
            stops.append(stop)
            if request_path.name == "r0":
                return {}, {"returncode": 0, "job_ids_seen": []}
            validating.wait(10)
            raise corner_run.HarnessError("boom")

        def validate(*args, **kwargs):
            validating.set()
            stops[0].wait(10)
            raise corner_run.HarnessError("bad response")

        with mock.patch.object(_batch_backend, "run_klt_batch", fake), \
                mock.patch.object(_batch_backend, "_shared_assert_pdk", validate):
            message = self.run_batch(self.prepared(6))
        self.assertEqual(sorted(started), ["r0", "r1"])
        self.assertIn("request k1 failed", message)
        self.assertIn("request k0 also failed: bad response", message)

    def test_capacity_wait_stops_when_a_sibling_fails(self):
        launches: list[str] = []
        sleeping = threading.Event()
        stops: list[threading.Event] = []
        real = _batch_backend.run_klt_batch

        def spy(request_path, outdir, pdk_root, launch_attaches=0, stop=None, **kwargs):
            stops.append(stop)
            return real(request_path, outdir, pdk_root, launch_attaches, stop, **kwargs)

        def run(cmd, **kwargs):
            name = Path(cmd[2]).name
            launches.append(name)
            if name == "r0":
                return _envelope("batch_no_capacity", "klt-sim-aaaa")
            sleeping.wait(10)
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

        def sleep(_seconds):
            sleeping.set()
            stops[0].wait(10)

        with mock.patch.object(_batch_backend, "run_klt_batch", spy), \
                mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"), \
                mock.patch.object(corner_run.subprocess, "run", run), \
                mock.patch.object(corner_run.time, "sleep", sleep):
            message = self.run_batch(self.prepared(4))
        self.assertEqual(sorted(launches), ["r0", "r1"])
        self.assertIn("request k1 failed", message)
        request = json.loads((self.tmp / "r0").read_text())
        self.assertEqual(request["batch"]["capacity_wait_s"], 0)

    def test_every_outstanding_job_is_reported(self):
        both = threading.Barrier(2, timeout=10)

        def run(cmd, **kwargs):
            both.wait()
            job = "klt-sim-aaaa" if Path(cmd[2]).name == "r0" else "klt-sim-bbbb"
            return _envelope("batch_launch_unknown", job)

        with mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"), \
                mock.patch.object(corner_run.subprocess, "run", run):
            message = self.run_batch(self.prepared(2))
        self.assertIn("request k0, job klt-sim-aaaa", message)
        self.assertIn("request k1, job klt-sim-bbbb", message)

    def test_attach_that_cannot_start_keeps_the_paid_job(self):
        def run(cmd, **kwargs):
            if "--attach" in cmd:
                raise OSError("Cannot allocate memory")
            return _envelope("batch_launch_unknown", "klt-sim-aaaa")

        with mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"), \
                mock.patch.object(corner_run.subprocess, "run", run), \
                mock.patch.object(corner_run.time, "sleep"), mock.patch("sys.stderr"), \
                self.assertRaises(corner_run.HarnessError) as caught:
            _batch_backend.run_batch(
                self.exp, mock.Mock(root=self.tmp), {}, self.prepared(1), [], self.tmp, 1,
                False, launch_attaches=1,
            )
        message = str(caught.exception)
        self.assertIn("Cannot allocate memory", message)
        self.assertIn("MAY STILL BE RUNNING: request k0, job klt-sim-aaaa", message)
        hint = message.split("(collect with: ")[1].split(")")[0]
        self.assertIn(f"-o {self.tmp / 'klt-out' / 'k0'}", hint)
        self.assertTrue(hint.endswith("--attach klt-sim-aaaa"))

    def test_attach_after_a_resumed_launch_drops_resume(self):
        """`--resume-from` and `--batch-launch-attaches` together: the launch
        resumes, the recovery call only attaches."""
        calls: list[list[str]] = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            if len(calls) == 1:
                return _envelope("batch_launch_unknown", "klt-sim-aaaa")
            body = {"corners": [], "environment": {"remote": {"job_id": "klt-sim-aaaa"}}}
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(body), stderr="")

        with mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"), \
                mock.patch.object(corner_run.subprocess, "run", run), \
                mock.patch.object(corner_run.time, "sleep"), mock.patch("sys.stderr"):
            _batch_backend.run_klt_batch(
                self.tmp / "r0", self.tmp / "out", self.tmp, 1, resume=True
            )
        self.assertIn("--resume", calls[0])
        self.assertNotIn("--resume", calls[1])
        self.assertEqual(calls[1][-2:], ["--attach", "klt-sim-aaaa"])

    def test_printed_recovery_command_drops_resume(self):
        """The hint for an uncollected job is the command the code itself runs."""
        def run(cmd, **kwargs):
            return _envelope("batch_launch_unknown", "klt-sim-aaaa")

        with mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"), \
                mock.patch.object(corner_run.subprocess, "run", run), \
                self.assertRaises(corner_run.HarnessError) as caught:
            _batch_backend.run_klt_batch(
                self.tmp / "r0", self.tmp / "out", self.tmp, 0, resume=True
            )
        hint = str(caught.exception).split("Collect it with: ")[1].splitlines()[0]
        self.assertNotIn("--resume", hint)
        self.assertTrue(hint.endswith("--attach klt-sim-aaaa"))


class LaunchArgumentValidation(unittest.TestCase):
    def test_out_of_range_values_are_refused(self):
        for argv in (["--batch-concurrency", "0"], ["--batch-launch-attaches", "-1"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    corner_run.parse_args(argv)


if __name__ == "__main__":
    unittest.main()

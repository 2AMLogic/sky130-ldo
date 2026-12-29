"""With `--batch-concurrency` above 1, the first failed request stops submission."""

from __future__ import annotations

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

        def fake(request_path, outdir, pdk_root, launch_attaches=0, stop=None):
            started.append(request_path.name)
            if request_path.name == "r0":
                # Released only by the stop signal, so the order is fixed.
                if stop.wait(10):
                    stop_seen.set()
                return {}, {"job_ids_seen": ["klt-sim-aaaa"]}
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


if __name__ == "__main__":
    unittest.main()

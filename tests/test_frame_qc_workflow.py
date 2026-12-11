"""CLI contract tests using only temporary synthetic fixtures."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

from photonicsai_analyst.npy_analysis import analyze_npy


class FrameQCWorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.first = str(directory / "fixture_a.npy")
        self.second = str(directory / "fixture_b.npy")
        for path, pixels in ((self.first, [[0, 255], [255, 2]]), (self.second, [[1, 2], [3, 4]])):
            np.save(path, np.array(pixels, dtype=np.uint8), allow_pickle=False)

    def cli(self, origin, *frames):
        return subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_analyst.frame_qc_workflow", origin, *frames],
            capture_output=True,
        )

    def test_two_fixtures_agree_with_analyst_and_repeat_byte_for_byte(self):
        arguments = ("test_fixture", "--frame", self.first, "--frame", self.second)
        first_run = self.cli(*arguments)
        repeat = self.cli(*arguments)
        for run in (first_run, repeat):
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, b"")
        self.assertEqual(first_run.stdout, repeat.stdout)
        report = json.loads(first_run.stdout)
        self.assertEqual(report["session_origin"], "test_fixture")
        self.assertIn("software validation", report["evidence"])
        frames = report["frames"]
        self.assertEqual([f["path"] for f in frames], [self.first, self.second])
        self.assertNotEqual(frames[0]["sha256"], frames[1]["sha256"])
        for frame, maximum, zero in zip(frames, (0.5, 0.0), (0.25, 0.0), strict=True):
            path = frame["path"]
            expected = analyze_npy(path, data_origin="test_fixture")
            self.assertEqual(frame, {"path": path, **expected})
            self.assertEqual(frame["metrics"]["maximum_code_fraction"], maximum)
            self.assertEqual(frame["metrics"]["zero_code_fraction"], zero)

    def test_measurement_declarations_preserve_attribution_and_per_frame_refs(self):
        for origin in ("historical_measurement", "own_measurement"):
            with self.subTest(origin=origin):
                refs = ["synthetic contract fixture A", "synthetic contract fixture B"]
                run = self.cli(origin, "--frame", self.first, refs[0], "--frame", self.second, refs[1])
                self.assertEqual(run.returncode, 0, run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual(report["session_origin"], origin)
                for frame, ref in zip(report["frames"], refs, strict=True):
                    self.assertEqual(frame["data_origin"], "real_measurement")
                    self.assertEqual(frame["source_record_ref"], ref)

    def test_missing_or_blank_second_reference_rejects_whole_session(self):
        for origin in ("historical_measurement", "own_measurement"):
            for reference in ((), ("   ",)):
                with self.subTest(origin=origin, reference=reference):
                    run = self.cli(origin, "--frame", self.first, "synthetic contract fixture A",
                                   "--frame", self.second, *reference)
                    self.assertEqual(run.returncode, 2)
                    self.assertEqual(run.stdout, b"")
                    self.assertIn(b"fixture_b.npy", run.stderr)
                    self.assertIn(b"source_record_ref", run.stderr)

    def test_invalid_second_frame_rejects_whole_session(self):
        Path(self.second).write_bytes(b"invalid synthetic fixture")
        run = self.cli("test_fixture", "--frame", self.first, "--frame", self.second)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, b"")
        self.assertIn(b"fixture_b.npy", run.stderr)
        self.assertIn(b"signature", run.stderr)

    def test_duplicate_roi_rejects_whole_session(self):
        run = self.cli(
            "test_fixture", "--frame", self.first, "--roi", "0", "0", "1", "1",
            "--frame", self.second, "--roi", "0", "1", "2", "1",
        )
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, b"")
        self.assertIn(b"--roi may be specified only once per session", run.stderr)

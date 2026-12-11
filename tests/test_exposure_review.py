"""Exposure review CLI checks using a generated C26 fixture packet."""

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np


class ExposureReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = cls.enterClassContext(tempfile.TemporaryDirectory())
        root = Path(directory)
        frames = []
        cls.hashes = {}
        for label, zeros, maxima in (("A", 8, 4), ("B", 3, 6), ("C", 1, 12)):
            path = root / f"fixture-{label}.npy"
            image = np.full((12, 12), 10, dtype=np.uint8)
            image[0, 0] = 255
            pixels = image[1:11, 1:11].flat
            pixels[:zeros] = 0
            pixels[zeros:zeros + maxima] = 255
            np.save(path, image, allow_pickle=False)
            ref = f"fixture-{label}"
            frames.append({"path": path.name, "source_record_ref": ref})
            cls.hashes[ref] = hashlib.sha256(path.read_bytes()).hexdigest()
        request_path = root / "request.json"
        request_path.write_text(json.dumps({
            "workflow_id": "fixture-exposure",
            "operation": "offline_frame_qc",
            "scientist": {"question": "Compare fixture endpoint occupancy.",
                          "review_criterion": "Inspect zero and maximum-code fractions."},
            "experimentalist": {"data_description": "Three synthetic uint8 arrays.",
                                "known_limitations": ["Software fixture only."]},
            "session_origin": "test_fixture",
            "roi": {"x": 1, "y": 1, "width": 10, "height": 10},
            "frames": frames,
        }), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_orchestrator.offline_qc", str(request_path)],
            capture_output=True, check=True,
        )
        cls.packet = json.loads(result.stdout)
        for frame in frames:
            (root / frame["path"]).unlink()

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.packet_path = Path(directory) / "packet.json"
        self.series_path = Path(directory) / "series.json"
        self.review_packet = copy.deepcopy(self.packet)
        self.series = {
            "lc_condition": "Synthetic fixed-drive condition",
            "held_fixed": ["Synthetic illumination label", "Saved-array ROI"],
            "frames": [
                {"source_record_ref": ref, "sha256": self.hashes[ref], "shutter_raw": shutter}
                for ref, shutter in (("fixture-C", 30), ("fixture-B", 20), ("fixture-A", 10))
            ],
        }

    def run_cli(self):
        for path, data in ((self.packet_path, self.review_packet), (self.series_path, self.series)):
            path.write_text(json.dumps(data), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_analyst.exposure_review",
             str(self.packet_path), str(self.series_path)],
            capture_output=True, text=True,
        )

    def test_packet_order_percentages_and_closest_tie(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("test_fixture", result.stdout)
        self.assertIn("Synthetic fixtures for software validation only.", result.stdout)
        self.assertIn("Operator-declared fixed conditions", result.stdout)
        self.assertIn("packet order", result.stdout)
        rows = [line.split() for line in result.stdout.splitlines() if line.startswith("'fixture-")]
        self.assertEqual(rows, [
            ["'fixture-A'", "10", "100", "8.000000", "4.000000", "-1.000000", "yes"],
            ["'fixture-B'", "20", "100", "3.000000", "6.000000", "+1.000000", "yes"],
            ["'fixture-C'", "30", "100", "1.000000", "12.000000", "+7.000000"],
        ])

    def test_explicit_acquisition_order_uses_series_order(self):
        self.series["acquisition_order_known"] = True
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("operator-declared acquisition-record order", result.stdout)
        refs = [line.split()[0] for line in result.stdout.splitlines() if line.startswith("'fixture-")]
        self.assertEqual(refs, ["'fixture-C'", "'fixture-B'", "'fixture-A'"])

    def assert_rejected(self, message):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)

    def analyzed(self):
        return self.review_packet["computed_output"]["analyst_report"]["frames"]

    def test_missing_roi_is_rejected(self):
        del self.analyzed()[1]["roi"]
        self.assert_rejected("frame 'fixture-B'.roi must be a JSON object")

    def test_reference_hash_mismatch_is_rejected(self):
        self.series["frames"][0]["sha256"] = self.hashes["fixture-A"]
        self.assert_rejected("reference/hash mismatch")

    def test_missing_extra_and_duplicate_matches_are_rejected(self):
        original = self.series["frames"].copy()
        for frames, message in (
            (original[1:], "missing from series [('fixture-C',"),
            ([*original, {**original[0], "source_record_ref": "extra"}], "extra in series [('extra',"),
            ([*original, original[0]], "ambiguous duplicate reference/hash pair"),
        ):
            with self.subTest(message=message):
                self.series["frames"] = frames
                self.assert_rejected(message)

    def test_invalid_shutter_values_are_rejected(self):
        for value in (True, -1, 1.5):
            with self.subTest(shutter=value):
                self.series["frames"][2]["shutter_raw"] = value
                self.assert_rejected("frame 'fixture-A'.shutter_raw must be an integer >= 0")

    def test_non_mono8_and_mismatched_roi_are_rejected(self):
        roi = self.analyzed()[1]["roi"]
        roi["metrics"]["bit_depth"] = 16
        self.assert_rejected("requires stored 8-bit ROI metrics")
        roi["metrics"]["bit_depth"] = 8
        roi["x"] += 1
        self.assert_rejected("does not share the saved-array ROI")

    def test_invalid_endpoint_fractions_are_rejected(self):
        metrics = self.analyzed()[1]["roi"]["metrics"]
        for value in (True, -0.1, 1.1, "0.06"):
            with self.subTest(fraction=value):
                metrics["maximum_code_fraction"] = value
                self.assert_rejected("maximum_code_fraction must be a finite number in [0, 1]")
        metrics["maximum_code_fraction"] = float("nan")
        self.assert_rejected("Non-finite JSON constants are not allowed.")

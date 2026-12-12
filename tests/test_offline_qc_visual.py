"""Exercise the visual review CLI with packets from the actual offline workflow."""

import base64
from contextlib import contextmanager, redirect_stderr
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

import numpy as np

from photonicsai_orchestrator import offline_qc_visual


class OfflineVisualReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.frame = self.root / "fixture_a.npy"
        a = np.full((4, 6), 10, dtype=np.uint8)
        a[0, 0] = a[1, 2] = 0
        a[1, 3] = a[2, 4] = a[3, 5] = 255
        np.save(self.frame, a, allow_pickle=False)
        self.request = {
            "workflow_id": "fixture-review",
            "operation": "offline_frame_qc",
            "scientist": {"question": "Which codes occur?", "review_criterion": "Check endpoints."},
            "experimentalist": {"data_description": "Synthetic frame.", "known_limitations": []},
            "session_origin": "test_fixture",
            "frames": [{"path": self.frame.name}],
        }
        self.packet = self.root / "packet.json"
        self.output = self.root / "review.html"

    def make_packet(self, **scope):
        request = self.root / "request.json"
        request.write_text(json.dumps({**self.request, **scope}), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_orchestrator.offline_qc", str(request)],
            capture_output=True, check=True,
        )
        self.packet.write_bytes(result.stdout)

    def render(self):
        return subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_orchestrator.offline_qc_visual",
             str(self.packet), str(self.frame), "--frame-number", "1", "--output", str(self.output)],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_fixture_roi_and_full_frame_endpoints(self):
        self.make_packet(analysis_scope="roi", roi={"x": 2, "y": 1, "width": 3, "height": 2})
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.output.read_text(encoding="utf-8")
        for expected in ("fixture_a.npy", "test_fixture", "3/24 (12.5%)", "2/6 (33.3333%)",
                         "1/6 (16.6667%)", "2/24 (8.33333%)", 'class="roi-outline"',
                         "x=2, y=1, width=3, height=2", "Fixed scale 0–255", "Codes 1–254"):
            self.assertIn(expected, page)

    def test_roi_detail_contains_exact_saved_array_pixels(self):
        image = np.arange(10, 40, dtype=np.uint8).reshape(5, 6)
        np.save(self.frame, image, allow_pickle=False)
        self.make_packet(analysis_scope="roi", roi={"x": 2, "y": 1, "width": 3, "height": 2})
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.output.read_text(encoding="utf-8")
        images = re.findall(r'<img src="data:image/png;base64,([^"]+)"', page)
        self.assertEqual(len(images), 3)
        self.assertIn("Saved-array ROI detail", page)
        detail = base64.b64decode(images[2])
        self.assertEqual(detail[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack_from(">IIBBBBB", detail, 16), (3, 2, 8, 0, 0, 0, 0))

        offset = 8
        compressed = bytearray()
        while offset < len(detail):
            length, kind = struct.unpack_from(">I4s", detail, offset)
            if kind == b"IDAT":
                compressed.extend(detail[offset + 8:offset + 8 + length])
            offset += 12 + length
        self.assertEqual(zlib.decompress(compressed), bytes((0, 18, 19, 20, 0, 24, 25, 26)))

    def test_full_frame_only_has_no_outline_or_detail(self):
        self.make_packet(analysis_scope="full_frame")
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.output.read_text(encoding="utf-8")
        self.assertIn("3/24 (12.5%)", page)
        self.assertNotIn('class="roi-outline"', page)
        self.assertNotIn("Saved-array ROI detail", page)
        self.assertEqual(page.count('<img src="data:image/png;base64,'), 2)

    def test_selected_bytes_must_match_the_packet_entry(self):
        self.make_packet()
        np.save(self.frame, np.ones((4, 6), dtype=np.uint8), allow_pickle=False)
        result = self.render()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertFalse(self.output.exists())

    def test_packet_requiring_clarification_does_not_render(self):
        self.make_packet(analysis_scope="roi")
        result = self.render()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("needs_clarification", result.stderr)
        self.assertIn("Provide x, y, width and height", result.stderr)
        self.assertFalse(self.output.exists())

    def test_output_failure_removes_partial_report_and_allows_retry(self):
        self.make_packet()
        real_open = Path.open
        for step in ("write", "close"):
            with self.subTest(step=step):
                self.output = self.root / f"{step}.html"
                message = f"injected {step} failure"

                @contextmanager
                def failing_output(stream):
                    with stream:
                        def write_prefix(page):
                            stream.write(page[:32])
                            stream.flush()
                            if step == "write":
                                raise OSError(message)

                        yield SimpleNamespace(write=write_prefix)
                    raise OSError(message)

                def open_with_fault(path, mode="r", **kwargs):
                    stream = real_open(path, mode, **kwargs)
                    if path == self.output and mode == "x":
                        return failing_output(stream)
                    return stream

                argv = ["offline_qc_visual", str(self.packet), str(self.frame),
                        "--frame-number", "1", "--output", str(self.output)]
                errors = io.StringIO()
                with patch.object(Path, "open", open_with_fault), patch.object(sys, "argv", argv):
                    with redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                        offline_qc_visual.main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn(message, errors.getvalue())
                self.assertFalse(self.output.exists(), "partial report survived the failure")

                retry = self.render()
                self.assertEqual(retry.returncode, 0, retry.stderr)
                self.assertIn("</html>", self.output.read_text(encoding="utf-8"))

    def test_failed_exclusive_open_preserves_existing_output(self):
        self.make_packet()
        original = b"original report bytes\x00\xff"
        self.output.write_bytes(original)
        result = self.render()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("File exists", result.stderr)
        self.assertEqual(self.output.read_bytes(), original)

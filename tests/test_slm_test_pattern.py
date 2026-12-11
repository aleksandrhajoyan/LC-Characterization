"""Offline pattern generator checks using temporary NPY files."""

import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

import numpy as np


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "generate_slm_test_pattern.py"
MATRIX = "[[200,10,128,255],[0,1,127,129],[2,64,192,254],[3,100,250,42]]"


class SlmTestPatternTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_cli(self, output, matrix=MATRIX, width="12", height="8"):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--matrix", matrix,
             "--width", width, "--height", height, "--output", str(output)],
            capture_output=True, text=True,
        )

    def test_complete_pattern_is_reproducible(self):
        row_a = [72, 200, 72, 10, 138, 10, 0, 128, 0, 255, 127, 255]
        row_b = [128, 0, 128, 1, 129, 1, 255, 127, 255, 129, 1, 129]
        row_c = [130, 2, 130, 64, 192, 64, 64, 192, 64, 254, 126, 254]
        row_d = [131, 3, 131, 100, 228, 100, 122, 250, 122, 42, 170, 42]
        expected = np.array(
            [row_a, row_a, row_b, row_b, row_c, row_c, row_d, row_d], dtype=np.uint8,
        )
        first = self.root / "first.npy"
        second = self.root / "second.npy"
        for path in (first, second):
            result = self.run_cli(path)
            self.assertEqual(result.returncode, 0, result.stderr)
            saved = np.load(path, allow_pickle=False)
            self.assertEqual(saved.shape, (8, 12))
            self.assertEqual(saved.dtype, np.dtype(np.uint8))
            np.testing.assert_array_equal(saved, expected)
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_invalid_matrix_creates_no_output(self):
        output = self.root / "invalid.npy"
        cases = (
            ("[[", "valid JSON"),
            ("[[1,2,3,4]]", "4 rows and 4 columns"),
            (MATRIX.replace("200,", "200,42,", 1), "4 rows and 4 columns"),
            (MATRIX.replace("200", "true", 1), "integer in 0..255"),
            (MATRIX.replace("200", "200.0", 1), "integer in 0..255"),
            (MATRIX.replace("200", "-1", 1), "integer in 0..255"),
            (MATRIX.replace("200", "256", 1), "integer in 0..255"),
        )
        for matrix, diagnostic in cases:
            with self.subTest(matrix=matrix):
                result = self.run_cli(output, matrix=matrix)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(diagnostic, result.stderr)
                self.assertFalse(output.exists())

    def test_invalid_dimensions_create_no_output(self):
        output = self.root / "invalid.npy"
        for width, height in (("0", "8"), ("12", "-4"), ("10", "8"), ("12", "6")):
            with self.subTest(width=width, height=height):
                result = self.run_cli(output, width=width, height=height)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("positive integers divisible by four", result.stderr)
                self.assertFalse(output.exists())

    def test_existing_destination_is_preserved(self):
        output = self.root / "existing.npy"
        original = b"existing fixture bytes"
        output.write_bytes(original)
        result = self.run_cli(output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("output already exists", result.stderr)
        self.assertEqual(output.read_bytes(), original)

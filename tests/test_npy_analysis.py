"""Deterministic synthetic test_fixture inputs for offline image analysis."""

import hashlib
import json
import math
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from photonicsai_analyst.npy_analysis import analyze_array, analyze_npy


class ArrayAnalysisTests(unittest.TestCase):
    def test_known_uint8_non_square_metrics(self):
        image = np.array([[0, 0, 255], [255, 255, 255]], dtype=np.uint8)
        metrics = analyze_array(image)
        self.assertEqual(metrics, {
            "width_px": 3,
            "height_px": 2,
            "pixel_count": 6,
            "bit_depth": 8,
            "minimum_dn": 0,
            "maximum_dn": 255,
            "mean_dn": 170.0,
            "population_std_dn": math.sqrt(14_450),
            "zero_code_fraction": 1 / 3,
            "maximum_code_fraction": 2 / 3,
        })
        self.assertEqual(json.loads(json.dumps(metrics, allow_nan=False)), metrics)

    def test_known_uint16_values_in_both_byte_orders(self):
        for dtype in ("<u2", ">u2"):
            with self.subTest(dtype=dtype):
                image = np.array([[256, 768], [1280, 1792]], dtype=dtype)
                original = image.tobytes()
                metrics = analyze_array(image)
                self.assertEqual(metrics["bit_depth"], 16)
                self.assertEqual(metrics["minimum_dn"], 256)
                self.assertEqual(metrics["maximum_dn"], 1792)
                self.assertEqual(metrics["mean_dn"], 1024.0)
                self.assertAlmostEqual(metrics["population_std_dn"], math.sqrt(327_680))
                self.assertEqual(metrics["zero_code_fraction"], 0.0)
                self.assertEqual(metrics["maximum_code_fraction"], 0.0)
                self.assertEqual(image.tobytes(), original)
                self.assertEqual(image.dtype, np.dtype(dtype))

    def test_constant_and_endpoint_fractions(self):
        for dtype, maximum_code in ((np.uint8, 255), (np.uint16, 65_535)):
            for code in (0, maximum_code // 2, maximum_code):
                with self.subTest(dtype=dtype, code=code):
                    image = np.full((512, 512), code, dtype=dtype)
                    metrics = analyze_array(image)
                    self.assertEqual(metrics["minimum_dn"], code)
                    self.assertEqual(metrics["maximum_dn"], code)
                    self.assertEqual(metrics["mean_dn"], float(code))
                    self.assertEqual(metrics["population_std_dn"], 0.0)
                    self.assertEqual(metrics["zero_code_fraction"], float(code == 0))
                    self.assertEqual(metrics["maximum_code_fraction"], float(code == maximum_code))

    def test_rejects_invalid_dimensions(self):
        for shape in ((), (2,), (2, 2, 1), (2, 2, 3), (1, 2, 2, 1)):
            with self.subTest(shape=shape), self.assertRaisesRegex(ValueError, "two-dimensional"):
                analyze_array(np.zeros(shape, dtype=np.uint8))

    def test_rejects_empty_array(self):
        with self.assertRaisesRegex(ValueError, "nonempty"):
            analyze_array(np.empty((0, 2), dtype=np.uint8))

    def test_rejects_unsupported_dtypes(self):
        for dtype in (np.int8, np.int16, np.float32, np.uint32, np.uint64, np.bool_, object):
            with self.subTest(dtype=dtype), self.assertRaisesRegex(ValueError, "uint8 or uint16"):
                analyze_array(np.zeros((2, 2), dtype=dtype))

    def test_rejects_non_array_and_masked_samples(self):
        for image in ([[0]], np.ma.array([[0]], dtype=np.uint8, mask=[[True]])):
            with self.subTest(image=image), self.assertRaisesRegex(ValueError, "without masked"):
                analyze_array(image)


class NpyAnalysisTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix="photonicsai_test_fixture_"))
        self.path = Path(directory) / "test_fixture.npy"

    def analyze_fixture(self, **kwargs):
        return analyze_npy(self.path, data_origin="test_fixture", **kwargs)

    def write_fixture(self):
        image = np.array([[0, 1024], [65_535, 65_535]], dtype=">u2", order="F")
        np.save(self.path, image, allow_pickle=False)
        return image

    def test_hash_matches_file_and_declarations_preserve_values(self):
        image = self.write_fixture()
        original = self.path.read_bytes()
        reference = " test_fixture: synthetic array "
        report = self.analyze_fixture(source_record_ref=reference)
        self.assertEqual(report["data_origin"], "test_fixture")
        self.assertEqual(report["source_record_ref"], reference)
        self.assertEqual(report["sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(report["metrics"], analyze_array(image))
        self.assertEqual(report["metrics"]["maximum_code_fraction"], 0.5)
        self.assertEqual(report["metrics"]["zero_code_fraction"], 0.25)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)

    def test_rejects_missing_real_measurement_source_reference_before_io(self):
        for reference in (None, "", " \t"):
            with self.subTest(reference=reference), self.assertRaisesRegex(ValueError, "source_record_ref"):
                analyze_npy(self.path, data_origin="real_measurement", source_record_ref=reference)

    def test_requires_explicit_supported_origin(self):
        with self.assertRaises(TypeError):
            analyze_npy(self.path)
        with self.assertRaisesRegex(ValueError, "data_origin"):
            analyze_npy(self.path, data_origin="simulation")

    def test_rejects_object_npy_without_unpickling(self):
        np.save(self.path, np.array([[None]], dtype=object), allow_pickle=True)
        with self.assertRaisesRegex(ValueError, "allow_pickle=False"):
            self.analyze_fixture()

    def test_rejects_unsupported_npy_array(self):
        np.save(self.path, np.zeros((1, 1, 3), dtype=np.uint8), allow_pickle=False)
        with self.assertRaisesRegex(ValueError, "two-dimensional"):
            self.analyze_fixture()

    def test_rejects_malformed_truncated_and_trailing_data(self):
        self.write_fixture()
        valid = self.path.read_bytes()
        for data in (b"", b"garbage", b"\x93NUMPY", valid[:-1], valid + b"extra"):
            with self.subTest(data_size=len(data)), self.assertRaises(ValueError):
                self.path.write_bytes(data)
                self.analyze_fixture()

    def test_rejects_npz_even_with_npy_extension_and_other_extensions(self):
        archive = self.path.with_suffix(".npz")
        np.savez(archive, image=np.zeros((1, 1), dtype=np.uint8))
        with self.assertRaisesRegex(ValueError, "file path"):
            analyze_npy(archive, data_origin="test_fixture")
        self.path.write_bytes(archive.read_bytes())
        with self.assertRaisesRegex(ValueError, "signature"):
            self.analyze_fixture()
        image = self.write_fixture()
        other_extension = self.path.with_suffix(".bin")
        with other_extension.open("wb") as file:
            np.save(file, image, allow_pickle=False)
        with self.assertRaisesRegex(ValueError, "file path"):
            analyze_npy(other_extension, data_origin="test_fixture")

    def test_file_size_limit_includes_whole_npy_and_allows_exact_boundary(self):
        self.write_fixture()
        size = self.path.stat().st_size
        with patch("photonicsai_analyst.npy_analysis.MAX_NPY_FILE_BYTES", size):
            self.analyze_fixture()
        with patch("photonicsai_analyst.npy_analysis.MAX_NPY_FILE_BYTES", size - 1):
            with self.assertRaisesRegex(ValueError, "size limit"):
                self.analyze_fixture()

    def test_rejects_non_regular_file(self):
        self.path.mkdir()
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.analyze_fixture()

    def test_rejects_symlink_and_parent_reparse_point_before_open(self):
        self.write_fixture()
        real_lstat = Path.lstat
        symlink = SimpleNamespace(st_mode=stat.S_IFLNK)
        reparse = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        for component, link_info in ((self.path, symlink), (self.path.parent, reparse)):
            with self.subTest(component=component):
                def lstat(path):
                    return link_info if path == component else real_lstat(path)

                with patch.object(Path, "lstat", lstat), patch.object(Path, "open") as open_file:
                    with self.assertRaisesRegex(ValueError, "Symlinks and reparse points"):
                        self.analyze_fixture()
                    open_file.assert_not_called()

    def run_cli(self, *arguments):
        return subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_analyst.npy_analysis", str(self.path), *arguments],
            capture_output=True, text=True, check=False,
        )

    def test_cli_emits_only_json_and_leaves_fixture_bytes_unchanged(self):
        self.write_fixture()
        original = self.path.read_bytes()
        result = self.run_cli("--data-origin", "test_fixture")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(set(report), {"data_origin", "source_record_ref", "sha256", "metrics"})
        self.assertIsNone(report["source_record_ref"])
        self.assertEqual(report, self.analyze_fixture())
        self.assertEqual(self.path.read_bytes(), original)

    def test_cli_roi_reports_full_frame_and_region_endpoint_fractions(self):
        image = np.full((4, 6), 10, dtype=np.uint8)
        image[0, 0] = image[1, 2] = 0
        image[1, 3] = image[2, 4] = image[3, 5] = 255
        np.save(self.path, image, allow_pickle=False)
        original = self.path.read_bytes()
        result = self.run_cli("--data-origin", "test_fixture", "--roi", "2", "1", "3", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(report, self.analyze_fixture(roi=(2, 1, 3, 2)))
        roi = report.pop("roi")
        self.assertEqual(report, self.analyze_fixture())
        self.assertEqual((roi["x"], roi["y"]), (2, 1))
        self.assertEqual((roi["metrics"]["width_px"], roi["metrics"]["height_px"]), (3, 2))
        for metrics, count, zero, maximum in (
            (report["metrics"], 24, 2 / 24, 3 / 24),
            (roi["metrics"], 6, 1 / 6, 2 / 6),
        ):
            self.assertEqual(metrics["pixel_count"], count)
            self.assertAlmostEqual(metrics["zero_code_fraction"], zero)
            self.assertAlmostEqual(metrics["maximum_code_fraction"], maximum)
        self.assertEqual(self.path.read_bytes(), original)

    def test_roi_can_end_at_both_image_edges(self):
        self.write_fixture()
        report = self.analyze_fixture(roi=(1, 1, 1, 1))
        self.assertEqual(report["roi"]["metrics"]["pixel_count"], 1)
        self.assertEqual(report["roi"]["metrics"]["maximum_code_fraction"], 1.0)

    def test_api_rejects_invalid_roi_coordinates(self):
        self.write_fixture()
        cases = (
            ((0, 0, 1), "four integers"),
            ((0, 0, 1.0, 1), "four integers"),
            ((True, 0, 1, 1), "four integers"),
            ((0, -1, 1, 1), "nonnegative"),
            ((0, 0, 0, 1), "positive"),
            ((0, 0, 1, -1), "positive"),
            ((0, 1, 1, 2), "extends beyond"),
        )
        for roi, message in cases:
            with self.subTest(roi=roi), self.assertRaisesRegex(ValueError, message):
                self.analyze_fixture(roi=roi)

    def test_cli_rejects_invalid_roi_without_a_report(self):
        self.write_fixture()
        for roi, message in (
            (("1", "0", "2", "1"), "extends beyond the saved frame"),
            (("0.5", "0", "1", "1"), "invalid int value"),
        ):
            with self.subTest(roi=roi):
                result = self.run_cli("--data-origin", "test_fixture", "--roi", *roi)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn(message, result.stderr)

    def test_cli_rejects_missing_origin_and_source_reference(self):
        self.write_fixture()
        cases = (
            ((), "--data-origin"),
            (("--data-origin", "real_measurement"), "source_record_ref"),
        )
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()

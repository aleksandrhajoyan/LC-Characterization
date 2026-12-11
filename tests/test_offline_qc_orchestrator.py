"""Offline review packet checks using temporary synthetic inputs."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from photonicsai_orchestrator import offline_qc


class OfflineQCOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.request_path = self.root / "request.json"
        self.first = self.root / "fixture_a.npy"
        self.second = self.root / "fixture_b.npy"
        np.save(self.first, np.array([[0, 255], [255, 2]], dtype=np.uint8), allow_pickle=False)
        np.save(self.second, np.array([[1, 2], [3, 4]], dtype=np.uint8), allow_pickle=False)
        self.request = {
            "workflow_id": "fixture-review",
            "operation": "offline_frame_qc",
            "scientist": {
                "question": "Which stored endpoints do these synthetic camera frames occupy?",
                "review_criterion": "Check zero-code and maximum-code fractions for both frames.",
            },
            "experimentalist": {
                "data_description": "Two synthetic uint8 frames.",
                "known_limitations": ["No acquired measurements."],
            },
            "session_origin": "test_fixture",
            "frames": [
                {"path": self.first.name, "source_record_ref": "synthetic fixture A"},
                {"path": self.second.name, "source_record_ref": "synthetic fixture B"},
            ],
        }

    def write_request(self):
        self.request_path.write_text(json.dumps(self.request), encoding="utf-8")

    def cli(self, module, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", module, *args],
            cwd=self.root.parent, capture_output=True,
        )

    def test_explicit_roi_without_coordinates_returns_clarification(self):
        self.request["analysis_scope"] = "roi"
        self.write_request()
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["offline_qc", str(self.request_path)]), \
                patch.object(offline_qc.subprocess, "run") as analyst, \
                redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(offline_qc.main(), 0)
        analyst.assert_not_called()
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(json.loads(stdout.getvalue()), {
            "workflow_id": self.request["workflow_id"],
            "operation": "offline_frame_qc",
            "status": "needs_clarification",
            "missing_field": "roi",
            "message": "Provide x, y, width and height in saved-array coordinates.",
        })

    def test_review_packet_matches_direct_analyst_from_another_directory(self):
        self.request["scientist"]["question"] = "What are the first-order SLM ROI metrics?"
        direct = self.cli(
            "photonicsai_analyst.frame_qc_workflow", "test_fixture",
            "--frame", str(self.first), "synthetic fixture A",
            "--frame", str(self.second), "synthetic fixture B",
        )
        self.assertEqual(direct.returncode, 0, direct.stderr)
        expected = {
            "workflow_id": self.request["workflow_id"],
            "operation": "offline_frame_qc",
            "status": "awaiting_human_review",
            "supplied_input": {role: self.request[role] for role in ("scientist", "experimentalist")},
            "computed_output": {"analyst_report": json.loads(direct.stdout)},
        }
        for scope_fields in ({}, {"analysis_scope": "full_frame"}):
            with self.subTest(scope_fields=scope_fields), patch.dict(self.request, scope_fields):
                self.write_request()
                run = self.cli("photonicsai_orchestrator.offline_qc", str(self.request_path))
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stderr, b"")
                self.assertEqual(json.loads(run.stdout), expected)

    def test_legacy_and_explicit_roi_match_direct_analyst_for_ordered_dataset_frames(self):
        dataset = self.root / "dataset"
        dataset.mkdir()
        for path in (self.first, self.second):
            path.rename(dataset / path.name)
        self.request["roi"] = {"x": 0, "y": 0, "width": 2, "height": 1}
        self.request["experimentalist"]["known_limitations"].append("No optical registration evidence.")
        direct = self.cli(
            "photonicsai_analyst.frame_qc_workflow", "test_fixture", "--roi", "0", "0", "2", "1",
            "--frame", str(dataset / self.first.name), "synthetic fixture A",
            "--frame", str(dataset / self.second.name), "synthetic fixture B",
        )
        self.assertEqual(direct.returncode, 0, direct.stderr)
        report = json.loads(direct.stdout)
        metrics = report["frames"][0]["roi"]["metrics"]
        self.assertEqual(metrics["pixel_count"], 2)
        self.assertEqual(metrics["zero_code_fraction"], 0.5)
        self.assertEqual(metrics["maximum_code_fraction"], 0.5)
        expected = {
            "workflow_id": self.request["workflow_id"],
            "operation": "offline_frame_qc",
            "status": "awaiting_human_review",
            "supplied_input": {role: self.request[role] for role in ("scientist", "experimentalist")},
            "computed_output": {"analyst_report": report},
        }
        for scope_fields in ({}, {"analysis_scope": "roi"}):
            with self.subTest(scope_fields=scope_fields), patch.dict(self.request, scope_fields):
                self.write_request()
                run = self.cli(
                    "photonicsai_orchestrator.offline_qc", str(self.request_path),
                    "--data-root", str(dataset),
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stderr, b"")
                if scope_fields:
                    expected["interpretation_limit"] = (
                        "Saved-array coordinates define the pixel population for numerical QC. "
                        "Identifying the physical first-order SLM image requires independent "
                        "registration evidence."
                    )
                self.assertEqual(json.loads(run.stdout), expected)

    def assert_rejected_before_analysis(self, message, *options):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["offline_qc", str(self.request_path), *options]), \
                patch.object(offline_qc.subprocess, "run") as analyst, \
                redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            offline_qc.main()
        analyst.assert_not_called()
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn(message, stderr.getvalue())

    def test_incomplete_explicit_roi_still_validates_schema_provenance_and_paths(self):
        self.request["analysis_scope"] = "roi"
        self.request["session_origin"] = "historical_measurement"
        frame = self.request["frames"][0]
        for record, changes, message in (
            (self.request, {"approval": True}, "unrecognized field 'approval'"),
            (frame, {"source_record_ref": None}, "frames[0].source_record_ref"),
            (frame, {"path": "../outside.npy"}, "cannot contain parent traversal"),
            (frame, {"path": "missing.npy"}, "frames[0].path"),
        ):
            with self.subTest(changes=changes), patch.dict(record, changes):
                self.write_request()
                self.assert_rejected_before_analysis(message)

    def test_invalid_analysis_scope_is_rejected_before_analysis(self):
        for scope in (None, "", "ROI", "auto", True, [], {}):
            with self.subTest(scope=scope):
                self.request["analysis_scope"] = scope
                self.write_request()
                self.assert_rejected_before_analysis("analysis_scope must be 'full_frame' or 'roi'")

    def test_explicit_full_frame_with_roi_is_rejected_before_analysis(self):
        self.request["analysis_scope"] = "full_frame"
        for roi in (None, {"x": 0, "y": 0, "width": 2, "height": 1}):
            with self.subTest(roi=roi):
                self.request["roi"] = roi
                self.write_request()
                self.assert_rejected_before_analysis("'full_frame' cannot be combined with a roi field")

    def test_invalid_session_roi_is_rejected_before_analysis(self):
        roi = {"x": 0, "y": 0, "width": 2, "height": 1}
        invalid_rois = (
            (None, "roi must be a JSON object"),
            ({"x": 0, "y": 0, "width": 2}, "roi is missing required field 'height'"),
            ({**roi, "extra": 1}, "roi has unrecognized field 'extra'"),
            ({**roi, "x": True}, "roi.x must be an integer"),
            ({**roi, "width": 2.0}, "roi.width must be an integer"),
            ({**roi, "y": -1}, "roi origins must be nonnegative and sizes must be positive"),
            ({**roi, "height": 0}, "roi origins must be nonnegative and sizes must be positive"),
        )
        for scope_fields in ({}, {"analysis_scope": "roi"}):
            for value, message in invalid_rois:
                with self.subTest(scope_fields=scope_fields, roi=value), \
                        patch.dict(self.request, {**scope_fields, "roi": value}):
                    self.write_request()
                    self.assert_rejected_before_analysis(message)

    def test_per_frame_roi_is_rejected_before_analysis(self):
        self.request["roi"] = {"x": 0, "y": 0, "width": 2, "height": 1}
        self.request["frames"][1]["roi"] = {"x": 1, "y": 0, "width": 1, "height": 1}
        self.write_request()
        self.assert_rejected_before_analysis("frames[1] has unrecognized field 'roi'")

    def test_roi_exceeding_second_frame_produces_no_review_packet(self):
        self.request["roi"] = {"x": 0, "y": 1, "width": 2, "height": 1}
        self.write_request()
        np.save(self.second, np.array([[1, 2]], dtype=np.uint8), allow_pickle=False)
        run = self.cli("photonicsai_orchestrator.offline_qc", str(self.request_path))
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, b"")
        self.assertIn(b"Analyst exited 2", run.stderr)
        self.assertIn(b"fixture_b.npy: ROI extends beyond the saved frame", run.stderr)

    def test_separate_root_matches_direct_analyst_for_relative_and_absolute_frames(self):
        dataset = self.root / "dataset"
        dataset.mkdir()
        first = self.first.rename(dataset / self.first.name)
        second = self.second.rename(dataset / self.second.name)
        self.request["frames"][1]["path"] = str(second)
        self.write_request()
        # The CLI starts in self.root.parent, which also anchors a relative --data-root.
        run = self.cli(
            "photonicsai_orchestrator.offline_qc", str(self.request_path),
            "--data-root", str(dataset.relative_to(self.root.parent)),
        )
        direct = self.cli(
            "photonicsai_analyst.frame_qc_workflow", "test_fixture",
            "--frame", str(first), "synthetic fixture A",
            "--frame", str(second), "synthetic fixture B",
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(direct.returncode, 0, direct.stderr)
        packet = json.loads(run.stdout)
        self.assertEqual(packet["status"], "awaiting_human_review")
        self.assertEqual(packet["computed_output"]["analyst_report"], json.loads(direct.stdout))

    def test_similarly_named_sibling_is_rejected_without_inspection_or_analysis(self):
        dataset = self.root / "dataset"
        sibling = self.root / "dataset-other"
        dataset.mkdir()
        sibling.mkdir()
        self.first.rename(dataset / self.first.name)
        outside = self.second.rename(sibling / self.second.name)
        self.request["frames"][1]["path"] = str(outside)
        self.write_request()
        real_lstat = Path.lstat

        def lstat(path):
            self.assertFalse(path.is_relative_to(sibling), f"inspected outside path {path}")
            return real_lstat(path)

        with patch.object(Path, "lstat", lstat):
            self.assert_rejected_before_analysis(
                "frames[1].path is outside data root", "--data-root", str(dataset),
            )

    def test_json_cannot_select_data_root(self):
        self.request["data_root"] = str(self.root.parent)
        self.write_request()
        self.assert_rejected_before_analysis("unrecognized field 'data_root'")

    def test_rejects_links_and_reparse_points_before_inspecting_descendants(self):
        dataset = self.root / "dataset"
        nested = dataset / "nested"
        nested.mkdir(parents=True)
        first = self.first.rename(dataset / self.first.name)
        second = self.second.rename(nested / self.second.name)
        self.request["frames"][1]["path"] = str(second.relative_to(dataset))
        self.write_request()
        real_lstat = Path.lstat
        for component, info, label in (
            (dataset, SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400), "data root"),
            (nested, SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400), "frames[1].path"),
            (first, SimpleNamespace(st_mode=stat.S_IFLNK), "frames[0].path"),
        ):
            with self.subTest(component=component):
                def lstat(path):
                    if path == component:
                        return info
                    self.assertNotIn(component, path.parents)
                    return real_lstat(path)

                with patch.object(Path, "lstat", lstat):
                    self.assert_rejected_before_analysis(
                        f"{label} contains a symlink or reparse point", "--data-root", str(dataset),
                    )

    def test_missing_second_frame_is_rejected_before_analysis(self):
        self.second.unlink()
        self.write_request()
        self.assert_rejected_before_analysis("frames[1].path")

    def test_missing_role_field_is_rejected_before_analysis(self):
        del self.request["scientist"]["review_criterion"]
        self.write_request()
        self.assert_rejected_before_analysis("missing required field 'review_criterion'")

    def test_unsupported_operation_is_rejected_before_analysis(self):
        self.request["operation"] = "capture"
        self.write_request()
        self.assert_rejected_before_analysis("unsupported operation")

    def test_unknown_control_fields_are_rejected_at_each_level(self):
        for record, key in (
            (self.request, "approval"),
            (self.request["experimentalist"], "hardware_action"),
            (self.request["frames"][1], "command"),
        ):
            with self.subTest(field=key):
                record[key] = "attempted control"
                self.write_request()
                self.assert_rejected_before_analysis(f"unrecognized field {key!r}")
                del record[key]

    def test_missing_measurement_reference_is_rejected_before_analysis(self):
        self.request["session_origin"] = "historical_measurement"
        del self.request["frames"][1]["source_record_ref"]
        self.write_request()
        self.assert_rejected_before_analysis("frames[1].source_record_ref")

    def test_invalid_second_frame_produces_no_review_packet(self):
        self.write_request()
        self.second.write_bytes(b"invalid synthetic fixture")
        run = self.cli("photonicsai_orchestrator.offline_qc", str(self.request_path))
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, b"")
        self.assertIn(b"Analyst exited 2", run.stderr)
        self.assertIn(b"fixture_b.npy", run.stderr)
        self.assertIn(b"Expected a NumPy .npy file signature", run.stderr)

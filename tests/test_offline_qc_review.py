"""Exercise human decisions on saved packets from the published workflow."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MODULE = "photonicsai_orchestrator.offline_qc_review"
RATIONALE = "  [TEST ONLY] Accept the numerical saved-array ROI result.\nOptical registration remains unresolved.  "


class OfflineQCReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "photonicsai_orchestrator.offline_qc_handoff", "--scripted-c33a"],
            cwd=ROOT / "src", capture_output=True, check=True,
        )
        cls.packet_bytes = b"\xef\xbb\xbf" + result.stdout + b"\r\n "

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.packet = self.root / "saved packet.json"
        self.packet.write_bytes(self.packet_bytes)
        self.output = self.root / "human review.json"

    def args(self, decision, rationale, output):
        flags = [] if decision is None else ["--decision", decision]
        return [str(self.packet), *flags, "--rationale", rationale, "--output", str(output)]

    def invoke(self, decision="accept", rationale=RATIONALE, output=None):
        return subprocess.run(
            [sys.executable, "-B", "-m", MODULE, *self.args(decision, rationale, output or self.output)],
            cwd=ROOT / "src", capture_output=True, text=True, encoding="utf-8",
        )

    def assert_rejected(self, result, diagnostic):
        self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
        self.assertIn(diagnostic, result.stderr)

    def assert_packet_rejected(self, packet, diagnostic, output):
        data = json.dumps(packet).encode("utf-8")
        self.packet.write_bytes(data)
        result = self.invoke(output=output)
        self.assertEqual(self.packet.read_bytes(), data)
        self.assert_rejected(result, diagnostic)
        self.assertFalse(output.exists())

    def test_accept_binds_exact_saved_bytes_and_preserves_rationale(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.output.read_bytes()), {
            "workflow_id": "scripted-c33a",
            "packet_sha256": hashlib.sha256(self.packet_bytes).hexdigest(),
            "decision": "accept",
            "rationale": RATIONALE,
        })
        self.assertEqual(self.packet.read_bytes(), self.packet_bytes)

    def test_request_revision_preserves_the_requested_correction(self):
        rationale = "[TEST ONLY] State the denominator for the saved-array ROI fraction."
        result = self.invoke("request_revision", rationale)
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(self.output.read_bytes())
        self.assertEqual((record["decision"], record["rationale"]), ("request_revision", rationale))
        self.assertEqual(record["packet_sha256"], hashlib.sha256(self.packet_bytes).hexdigest())
        self.assertEqual(self.packet.read_bytes(), self.packet_bytes)

    def test_decision_and_nonblank_rationale_are_required(self):
        for decision, rationale, diagnostic in (
            (None, RATIONALE, "--decision"),
            ("reject", RATIONALE, "invalid choice"),
            ("accept", " \t\n", "rationale must be a nonblank string"),
        ):
            with self.subTest(decision=decision, rationale=rationale):
                self.assert_rejected(self.invoke(decision, rationale), diagnostic)
                self.assertFalse(self.output.exists())

    def test_rejects_ineligible_or_malformed_packets(self):
        eligible = json.loads(self.packet_bytes)
        report = eligible["computed_output"]["analyst_report"]
        incomplete_frame = {**report["frames"][0], "metrics": {}}
        cases = (
            ({**eligible, "status": "needs_clarification"}, "awaiting_human_review"),
            ({**eligible, "operation": "other"}, "offline_frame_qc"),
            ({**eligible, "workflow_id": " "}, "workflow_id"),
            ({**eligible, "supplied_input": {}}, "supplied_input"),
            ({**eligible, "computed_output": {}}, "analyst_report"),
            ({**eligible, "computed_output": {"analyst_report": {"session_origin": "test_fixture", "frames": []}}},
             "frames"),
            ({**eligible, "computed_output": {"analyst_report": {**report, "frames": [incomplete_frame]}}}, "metrics"),
        )
        for packet, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.packet.write_text(json.dumps(packet), encoding="utf-8")
                self.assert_rejected(self.invoke(), diagnostic)
                self.assertFalse(self.output.exists())
        for data in (b"{", b'{"status": "awaiting_human_review", "status": "needs_clarification"}'):
            with self.subTest(data=data):
                self.packet.write_bytes(data)
                self.assert_rejected(self.invoke(), "packet")
                self.assertFalse(self.output.exists())

    def test_rejects_inconsistent_frame_and_roi_metrics(self):
        cases = (
            ("metrics", "width_px", 0, "width_px must be a positive integer"),
            ("metrics", "height_px", 4.0, "height_px must be a positive integer"),
            ("metrics", "pixel_count", 24.0, "pixel_count must be a positive integer"),
            ("metrics", "pixel_count", 23, "pixel_count must equal width_px * height_px"),
            ("metrics", "zero_code_fraction", -0.01, "zero_code_fraction must be in [0, 1]"),
            ("metrics", "maximum_code_fraction", 1.01, "maximum_code_fraction must be in [0, 1]"),
            ("roi.metrics", "width_px", -1, "width_px must be a positive integer"),
            ("roi.metrics", "height_px", 2.5, "height_px must be a positive integer"),
            ("roi.metrics", "pixel_count", 5, "pixel_count must equal width_px * height_px"),
            ("roi.metrics", "zero_code_fraction", 1.01, "zero_code_fraction must be in [0, 1]"),
            ("roi.metrics", "maximum_code_fraction", -0.01, "maximum_code_fraction must be in [0, 1]"),
        )
        for index, (scope, key, value, diagnostic) in enumerate(cases):
            with self.subTest(scope=scope, key=key, value=value):
                packet = json.loads(self.packet_bytes)
                frame, = packet["computed_output"]["analyst_report"]["frames"]
                metrics = frame["metrics"] if scope == "metrics" else frame["roi"]["metrics"]
                metrics[key] = value
                self.assert_packet_rejected(packet, f".{scope}.{diagnostic}", self.root / f"metrics-{index}.json")

    def test_rejects_roi_past_either_edge_of_full_frame(self):
        for key, value in (("x", 4), ("y", 3)):
            with self.subTest(key=key):
                packet = json.loads(self.packet_bytes)
                frame, = packet["computed_output"]["analyst_report"]["frames"]
                frame["roi"][key] = value
                self.assert_packet_rejected(packet, "roi extends beyond the full frame", self.root / f"roi-{key}.json")

    def test_rejects_missing_measurement_reference_or_incompatible_frame_origin(self):
        cases = (
            ("historical_measurement", {"data_origin": "real_measurement"}, "source_record_ref must be a nonblank"),
            ("own_measurement", {"source_record_ref": " \t"}, "source_record_ref must be a nonblank"),
            ("own_measurement", {"source_record_ref": None}, "source_record_ref must be a nonblank"),
            ("historical_measurement", {"source_record_ref": "Study A", "data_origin": "test_fixture"},
             "data_origin must be 'real_measurement'"),
            ("test_fixture", {"data_origin": "real_measurement"}, "data_origin must be 'test_fixture'"),
            ("test_fixture", {"data_origin": None}, "data_origin must be 'test_fixture'"),
        )
        for index, (origin, fields, diagnostic) in enumerate(cases):
            with self.subTest(origin=origin, fields=fields):
                packet = json.loads(self.packet_bytes)
                report = packet["computed_output"]["analyst_report"]
                report["session_origin"] = origin
                frame, = report["frames"]
                frame.pop("data_origin")
                frame.pop("source_record_ref")
                report["frames"] = [{**frame, "source_record_ref": "First frame record"}, {**frame, **fields}]
                self.assert_packet_rejected(packet, f"frames[1].{diagnostic}", self.root / f"provenance-{index}.json")

    def test_fixture_and_legacy_provenance_still_allow_review_without_frame_files(self):
        cases = (
            ("test_fixture", {}, "accept"),
            ("test_fixture", {"data_origin": "test_fixture", "source_record_ref": None}, "request_revision"),
            ("historical_measurement", {"source_record_ref": "Study A"}, "request_revision"),
            ("own_measurement", {"data_origin": "real_measurement", "source_record_ref": "Lab record"}, "accept"),
        )
        for index, (origin, fields, decision) in enumerate(cases):
            with self.subTest(origin=origin, fields=fields, decision=decision):
                packet = json.loads(self.packet_bytes)
                report = packet["computed_output"]["analyst_report"]
                report["session_origin"] = origin
                frame, = report["frames"]
                frame.pop("data_origin")
                frame.pop("source_record_ref")
                frame.update(fields, path=str(self.root / "unavailable.npy"))
                frame["roi"].update(x=3, y=2)
                self.packet.write_text(json.dumps(packet), encoding="utf-8")
                output = self.root / f"legacy-{index}.json"
                result = self.invoke(decision, "[TEST ONLY] Optical registration remains unresolved.", output)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(output.read_bytes())["decision"], decision)

    def test_existing_output_and_packet_path_are_protected(self):
        existing = b"previous human review\n"
        self.output.write_bytes(existing)
        for path in (self.output, self.packet):
            with self.subTest(path=path):
                self.assert_rejected(self.invoke(output=path), "output already exists")
        self.assertEqual(self.output.read_bytes(), existing)
        self.assertEqual(self.packet.read_bytes(), self.packet_bytes)
        self.assertEqual(set(self.root.iterdir()), {self.packet, self.output})

    def test_partial_write_leaves_no_final_or_temporary_record(self):
        open_temporary = tempfile.NamedTemporaryFile

        def fail_after_prefix(*args, **kwargs):
            stream = open_temporary(*args, **kwargs)
            write = stream.write

            def fail(text):
                write(text[:6])
                raise OSError("injected partial write")

            stream.write = fail
            return stream

        stdout, stderr = StringIO(), StringIO()
        with (
            patch.object(sys, "argv", [MODULE, *self.args("accept", RATIONALE, self.output)]),
            patch.object(tempfile, "NamedTemporaryFile", side_effect=fail_after_prefix),
            redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped,
        ):
            runpy.run_module(MODULE, run_name="__main__")
        self.assertEqual((stopped.exception.code, stdout.getvalue()), (2, ""))
        self.assertIn("injected partial write", stderr.getvalue())
        self.assertEqual(set(self.root.iterdir()), {self.packet})
        self.assertEqual(self.packet.read_bytes(), self.packet_bytes)

"""Exercise the synthetic Responses API CLI with fake HTTP."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, call, patch

from photonicsai_orchestrator.knowledge_catalogue import get_topic, list_topics


ROOT = Path(__file__).resolve().parents[1]
MODULE = "photonicsai_orchestrator.offline_qc_responses"
KEY = "fake-c40a-test-key"
TOPIC = {"topic_id": "saved-array-roi-registration"}
SCIENTIST = {
    "question": "How many pixels in fixture A's saved-array ROI have code 255?",
    "review_criterion": "Review the saved array. Optical registration evidence is unavailable.",
}
EXPERIMENTALIST = {
    "data_description": "Fixture A is a synthetic Mono8 array with a saved-array rectangle.",
    "known_limitations": ["No independent acquisition, display-state, or optical registration evidence."],
}


def response(record):
    return Mock(status=200, read=Mock(return_value=json.dumps({
        "model": "gpt-4.1-mini-2025-04-14",
        "status": "completed",
        "usage": {"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
        "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(record)}]}],
    }).encode("utf-8")))


class OfflineQCResponsesTests(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(tempfile.TemporaryDirectory())) / "operator output"
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.connection = self.https.return_value
        self.analyst = self.enterContext(patch.object(subprocess, "run", wraps=subprocess.run))

    def invoke(self, *flags):
        stdout = StringIO()
        stderr = StringIO()
        argv = [MODULE, "--output-dir", str(self.output), *flags]
        with (
            patch.object(sys, "argv", argv), patch.dict(os.environ, {"OPENAI_API_KEY": KEY}),
            redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped,
        ):
            runpy.run_module(MODULE, run_name="__main__")
        self.assertNotIn(KEY, stdout.getvalue() + stderr.getvalue())
        return stopped.exception.code, stdout.getvalue(), stderr.getvalue()

    def run_report(self, expected_code):
        code, stdout, stderr = self.invoke("--live")
        self.assertEqual((code, stderr), (expected_code, ""))
        report = json.loads(stdout)
        directory = Path(report["run_directory"])
        self.assertEqual(directory.parent, self.output)
        self.assertEqual(report, json.loads((directory / "stage_report.json").read_bytes()))
        for artifact in directory.iterdir():
            self.assertNotIn(KEY.encode(), artifact.read_bytes())
        return directory, report

    def fail_artifact_save(self, identifying_field, *, on_close=False):
        open_file = io.open

        def open_with_failure(file, mode="r", *args, **kwargs):
            stream = open_file(file, mode, *args, **kwargs)
            if mode != "w" or not Path(file).is_relative_to(self.output):
                return stream
            partial = False

            def write(text):
                nonlocal partial
                if identifying_field not in json.loads(text):
                    return stream.write(text)
                stream.buffer.write(text.encode("utf-8")[:6])
                partial = True
                if not on_close:
                    raise OSError("injected partial write")
                return len(text)

            def exit_stream(*exc):
                stream.__exit__(*exc)
                if on_close and partial:
                    raise OSError("injected close failure")

            wrapped = MagicMock(wraps=stream)
            wrapped.write.side_effect = write
            wrapped.__enter__.return_value = wrapped
            wrapped.__exit__.side_effect = exit_stream
            return wrapped

        return patch("io.open", side_effect=open_with_failure)

    def test_help_and_missing_opt_in_never_read_key_or_attempt_http(self):
        environ_type = type(os.environ)
        with patch.object(environ_type, "__getitem__", autospec=True, side_effect=environ_type.__getitem__) as read:
            with patch.object(sys, "argv", [MODULE, "--help"]), redirect_stdout(StringIO()) as help_text:
                with self.assertRaises(SystemExit) as stopped:
                    runpy.run_module(MODULE, run_name="__main__")
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn("--live", help_text.getvalue())
            with (
                patch.object(sys, "argv", [MODULE, "--output-dir", str(self.output)]),
                redirect_stderr(StringIO()) as stderr, self.assertRaises(SystemExit) as stopped,
            ):
                runpy.run_module(MODULE, run_name="__main__")
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("--live", stderr.getvalue())
        self.assertFalse(any(call.args[1] == "OPENAI_API_KEY" for call in read.call_args_list))
        self.https.assert_not_called()
        self.analyst.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_three_strict_responses_reach_local_review_and_preserve_evidence(self):
        self.connection.getresponse.side_effect = [response(record) for record in (TOPIC, SCIENTIST, EXPERIMENTALIST)]
        directory, report = self.run_report(0)
        self.assertEqual((report["http_attempts"], report["http_completed"]), (3, 3))
        self.assertEqual(report["outcome"], "completed")
        self.assertEqual(report["qc_status"], "awaiting_human_review")
        self.assertEqual(self.https.call_args_list, [call("api.openai.com", timeout=90)] * 3)
        self.assertEqual(self.connection.request.call_count, 3)

        schemas = {
            "scientist_topic_selection": {"topic_id": {"type": "string"}},
            "scientist_role_record": {"question": {"type": "string"}, "review_criterion": {"type": "string"}},
            "experimentalist_role_record": {
                "data_description": {"type": "string"},
                "known_limitations": {"type": "array", "items": {"type": "string"}},
            },
        }
        role_inputs = []
        for stage, (name, properties), request in zip(report["stages"], schemas.items(),
                                                      self.connection.request.call_args_list, strict=True):
            self.assertEqual(stage["stage"], name)
            self.assertIs(stage["accepted_by_workflow"], True)
            self.assertEqual(request.args, ("POST", "/v1/responses"))
            self.assertEqual(request.kwargs["headers"]["Authorization"], f"Bearer {KEY}")
            payload = json.loads(request.kwargs["body"])
            self.assertEqual(payload["model"], "gpt-4.1-mini")
            self.assertIs(payload["store"], False)
            self.assertEqual(payload["tools"], [])
            self.assertEqual(payload["max_output_tokens"], 512)
            self.assertEqual(payload["text"]["format"], {
                "type": "json_schema", "name": name, "strict": True,
                "schema": {"type": "object", "properties": properties,
                           "required": list(properties), "additionalProperties": False},
            })
            if name != "scientist_topic_selection":
                role = name.removesuffix("_role_record").upper()
                prompt = ROOT / "docs" / "roles" / f"{role}_OFFLINE_QC.md"
                self.assertEqual(payload["instructions"], prompt.read_bytes().decode("utf-8"))
            role_inputs.append(json.loads(payload["input"]))

        self.assertEqual(role_inputs[0]["topics"], list_topics())
        self.assertEqual(role_inputs[1]["selected_topic"], get_topic(TOPIC["topic_id"]))
        self.assertEqual(role_inputs[2]["scientist"], SCIENTIST)
        self.analyst.assert_called_once()
        self.assertNotIn("OPENAI_API_KEY", self.analyst.call_args.kwargs["env"])
        self.assertNotIn(KEY, self.analyst.call_args.kwargs["env"].values())

        packet = json.loads((directory / "review_packet.json").read_bytes())
        self.assertEqual(packet["status"], "awaiting_human_review")
        self.assertEqual(packet["supplied_input"], {"scientist": SCIENTIST, "experimentalist": EXPERIMENTALIST})
        analyst = packet["computed_output"]["analyst_report"]
        self.assertEqual(analyst["session_origin"], "test_fixture")
        frame, = analyst["frames"]
        fixture = (directory / "fixture_a.npy").read_bytes()
        self.assertEqual(frame["sha256"], hashlib.sha256(fixture).hexdigest())
        self.assertEqual(frame["source_record_ref"], "synthetic fixture A")
        self.assertEqual((frame["roi"]["x"], frame["roi"]["y"]), (2, 1))
        for metrics, maximum, total in ((frame["roi"]["metrics"], 2, 6), (frame["metrics"], 3, 24)):
            self.assertEqual(metrics["pixel_count"], total)
            self.assertEqual(metrics["maximum_dn"], 255)
            self.assertEqual(metrics["maximum_code_fraction"], maximum / total)

        evidence = {path.name: path.read_bytes() for path in directory.iterdir()}
        self.connection.getresponse.side_effect = [response(record) for record in (TOPIC, SCIENTIST, EXPERIMENTALIST)]
        later_directory, _ = self.run_report(0)
        self.assertNotEqual(later_directory, directory)
        self.assertEqual({path.name: path.read_bytes() for path in directory.iterdir()}, evidence)

    def test_http_failure_stops_without_retry_and_saves_stage_report(self):
        self.connection.getresponse.side_effect = [response(TOPIC), Mock(status=503)]
        directory, report = self.run_report(1)
        self.assertEqual((report["http_attempts"], report["http_completed"]), (2, 2))
        self.assertEqual(report["outcome"], "stopped")
        self.assertIn("HTTP 503", report["diagnostic"])
        self.assertEqual(report["stages"][-1]["http_status"], 503)
        self.assertEqual(self.connection.request.call_count, 2)
        self.analyst.assert_not_called()
        self.assertTrue((directory / "fixture_a.npy").is_file())
        self.assertFalse((directory / "review_packet.json").exists())

    def test_invalid_experimentalist_stops_before_analyst_and_saves_stage_report(self):
        invalid = {**EXPERIMENTALIST, "known_limitations": [" "]}
        self.connection.getresponse.side_effect = [response(record) for record in (TOPIC, SCIENTIST, invalid)]
        directory, report = self.run_report(1)
        self.assertEqual(report["http_attempts"], 3)
        self.assertEqual(report["outcome"], "stopped")
        self.assertIn("Experimentalist record validation", report["stopped_at"])
        self.assertIn("experimentalist.known_limitations[0] must be a nonblank string", report["diagnostic"])
        self.analyst.assert_not_called()
        self.assertFalse((directory / "review_packet.json").exists())

    def test_credential_echo_stops_before_handoff_can_write_the_role_record(self):
        echoed_record = {**EXPERIMENTALIST, "data_description": KEY}
        echoed_response = response(echoed_record)
        echoed_response.read.return_value = echoed_response.read.return_value.replace(
            KEY.encode(), rb"\\u0066ake-c40a-test-key",
        )
        self.connection.getresponse.side_effect = [response(TOPIC), response(SCIENTIST), echoed_response]
        with patch.object(Path, "write_text", autospec=True, side_effect=Path.write_text) as write:
            directory, report = self.run_report(1)
        self.assertIn("credential", report["diagnostic"].lower())
        self.assertFalse(any(call.args[0].name == "request.json" for call in write.call_args_list))
        self.analyst.assert_not_called()
        self.assertFalse((directory / "review_packet.json").exists())

    def test_partial_packet_write_leaves_only_fixture_and_storage_failure_report(self):
        self.connection.getresponse.side_effect = [response(record) for record in (TOPIC, SCIENTIST, EXPERIMENTALIST)]
        with self.fail_artifact_save("supplied_input"):
            directory, report = self.run_report(1)
        self.assertEqual(report["outcome"], "stopped")
        self.assertEqual(report["stopped_at"], "review packet storage")
        self.assertEqual(report["diagnostic"], "OSError")
        self.assertNotIn("packet", report)
        self.assertEqual({path.name: path.stat().st_size for path in directory.iterdir()
                          if path.name not in {"fixture_a.npy", "stage_report.json"}}, {})
        self.assertTrue((directory / "fixture_a.npy").is_file())

    def test_stage_report_close_failure_keeps_complete_review_packet(self):
        self.connection.getresponse.side_effect = [response(record) for record in (TOPIC, SCIENTIST, EXPERIMENTALIST)]
        with self.fail_artifact_save("run_directory", on_close=True):
            code, stdout, stderr = self.invoke("--live")
        self.assertEqual((code, stdout), (2, ""))
        self.assertIn("Cannot save the stage report (OSError).", stderr)
        directory, = self.output.iterdir()
        packet = json.loads((directory / "review_packet.json").read_bytes())
        self.assertEqual(packet["status"], "awaiting_human_review")
        self.assertEqual(packet["supplied_input"], {"scientist": SCIENTIST, "experimentalist": EXPERIMENTALIST})
        self.assertEqual({path.name: path.stat().st_size for path in directory.iterdir()
                          if path.name not in {"fixture_a.npy", "review_packet.json"}}, {})
        self.assertTrue((directory / "fixture_a.npy").is_file())

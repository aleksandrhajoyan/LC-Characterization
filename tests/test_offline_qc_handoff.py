"""Exercise the scripted role handoff and existing offline QC packet."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from photonicsai_orchestrator import offline_qc
from photonicsai_orchestrator.offline_qc_handoff import run_handoff


ROOT = Path(__file__).resolve().parents[1]
MODULE = "photonicsai_orchestrator.offline_qc_handoff"
QUESTION = "What can the saved array establish?"
EVIDENCE = "  Synthetic pixels. The physical registration is unknown.\n"
SCIENTIST = {
    "question": "Which stored endpoints are occupied in the supplied rectangle?",
    "review_criterion": "  Compare stored pixels only.\n",
}
EXPERIMENTALIST = {
    "data_description": "  Saved synthetic frame. ",
    "known_limitations": ["Registration evidence is unavailable.\n"],
}


class OfflineQCHandoffTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        frame = self.root / "test.npy"
        np.save(frame, np.array([[0, 255]], dtype=np.uint8), allow_pickle=False)
        self.operator_facts = {
            "workflow_id": "handoff-test",
            "session_origin": "test_fixture",
            "frames": [{"path": frame.name, "source_record_ref": "  Operator's fixture  "}],
            "analysis_scope": "roi",
            "roi": {"x": 1, "y": 0, "width": 1, "height": 1},
        }

    def handoff(self, scientist_respond, experimentalist_respond):
        return run_handoff(
            QUESTION, EVIDENCE, self.operator_facts,
            data_root=self.root,
            scientist_respond=scientist_respond,
            experimentalist_respond=experimentalist_respond,
        )

    def test_scripted_cli_returns_c33a_review_packet(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", MODULE, "--scripted-c33a"],
            cwd=ROOT / "src", capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        packet = json.loads(result.stdout)
        self.assertEqual(packet["status"], "awaiting_human_review")

        state = (ROOT / "CURRENT_STATE.md").read_text(encoding="utf-8")
        documented_records = state.split("The packet carried these role records under `supplied_input`.", 1)[1]
        expected = json.loads(documented_records.split("```json\n", 1)[1].split("\n```", 1)[0])
        self.assertEqual(packet["supplied_input"], expected)

        report = packet["computed_output"]["analyst_report"]
        self.assertEqual(report["session_origin"], "test_fixture")
        frame, = report["frames"]
        self.assertEqual(frame["source_record_ref"], "synthetic fixture A")
        roi = frame["roi"]
        self.assertEqual((roi["x"], roi["y"]), (2, 1))
        self.assertEqual((roi["metrics"]["width_px"], roi["metrics"]["height_px"]), (3, 2))
        for metrics, count, fraction in ((roi["metrics"], 6, 2 / 6), (frame["metrics"], 24, 3 / 24)):
            self.assertEqual(metrics["bit_depth"], 8)
            self.assertEqual(metrics["maximum_dn"], 255)
            self.assertEqual(metrics["pixel_count"], count)
            self.assertEqual(metrics["maximum_code_fraction"], fraction)

    def test_experimentalist_receives_actual_scientist_record_and_operator_facts(self):
        scientist = Mock(side_effect=['{"topic_id":"saved-array-roi-registration"}', json.dumps(SCIENTIST)])
        experimentalist = Mock(return_value=json.dumps(EXPERIMENTALIST))
        original_facts = deepcopy(self.operator_facts)
        packet = self.handoff(scientist, experimentalist)

        self.assertEqual(scientist.call_count, 2)
        experimentalist.assert_called_once()
        prompt, input_json = experimentalist.call_args.args
        self.assertEqual(prompt, (ROOT / "docs/roles/EXPERIMENTALIST_OFFLINE_QC.md").read_bytes().decode("utf-8"))
        self.assertEqual(json.loads(input_json), {
            "research_question": QUESTION,
            "operator_evidence": EVIDENCE,
            "operator_facts": original_facts,
            "scientist": SCIENTIST,
        })
        self.assertEqual(self.operator_facts, original_facts)
        self.assertEqual(packet["status"], "awaiting_human_review")
        self.assertEqual(packet["supplied_input"], {"scientist": SCIENTIST, "experimentalist": EXPERIMENTALIST})
        frame, = packet["computed_output"]["analyst_report"]["frames"]
        self.assertEqual(frame["source_record_ref"], "  Operator's fixture  ")
        self.assertEqual((frame["roi"]["x"], frame["roi"]["y"]), (1, 0))

    def test_invalid_scientist_record_stops_before_experimentalist(self):
        scientist = Mock(side_effect=['{"topic_id":"saved-array-roi-registration"}', '{"question":"Q"}'])
        experimentalist = Mock()
        with patch.object(offline_qc.subprocess, "run") as analyst:
            with self.assertRaisesRegex(ValueError, "Scientist role output.*review_criterion"):
                self.handoff(scientist, experimentalist)
        self.assertEqual(scientist.call_count, 2)
        experimentalist.assert_not_called()
        analyst.assert_not_called()

    def test_invalid_experimentalist_record_stops_before_analyst(self):
        cases = (
            ("unparseable", "Experimentalist role output must be a JSON object"),
            (
                '{"data_description":"Fixture","known_limitations":["  "]}',
                r"experimentalist\.known_limitations\[0\] must be a nonblank string",
            ),
            (
                '{"data_description":"Fixture","known_limitations":[],"source_record_ref":"made up"}',
                "experimentalist has unrecognized field 'source_record_ref'",
            ),
        )
        for reply, diagnostic in cases:
            with self.subTest(reply=reply):
                scientist = Mock(side_effect=[
                    '{"topic_id":"saved-array-roi-registration"}', json.dumps(SCIENTIST),
                ])
                experimentalist = Mock(return_value=reply)
                with patch.object(offline_qc.subprocess, "run") as analyst:
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        self.handoff(scientist, experimentalist)
                self.assertEqual(scientist.call_count, 2)
                experimentalist.assert_called_once()
                analyst.assert_not_called()

"""Exercise the Scientist workflow with controlled responders."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from photonicsai_orchestrator import knowledge_catalogue
from photonicsai_orchestrator.scientist_workflow import run_scientist


ROOT = Path(__file__).resolve().parents[1]
MODULE = "photonicsai_orchestrator.scientist_workflow"
ROI_TOPIC = "saved-array-roi-registration"
QUESTION = "How should we review maximum-code occupancy in this Mono8 frame?"
EVIDENCE = (
    "Synthetic test_fixture. The saved-array rectangle is x=2, y=1, width=3, height=2. "
    "Physical registration is unknown."
)


class ScientistWorkflowTests(unittest.TestCase):
    def test_operator_completes_c33a_example_from_one_entry_point(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", MODULE, "--offline-test-responder", ROI_TOPIC,
             "--question", QUESTION, "--evidence", EVIDENCE],
            cwd=ROOT / "src", capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["responder"], "offline test responder")
        self.assertEqual(output["selected_topic"], knowledge_catalogue.get_topic(ROI_TOPIC))
        record = output["scientist"]
        self.assertEqual(set(record), {"question", "review_criterion"})
        self.assertIn("code 255", record["question"])
        self.assertIn("full frame", record["question"])
        self.assertIn("independent optical registration", record["review_criterion"])

    def test_final_call_receives_current_source_for_a_different_selected_topic(self):
        topic_id = "single-frame-source-verification"
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "docs/OFFLINE_QC_WORKFLOW.md"
        source.parent.mkdir()
        source.write_text("### Single-frame source-record review\n\nPrevious revision.\n", encoding="utf-8")
        excerpt = "Current source-record check.\nCompare the saved array SHA-256."
        record = {"question": " What evidence is available? ", "review_criterion": "Check the source record."}
        inputs = {"research_question": QUESTION, "operator_evidence": EVIDENCE}
        calls = []

        def respond(prompt, input_json):
            calls.append((prompt, json.loads(input_json)))
            if len(calls) == 1:
                source.write_text(f"### Single-frame source-record review\n\n{excerpt}\n", encoding="utf-8")
                return json.dumps({"topic_id": topic_id})
            return json.dumps(record)

        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root):
            output = run_scientist(QUESTION, EVIDENCE, respond)

        self.assertEqual(len(calls), 2)
        role_prompt = (ROOT / "docs/roles/SCIENTIST_OFFLINE_QC.md").read_bytes().decode("utf-8")
        self.assertNotEqual(calls[0][0], role_prompt)
        self.assertEqual(calls[0][1], {**inputs, "topics": knowledge_catalogue.list_topics()})
        selected = {
            "topic_id": topic_id,
            "topic": "Single-frame source-record and SHA-256 verification",
            "responsible_role": "Analyst",
            "source_path": "docs/OFFLINE_QC_WORKFLOW.md",
            "source_section": "Single-frame source-record review",
            "source_text": excerpt,
        }
        self.assertEqual(calls[1], (role_prompt, {**inputs, "selected_topic": selected}))
        self.assertEqual(output, {"selected_topic": selected, "scientist": record})

    def test_invalid_selection_stops_after_the_first_call(self):
        cases = (
            ('{"topic_id":"unknown-id"}', "Unknown topic ID 'unknown-id'"),
            ('{"topic_id":"  "}', r"Scientist topic selection\.topic_id must be a nonblank string"),
            ('{"question":"Q","review_criterion":"C"}', "Scientist topic selection.*topic_id"),
        )
        for response, diagnostic in cases:
            with self.subTest(response=response):
                respond = Mock(side_effect=[response])
                with self.assertRaisesRegex(ValueError, diagnostic):
                    run_scientist(QUESTION, EVIDENCE, respond)
                respond.assert_called_once()

    def test_unavailable_source_stops_after_the_first_call(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        respond = Mock(side_effect=['{"topic_id":"single-frame-source-verification"}'])
        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root):
            with self.assertRaisesRegex(ValueError, "Source unavailable.*docs/OFFLINE_QC_WORKFLOW.md"):
                run_scientist(QUESTION, EVIDENCE, respond)
        respond.assert_called_once()

    def test_malformed_final_output_reports_the_role_field(self):
        cases = (
            ("not JSON", "Scientist role output must be a JSON object"),
            ('{"question":"Q"}', "Scientist role output.*exactly.*review_criterion"),
            ('{"question":"Q","review_criterion":"C","topic_id":"extra"}', "Scientist role output.*exactly"),
            ('{"question":2,"review_criterion":"C"}', r"Scientist role output\.question must be a nonblank string"),
            ('{"question":"Q","review_criterion":"  "}', r"Scientist role output\.review_criterion must be a nonblank string"),
            ('{"question":"Q","question":"R","review_criterion":"C"}', "duplicate JSON field 'question'"),
        )
        for response, diagnostic in cases:
            with self.subTest(response=response):
                respond = Mock(side_effect=[json.dumps({"topic_id": ROI_TOPIC}), response])
                with self.assertRaisesRegex(ValueError, diagnostic):
                    run_scientist(QUESTION, EVIDENCE, respond)
                self.assertEqual(respond.call_count, 2)

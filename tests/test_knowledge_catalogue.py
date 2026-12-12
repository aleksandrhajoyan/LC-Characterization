"""Check the shared catalogue through Python and its operator CLI."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from photonicsai_orchestrator import knowledge_catalogue


MODULE = "photonicsai_orchestrator.knowledge_catalogue"


class KnowledgeCatalogueTests(unittest.TestCase):
    def cli(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, "-B", "-m", MODULE, *args],
            cwd=cwd, capture_output=True, encoding="utf-8",
        )

    def test_cli_lists_shared_topics_and_responsible_roles(self):
        result = self.cli("list")
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = json.loads(result.stdout)
        self.assertEqual({entry["topic_id"]: entry["responsible_role"] for entry in entries}, {
            "camera-shutter-interpretation": "Experimentalist",
            "single-frame-source-verification": "Analyst",
            "saved-array-roi-registration": "Scientist",
        })
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries, knowledge_catalogue.list_topics())

    def test_real_sources_include_the_evidence_and_its_limits(self):
        cases = (
            ("camera-shutter-interpretation", "CURRENT_STATE.md", "Current objective", (
                "`camera.shutter` forwards raw counts",
                "The factor and unit for our camera and mode remain unknown.",
            )),
            ("single-frame-source-verification", "docs/OFFLINE_QC_WORKFLOW.md",
             "Single-frame source-record review", (
                 "`frames[0].source_record_ref`",
                 "Compute the SHA-256 of that saved",
                 "frame's `sha256` in the Analyst report",
                 "leave the association unresolved",
             )),
            ("saved-array-roi-registration", "docs/roles/SCIENTIST_OFFLINE_QC.md",
             "Scientist prompt for offline frame QC", (
                 "array coordinates can support numerical QC",
                 "requires independent registration\nevidence",
             )),
        )
        with tempfile.TemporaryDirectory() as directory:
            for topic_id, path, section, expected_text in cases:
                with self.subTest(topic_id=topic_id):
                    topic = knowledge_catalogue.get_topic(topic_id)
                    self.assertEqual(topic["source_path"], path)
                    self.assertEqual(topic["source_section"], section)
                    for text in expected_text:
                        self.assertIn(text, topic["source_text"])
                    result = self.cli("get", topic_id, cwd=directory)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), topic)

    def test_lookup_reads_current_file_each_time(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "docs" / "OFFLINE_QC_WORKFLOW.md"
        source.parent.mkdir()
        topic_id = "single-frame-source-verification"
        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root):
            for text in ("First revision.", "Second revision."):
                source.write_text(
                    f"### Single-frame source-record review\n\n{text}\n\n### Other\nunrelated\n",
                    encoding="utf-8",
                )
                self.assertEqual(knowledge_catalogue.get_topic(topic_id)["source_text"], text)

    def test_unknown_id_prints_diagnostic_without_result(self):
        result = self.cli("get", "missing-topic")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("Unknown topic ID 'missing-topic'", result.stderr)

    def test_missing_source_file_reports_its_repository_path(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root):
            with self.assertRaisesRegex(ValueError, "Source unavailable.*CURRENT_STATE.md"):
                knowledge_catalogue.get_topic("camera-shutter-interpretation")

    def test_missing_heading_does_not_match_a_fenced_example(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "docs" / "OFFLINE_QC_WORKFLOW.md"
        source.parent.mkdir()
        argv = [MODULE, "get", "single-frame-source-verification"]
        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root), patch.object(sys, "argv", argv):
            for fence in ("```", "~~~"):
                for spaces in range(4):
                    with self.subTest(fence=fence, spaces=spaces):
                        delimiter = " " * spaces + fence
                        source.write_text(
                            f"### Other heading\n\n{delimiter}markdown\n"
                            f"### Single-frame source-record review\nExample only\n{delimiter}\n",
                            encoding="utf-8",
                        )
                        output, errors = StringIO(), StringIO()
                        with redirect_stdout(output), redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                            knowledge_catalogue.main()
                        self.assertEqual(error.exception.code, 2)
                        self.assertEqual(output.getvalue(), "")
                        self.assertRegex(
                            errors.getvalue(), "Source section unavailable.*Single-frame source-record review"
                        )

    def test_lookup_returns_only_the_genuine_section_after_an_indented_fence(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "docs" / "OFFLINE_QC_WORKFLOW.md"
        source.parent.mkdir()
        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root):
            for marker, other in (("`", "~"), ("~", "`")):
                with self.subTest(marker=marker):
                    source.write_text(
                        f" {marker * 4}markdown\n"
                        f"   {other * 4}\n   {marker * 3}\n"
                        "### Single-frame source-record review\nExample only\n"
                        f"  {marker * 5}\n"
                        "### Single-frame source-record review\nGenuine section.\n",
                        encoding="utf-8",
                    )
                    topic = knowledge_catalogue.get_topic("single-frame-source-verification")
                    self.assertEqual(topic["source_text"], "Genuine section.")

    def test_missing_paragraph_does_not_match_a_different_section(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "CURRENT_STATE.md").write_text(
            "## Current objective\n\nUnrelated text.\n\n## Archive\n\n"
            "**LAB-REPORTED — C27A shutter units.** Archived text.\n",
            encoding="utf-8",
        )
        with patch.object(knowledge_catalogue, "_REPOSITORY_ROOT", root):
            with self.assertRaisesRegex(ValueError, "Source section unavailable.*C27A shutter units"):
                knowledge_catalogue.get_topic("camera-shutter-interpretation")

"""List and retrieve role-owned knowledge from the local repository."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_HEADING = re.compile(r"^#{1,6} ")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class _Topic:
    title: str
    responsible_role: str
    source_path: str
    heading: str
    paragraph_start: str | None = None


_TOPICS = {
    "camera-shutter-interpretation": _Topic(
        "Camera shutter counts and duration conversion",
        "Experimentalist",
        "CURRENT_STATE.md",
        "## Current objective",
        "**LAB-REPORTED — C27A shutter units.**",
    ),
    "single-frame-source-verification": _Topic(
        "Single-frame source-record and SHA-256 verification",
        "Analyst",
        "docs/OFFLINE_QC_WORKFLOW.md",
        "### Single-frame source-record review",
    ),
    "saved-array-roi-registration": _Topic(
        "Optical registration of a saved-array ROI",
        "Scientist",
        "docs/roles/SCIENTIST_OFFLINE_QC.md",
        "# Scientist prompt for offline frame QC",
        "State the evidence boundary in the review criterion.",
    ),
}


def _metadata(topic_id: str, topic: _Topic) -> dict[str, str]:
    return {
        "topic_id": topic_id,
        "topic": topic.title,
        "responsible_role": topic.responsible_role,
        "source_path": topic.source_path,
        "source_section": topic.heading.lstrip("# "),
    }


def list_topics() -> list[dict[str, str]]:
    """Return fresh metadata for all topics, shared by all roles."""
    return [_metadata(topic_id, topic) for topic_id, topic in _TOPICS.items()]


def _markdown_lines(lines):
    """Yield lines outside the fenced code blocks used by the source docs."""
    fence = ""
    for index, line in enumerate(lines):
        match = _FENCE.match(line)
        if match:
            delimiter, trailing = match.groups()
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not trailing.strip():
                fence = ""
        elif not fence:
            yield index, line


def get_topic(topic_id: str) -> dict[str, str]:
    """Read the current source excerpt. Raise ValueError if it cannot be resolved."""
    if topic_id not in _TOPICS:
        raise ValueError(f"Unknown topic ID {topic_id!r}. Use 'list' to see available IDs.")
    topic = _TOPICS[topic_id]
    result = _metadata(topic_id, topic)
    source = f"{topic.source_path} / {result['source_section']}"
    try:
        path = (_REPOSITORY_ROOT / topic.source_path).resolve(strict=True)
        if not path.is_relative_to(_REPOSITORY_ROOT) or not path.is_file():
            raise ValueError("expected a regular file inside the repository")
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValueError(f"Source unavailable for {topic_id!r} ({source}): {exc}") from exc

    markdown_lines = list(_markdown_lines(lines))
    headings = [(index, line) for index, line in markdown_lines if _HEADING.match(line)]
    matches = [position for position, (_, line) in enumerate(headings) if line == topic.heading]
    if len(matches) != 1:
        raise ValueError(f"Source section unavailable for {topic_id!r} ({source}): expected exactly one heading")
    position = matches[0]
    start = headings[position][0] + 1
    end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
    if topic.paragraph_start is not None:
        paragraphs = [
            index for index, line in markdown_lines
            if start <= index < end and line.startswith(topic.paragraph_start)
        ]
        if len(paragraphs) != 1:
            raise ValueError(
                f"Source section unavailable for {topic_id!r} ({source}): "
                f"expected exactly one paragraph starting with {topic.paragraph_start!r}"
            )
        start = paragraphs[0]
        end = next((index for index in range(start + 1, end) if not lines[index].strip()), end)
    excerpt = "\n".join(lines[start:end]).strip("\n")
    if not excerpt.strip():
        raise ValueError(f"Source section unavailable for {topic_id!r} ({source}): section is empty")
    return {**result, "source_text": excerpt}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list topics and source metadata")
    lookup = commands.add_parser("get", help="retrieve a topic and its current source text", allow_abbrev=False)
    lookup.add_argument("topic_id")
    args = parser.parse_args()
    try:
        result = list_topics() if args.command == "list" else get_topic(args.topic_id)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

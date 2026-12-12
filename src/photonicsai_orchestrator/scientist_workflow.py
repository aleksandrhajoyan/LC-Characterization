"""Select a catalogue topic and produce one offline Scientist record."""

import argparse
from collections.abc import Callable
import json
from pathlib import Path

from . import knowledge_catalogue


_ROLE_PROMPT = Path(__file__).resolve().parents[2] / "docs/roles/SCIENTIST_OFFLINE_QC.md"
_SELECT_TOPIC_PROMPT = (
    "You are the Scientist for an offline frame-QC review. Use the research "
    "question, operator evidence, and catalogue metadata to select the most "
    'relevant topic. Return only a JSON object with one field, "topic_id", '
    "whose value is an ID from the catalogue."
)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def _response_fields(response, label, *fields):
    try:
        record = json.loads(response, object_pairs_hook=_unique_fields)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"{label} must be a JSON object: {exc}") from exc
    if not isinstance(record, dict) or record.keys() != set(fields):
        raise ValueError(f"{label} must be a JSON object with exactly these fields: {', '.join(fields)}")
    for field in fields:
        if not isinstance(record[field], str) or not record[field].strip():
            raise ValueError(f"{label}.{field} must be a nonblank string")
    return record


def run_scientist(research_question: str, evidence: str, respond: Callable[[str, str], str]) -> dict:
    """Run both Scientist calls. The responder takes a prompt and JSON input and returns JSON text."""
    inputs = {"research_question": research_question, "operator_evidence": evidence}
    for name, value in inputs.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a nonblank string")

    selection_input = {**inputs, "topics": knowledge_catalogue.list_topics()}
    selection = _response_fields(
        respond(_SELECT_TOPIC_PROMPT, json.dumps(selection_input, ensure_ascii=False)),
        "Scientist topic selection", "topic_id",
    )
    topic = knowledge_catalogue.get_topic(selection["topic_id"])

    try:
        prompt = _ROLE_PROMPT.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"Scientist role prompt unavailable ({_ROLE_PROMPT.name}): {exc}") from exc
    role_input = {**inputs, "selected_topic": topic}
    scientist = _response_fields(
        respond(prompt, json.dumps(role_input, ensure_ascii=False)),
        "Scientist role output", "question", "review_criterion",
    )
    return {"selected_topic": topic, "scientist": scientist}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--question", required=True, help="research question")
    parser.add_argument("--evidence", required=True, help="operator-supplied evidence")
    parser.add_argument(
        "--offline-test-responder", required=True, metavar="TOPIC_ID",
        help="select this ID and return the scripted C33A role record for a controlled run",
    )
    args = parser.parse_args()

    def offline_test_response(prompt, _input_json):
        if prompt == _SELECT_TOPIC_PROMPT:
            return json.dumps({"topic_id": args.offline_test_responder})
        return json.dumps({
            "question": (
                "What fraction of all pixels inside the operator-supplied saved-array rectangle have stored "
                "code 255, the maximum for Mono8? For context, what fraction of all pixels in the full frame "
                "have stored code 255?"
            ),
            "review_criterion": (
                "Use the synthetic fixture to assess the software's numerical QC for the rectangle and full "
                "frame. Identifying the rectangle as the first-order SLM image requires independent optical "
                "registration, which was unavailable."
            ),
        })

    try:
        result = run_scientist(args.question, args.evidence, offline_test_response)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({"responder": "offline test responder", **result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

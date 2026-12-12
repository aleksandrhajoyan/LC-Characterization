"""Hand off an offline Scientist record to Experimentalist and frame QC."""

import argparse
from collections.abc import Callable
import json
from pathlib import Path
import tempfile

from . import offline_qc
from .scientist_workflow import run_scientist


_EXPERIMENTALIST_PROMPT = (
    Path(__file__).resolve().parents[2] / "docs/roles/EXPERIMENTALIST_OFFLINE_QC.md"
)


def run_handoff(
    research_question: str,
    evidence: str,
    operator_facts: dict,
    *,
    data_root: str | Path,
    scientist_respond: Callable[[str, str], str],
    experimentalist_respond: Callable[[str, str], str],
) -> dict:
    """Run both roles and return the existing QC packet for the supplied frames.

    Operator facts are the request fields supplied by the operator. The
    workflow supplies the operation and role records. Both responders take
    a prompt and JSON input and return JSON text.
    """
    if {"operation", "scientist", "experimentalist"} & operator_facts.keys():
        raise ValueError("operator_facts cannot supply the operation or role records")
    scientist = run_scientist(research_question, evidence, scientist_respond)["scientist"]
    prompt = _EXPERIMENTALIST_PROMPT.read_bytes().decode("utf-8")
    role_input = {
        "research_question": research_question,
        "operator_evidence": evidence,
        "operator_facts": operator_facts,
        "scientist": scientist,
    }
    reply = experimentalist_respond(prompt, json.dumps(role_input, ensure_ascii=False))
    try:
        experimentalist = json.loads(reply, object_pairs_hook=offline_qc._unique_fields)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"Experimentalist role output must be a JSON object: {exc}") from exc

    request = {
        **operator_facts,
        "operation": "offline_frame_qc",
        "scientist": scientist,
        "experimentalist": experimentalist,
    }
    with tempfile.TemporaryDirectory(prefix="offline-qc-handoff-") as directory:
        request_path = Path(directory) / "request.json"
        request_path.write_text(json.dumps(request, allow_nan=False), encoding="utf-8")
        return offline_qc._review_packet(str(request_path), str(data_root))


def _save_fixture_a(directory: Path, workflow_id: str) -> dict:
    """Save the documented synthetic Mono8 array and return its operator facts."""
    import numpy as np

    pixels = np.full((4, 6), 10, dtype=np.uint8)
    pixels[0, 0] = pixels[1, 2] = 0
    pixels[1, 3] = pixels[2, 4] = pixels[3, 5] = 255
    frame = "fixture_a.npy"
    np.save(directory / frame, pixels, allow_pickle=False)
    return {
        "workflow_id": workflow_id,
        "session_origin": "test_fixture",
        "frames": [{"path": frame, "source_record_ref": "synthetic fixture A"}],
        "analysis_scope": "roi",
        "roi": {"x": 2, "y": 1, "width": 3, "height": 2},
    }


def _scripted_c33a() -> dict:
    scientist_replies = iter((
        {"topic_id": "saved-array-roi-registration"},
        {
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
        },
    ))

    def scripted_scientist(_prompt, _input_json):
        return json.dumps(next(scientist_replies))

    def scripted_experimentalist(_prompt, _input_json):
        return json.dumps({
            "data_description": (
                "Synthetic fixture A supplies saved Mono8 frame data and an operator-defined numerical "
                "rectangle in the saved array. The rectangle and full frame are inputs for offline numerical QC."
            ),
            "known_limitations": [
                "No acquisition evidence was supplied to establish how a physical frame was captured.",
                "No optical registration evidence was supplied to establish that the saved-array rectangle "
                "contains the first-order SLM image.",
                "No SLM display-state record was supplied to establish what pattern was displayed "
                "during a physical acquisition.",
            ],
        })

    with tempfile.TemporaryDirectory(prefix="offline-qc-c33a-") as directory:
        operator_facts = _save_fixture_a(Path(directory), "scripted-c33a")
        return run_handoff(
            "How should we review maximum-code occupancy for the first-order SLM image?",
            "Synthetic fixture A is a saved Mono8 array with an operator-supplied rectangle at "
            "x=2, y=1, width=3, height=2. Independent optical registration, acquisition evidence, "
            "and an SLM display-state record are unavailable.",
            operator_facts,
            data_root=directory,
            scientist_respond=scripted_scientist,
            experimentalist_respond=scripted_experimentalist,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--scripted-c33a", action="store_true", required=True,
        help="replay the C33A role records and analyze the documented synthetic fixture",
    )
    parser.parse_args()
    try:
        packet = _scripted_c33a()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(packet, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

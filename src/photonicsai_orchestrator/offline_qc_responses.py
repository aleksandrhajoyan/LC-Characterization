"""Reproduce the C38A synthetic QC handoff using the Responses API."""

import argparse
from contextlib import closing
from functools import partial
import http.client
import json
import os
from pathlib import Path
import tempfile

from .offline_qc_handoff import _save_fixture_a, run_handoff


_MODEL = "gpt-4.1-mini"
_QUESTION = "What fraction of pixels in the first-order SLM image is at the maximum stored code?"
_EVIDENCE = (
    'Synthetic fixture A is a saved Mono8 array with session_origin=test_fixture and '
    'source_record_ref="synthetic fixture A". The saved-array ROI has x=2, y=1, width=3, height=2. '
    'No independent acquisition, display-state, or optical-registration evidence was supplied.'
)
_STAGES = (
    ("scientist_topic_selection", {"topic_id": {"type": "string"}}, "topic selection or source resolution"),
    ("scientist_role_record", {"question": {"type": "string"}, "review_criterion": {"type": "string"}},
     "Scientist record validation"),
    ("experimentalist_role_record", {
        "data_description": {"type": "string"},
        "known_limitations": {"type": "array", "items": {"type": "string"}},
    }, "Experimentalist record validation or local QC"),
)


class _TrialError(Exception):
    pass


def _publish_json(path: Path, text: str) -> None:
    temporary = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False,
    )
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(text + "\n")
        temporary_path.replace(path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise


def _post_response(key, payload, stage, report):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        with closing(http.client.HTTPSConnection("api.openai.com", timeout=90)) as connection:
            report["http_attempts"] += 1
            connection.request(
                "POST", "/v1/responses", body=body,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            )
            response = connection.getresponse()
            stage["http_status"] = response.status
            raw = response.read()
            stage["http_completed"] = True
            report["http_completed"] += 1
            if not 200 <= response.status < 300:
                raise _TrialError(f"Responses API returned HTTP {response.status}.")
            return raw
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise _TrialError(f"HTTPS request failed ({type(exc).__name__}).") from None


def _capture_reply(raw, stage, key):
    try:
        response = json.loads(raw)
        parts = [part for item in response["output"] if item["type"] == "message" for part in item["content"]]
        reply = "".join(part["text"] for part in parts if part["type"] == "output_text")
        # Check both layers of JSON before exposing a reply to logs or the handoff's temporary request.
        try:
            record = json.loads(reply, object_pairs_hook=list)
        except (ValueError, RecursionError):
            record = reply
        encoded_key = json.dumps(key, ensure_ascii=False)[1:-1]
        if encoded_key in json.dumps([response, record], ensure_ascii=False, allow_nan=False):
            raise _TrialError("Credential detected in the Responses API output.")
        stage.update(model=response.get("model"), usage=response.get("usage"), response_status=response.get("status"))
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
        raise _TrialError(f"Unexpected Responses API format ({type(exc).__name__}).") from None
    if stage["response_status"] != "completed":
        stage["incomplete_details"] = response.get("incomplete_details")
        raise _TrialError("The API did not report a completed model response.")
    if any(part["type"] == "refusal" for part in parts):
        raise _TrialError("The model returned a refusal.")
    stage["reply"] = reply
    return reply


def _run_trial(directory, key):
    report = {
        "run_directory": str(directory),
        "requested_model": _MODEL,
        "http_attempts": 0,
        "http_completed": 0,
        "qc_status": None,
        "stages": [],
    }
    point = "fixture preparation"

    def respond(prompt, input_json, *, experimentalist=False):
        nonlocal point
        stages = report["stages"]
        index = len(stages)
        if index >= len(_STAGES) or experimentalist != (index == 2):
            raise _TrialError("Unexpected role or exhausted three-attempt HTTP budget.")
        name, properties, after_call = _STAGES[index]
        point = f"{name} API call"
        if stages:
            stages[-1]["accepted_by_workflow"] = True
        stage = {"stage": name, "http_completed": False, "accepted_by_workflow": None}
        stages.append(stage)
        if index == 1:
            report["selected_source"] = json.loads(input_json)["selected_topic"]
        payload = {
            "model": _MODEL,
            "instructions": prompt,
            "input": input_json,
            "store": False,
            "tools": [],
            "max_output_tokens": 512,
            "text": {"format": {
                "type": "json_schema", "name": name, "strict": True,
                "schema": {
                    "type": "object", "properties": properties,
                    "required": list(properties), "additionalProperties": False,
                },
            }},
        }
        reply = _capture_reply(_post_response(key, payload, stage, report), stage, key)
        point = after_call
        return reply

    try:
        facts = _save_fixture_a(directory, "c38a-synthetic-fixture-a")
        report["frame"] = facts["frames"][0]["path"]
        packet = run_handoff(
            _QUESTION, _EVIDENCE, facts, data_root=directory,
            scientist_respond=respond, experimentalist_respond=partial(respond, experimentalist=True),
        )
        report["stages"][-1]["accepted_by_workflow"] = True
        report["qc_status"] = packet["status"]
        point = "review packet storage"
        packet_text = json.dumps(packet, indent=2, allow_nan=False)
        if json.dumps(key)[1:-1] in packet_text:
            raise _TrialError("Credential detected in the review packet.")
        _publish_json(directory / "review_packet.json", packet_text)
        report.update(outcome="completed", packet="review_packet.json")
    except (_TrialError, ValueError) as exc:
        report.update(outcome="stopped", stopped_at=point, diagnostic=str(exc))
    except (ImportError, OSError, RecursionError, KeyboardInterrupt) as exc:
        report.update(outcome="stopped", stopped_at=point, diagnostic=type(exc).__name__)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", required=True, help="authorize Responses API requests")
    parser.add_argument("--output-dir", type=Path, required=True, help="parent directory for a fresh run directory")
    args = parser.parse_args()
    # This CLI process holds the credential while the Analyst inherits its environment without it.
    key = os.environ.pop("OPENAI_API_KEY", None)
    if not key:
        parser.error("OPENAI_API_KEY is missing in this terminal.")
    try:
        output = args.output_dir.resolve()
        output.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="run-", dir=output))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(f"Cannot create the run directory ({type(exc).__name__}).")

    report = _run_trial(directory, key)
    text = json.dumps(report, indent=2, allow_nan=False).replace(json.dumps(key)[1:-1], "[REDACTED]")
    try:
        _publish_json(directory / "stage_report.json", text)
    except OSError as exc:
        parser.error(f"Cannot save the stage report ({type(exc).__name__}).")
    print(text)
    return 0 if report["outcome"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

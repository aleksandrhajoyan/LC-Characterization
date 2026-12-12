"""Record a human decision for one saved offline frame-QC packet."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile

from .offline_qc import _fields, _local_path, _text, _unique_fields, _unlinked_mode


def _reject_constant(token):
    raise ValueError(f"invalid JSON constant {token}")


def _validate_metrics(metrics, label):
    _fields(metrics, label, "width_px", "height_px", "pixel_count", "bit_depth", "minimum_dn", "maximum_dn",
            "mean_dn", "population_std_dn", "zero_code_fraction", "maximum_code_fraction")
    for key in ("width_px", "height_px", "pixel_count"):
        if type(metrics[key]) is not int or metrics[key] <= 0:
            raise ValueError(f"{label}.{key} must be a positive integer")
    width, height = metrics["width_px"], metrics["height_px"]
    if metrics["pixel_count"] != width * height:
        raise ValueError(f"{label}.pixel_count must equal width_px * height_px")
    if any(type(value) not in (int, float) or (type(value) is float and not math.isfinite(value))
           for value in metrics.values()):
        raise ValueError(f"{label} must contain finite numbers")
    for key in ("zero_code_fraction", "maximum_code_fraction"):
        if not 0 <= metrics[key] <= 1:
            raise ValueError(f"{label}.{key} must be in [0, 1]")
    return width, height


def _packet_workflow_id(data):
    try:
        packet = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_fields, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"invalid packet JSON: {exc}") from exc
    if not isinstance(packet, dict) or packet.get("operation") != "offline_frame_qc":
        raise ValueError("expected an offline_frame_qc packet")
    if packet.get("status") != "awaiting_human_review":
        raise ValueError(f"expected packet status awaiting_human_review, got {packet.get('status')!r}")
    _fields(packet, "packet", "workflow_id", "operation", "status", "supplied_input", "computed_output",
            optional=("interpretation_limit",))
    workflow_id = _text(packet["workflow_id"], "packet workflow_id")
    if "interpretation_limit" in packet:
        _text(packet["interpretation_limit"], "packet interpretation_limit")

    supplied = packet["supplied_input"]
    _fields(supplied, "packet supplied_input", "scientist", "experimentalist")
    scientist = supplied["scientist"]
    _fields(scientist, "packet scientist", "question", "review_criterion")
    for key, value in scientist.items():
        _text(value, f"packet scientist.{key}")
    experimentalist = supplied["experimentalist"]
    _fields(experimentalist, "packet experimentalist", "data_description", "known_limitations")
    _text(experimentalist["data_description"], "packet experimentalist.data_description")
    limitations = experimentalist["known_limitations"]
    if not isinstance(limitations, list):
        raise ValueError("packet experimentalist.known_limitations must be a list")
    for limitation in limitations:
        _text(limitation, "packet experimentalist.known_limitations entry")

    computed = packet["computed_output"]
    _fields(computed, "packet computed_output", "analyst_report")
    report = computed["analyst_report"]
    origin = report.get("session_origin") if isinstance(report, dict) else None
    if origin not in ("test_fixture", "historical_measurement", "own_measurement"):
        raise ValueError("packet analyst_report must have a supported session_origin")
    fixture = origin == "test_fixture"
    data_origin = "test_fixture" if fixture else "real_measurement"
    frames = report.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("packet analyst_report.frames must be a nonempty list")
    for index, frame in enumerate(frames):
        label = f"packet analyst_report.frames[{index}]"
        _fields(frame, label, "path", "sha256", "metrics", optional=("data_origin", "source_record_ref", "roi"))
        _text(frame["path"], f"{label}.path")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", _text(frame["sha256"], f"{label}.sha256")):
            raise ValueError(f"{label}.sha256 must contain 64 hexadecimal digits")
        source_ref = frame.get("source_record_ref")
        if not fixture or source_ref is not None:
            _text(source_ref, f"{label}.source_record_ref")
        if "data_origin" in frame and frame["data_origin"] != data_origin:
            raise ValueError(f"{label}.data_origin must be {data_origin!r} for session_origin {origin!r}")
        width, height = _validate_metrics(frame["metrics"], f"{label}.metrics")
        if "roi" in frame:
            roi = frame["roi"]
            _fields(roi, f"{label}.roi", "x", "y", "metrics")
            if any(type(roi[key]) is not int or roi[key] < 0 for key in ("x", "y")):
                raise ValueError(f"{label}.roi origins must be nonnegative integers")
            roi_width, roi_height = _validate_metrics(roi["metrics"], f"{label}.roi.metrics")
            if roi["x"] + roi_width > width or roi["y"] + roi_height > height:
                raise ValueError(f"{label}.roi extends beyond the full frame")
    return workflow_id


def _write_review(output, review):
    text = json.dumps(review, indent=2, allow_nan=False) + "\n"
    stream = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=output.parent, prefix=".qc-review-", suffix=".tmp", delete=False,
    )
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(text)
        # Windows rename and a POSIX hard link both publish without replacing an existing name.
        if os.name == "nt":
            temporary.rename(output)
        else:
            os.link(temporary, output)
    except FileExistsError as exc:
        raise ValueError(f"output already exists: {output}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("packet", help="saved offline_frame_qc packet")
    parser.add_argument("--decision", choices=("accept", "request_revision"), required=True)
    parser.add_argument("--rationale", required=True, help="the operator's reason for the decision")
    parser.add_argument("--output", required=True, help="new JSON review record path")
    args = parser.parse_args()
    try:
        rationale = _text(args.rationale, "rationale")
        cwd = Path.cwd()
        packet = _local_path(args.packet, cwd, "packet")
        if not stat.S_ISREG(_unlinked_mode(packet, "packet")):
            raise ValueError("packet must name a regular JSON file")
        data = packet.read_bytes()
        review = {
            "workflow_id": _packet_workflow_id(data),
            "packet_sha256": hashlib.sha256(data).hexdigest(),
            "decision": args.decision,
            "rationale": rationale,
        }
        output = _local_path(args.output, cwd, "output")
        if not stat.S_ISDIR(_unlinked_mode(output.parent, "output directory")):
            raise ValueError("output parent must be a directory")
        _write_review(output, review)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

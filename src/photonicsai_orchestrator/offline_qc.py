"""Build a review packet or request ROI coordinates for offline frame QC."""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from photonicsai_analyst.measurement_bundle import _is_link


def _unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"duplicate JSON field {key!r}")
        fields[key] = value
    return fields


def _fields(record, label, *required, optional=()):
    if not isinstance(record, dict):
        raise ValueError(f"{label} must be a JSON object")
    unknown = record.keys() - set(required) - set(optional)
    if unknown:
        raise ValueError(f"{label} has unrecognized field {min(unknown)!r}")
    for key in required:
        if key not in record:
            raise ValueError(f"{label} is missing required field {key!r}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonblank string")
    return value


def _local_path(value, directory, label, *, suffix=None):
    path = Path(_text(value, label))
    if ".." in path.parts or "\0" in value:
        raise ValueError(f"{label} cannot contain parent traversal or NUL")
    if suffix is not None and path.suffix.lower() != suffix:
        raise ValueError(f"{label} must name a local {suffix} file")
    if path.anchor and not path.is_absolute():
        raise ValueError(f"{label} needs an absolute or ordinary relative path")
    path = directory / path
    if os.name == "nt" and (
        path.anchor.startswith("\\\\")
        or any(":" in part or part.endswith((".", " ")) for part in path.parts[1:])
    ):
        raise ValueError(f"{label} must be an ordinary local Windows path")
    return path


def _unlinked_mode(path, label):
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except OSError as exc:
            raise ValueError(f"{label}: {exc}") from exc
        if _is_link(info):
            raise ValueError(f"{label} contains a symlink or reparse point: {component}")
    return info.st_mode


def _load_request(filename, data_root):
    cwd = Path.cwd()
    path = _local_path(filename, cwd, "request path", suffix=".json")
    if not stat.S_ISREG(_unlinked_mode(path, "request path")):
        raise ValueError("request path must name a regular file")
    request = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
    _fields(request, "request", "workflow_id", "operation", "scientist", "experimentalist",
            "session_origin", "frames", optional=("analysis_scope", "roi"))
    _text(request["workflow_id"], "workflow_id")
    if request["operation"] != "offline_frame_qc":
        raise ValueError("unsupported operation; expected 'offline_frame_qc'")

    scientist = request["scientist"]
    _fields(scientist, "scientist", "question", "review_criterion")
    for key in ("question", "review_criterion"):
        _text(scientist[key], f"scientist.{key}")
    experimentalist = request["experimentalist"]
    _fields(experimentalist, "experimentalist", "data_description", "known_limitations")
    _text(experimentalist["data_description"], "experimentalist.data_description")
    limits = experimentalist["known_limitations"]
    if not isinstance(limits, list):
        raise ValueError("experimentalist.known_limitations must be a list of strings")
    for index, limit in enumerate(limits):
        _text(limit, f"experimentalist.known_limitations[{index}]")

    origin = request["session_origin"]
    if origin not in ("test_fixture", "historical_measurement", "own_measurement"):
        raise ValueError("session_origin must be test_fixture, historical_measurement, or own_measurement")
    frames = request["frames"]
    if not isinstance(frames, list) or not frames:
        raise ValueError("frames must be a nonempty list")

    scope = request.get("analysis_scope")
    if "analysis_scope" in request and scope not in ("full_frame", "roi"):
        raise ValueError("analysis_scope must be 'full_frame' or 'roi'")
    arguments = [origin]
    if "roi" in request:
        if scope == "full_frame":
            raise ValueError("analysis_scope 'full_frame' cannot be combined with a roi field")
        roi = request["roi"]
        _fields(roi, "roi", "x", "y", "width", "height")
        for key, value in roi.items():
            if type(value) is not int:
                raise ValueError(f"roi.{key} must be an integer")
        if roi["x"] < 0 or roi["y"] < 0 or roi["width"] <= 0 or roi["height"] <= 0:
            raise ValueError("roi origins must be nonnegative and sizes must be positive")
        arguments.extend(("--roi", str(roi["x"]), str(roi["y"]),
                          str(roi["width"]), str(roi["height"])))

    root = path.parent if data_root is None else _local_path(data_root, cwd, "data root")
    if not stat.S_ISDIR(_unlinked_mode(root, "data root")):
        raise ValueError("data root must name a directory")

    for index, frame in enumerate(frames):
        label = f"frames[{index}]"
        _fields(frame, label, "path", optional=("source_record_ref",))
        path_label = f"{label}.path"
        frame_path = _local_path(frame["path"], root, path_label, suffix=".npy")
        # Windows Path comparisons ignore case even in case-sensitive directories.
        if (len(frame_path.parts) <= len(root.parts)
                or frame_path.parts[:len(root.parts)] != root.parts):
            raise ValueError(f"{path_label} is outside data root {root}: {frame_path}")
        if not stat.S_ISREG(_unlinked_mode(frame_path, path_label)):
            raise ValueError(f"{path_label} must name a regular file: {frame_path}")
        arguments.extend(("--frame", str(frame_path)))
        if "source_record_ref" in frame or origin != "test_fixture":
            ref = _text(frame.get("source_record_ref"), f"{label}.source_record_ref")
            if ref.startswith("-") or "\0" in ref:
                raise ValueError(f"{label}.source_record_ref cannot start with '-' or contain NUL")
            arguments.append(ref)
    return request, arguments


def _review_packet(filename, data_root):
    request, arguments = _load_request(filename, data_root)
    explicit_roi = request.get("analysis_scope") == "roi"
    if explicit_roi and "roi" not in request:
        return {
            "workflow_id": request["workflow_id"],
            "operation": request["operation"],
            "status": "needs_clarification",
            "missing_field": "roi",
            "message": "Provide x, y, width and height in saved-array coordinates.",
        }
    result = subprocess.run(
        [sys.executable, "-B", "-m", "photonicsai_analyst.frame_qc_workflow", *arguments],
        capture_output=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if result.returncode != 0:
        detail = result.stderr.strip()
        raise ValueError(f"Analyst exited {result.returncode}: {detail}")
    report = json.loads(result.stdout)
    if not isinstance(report, dict):
        raise ValueError("expected one JSON object from the Analyst")
    packet = {
        "workflow_id": request["workflow_id"],
        "operation": request["operation"],
        "status": "awaiting_human_review",
        "supplied_input": {
            "scientist": request["scientist"],
            "experimentalist": request["experimentalist"],
        },
        "computed_output": {"analyst_report": report},
    }
    if explicit_roi:
        packet["interpretation_limit"] = (
            "Saved-array coordinates define the pixel population for numerical QC. "
            "Identifying the physical first-order SLM image requires independent registration evidence."
        )
    return packet


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("request", help="path to a local UTF-8 JSON request")
    parser.add_argument("--data-root", metavar="DIR", help="frame root (default: request directory)")
    args = parser.parse_args()
    try:
        output = json.dumps(_review_packet(args.request, args.data_root), indent=2, allow_nan=False)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

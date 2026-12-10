"""Offline endpoint occupancy for explicitly named frames from a fixed-drive session."""

import argparse
import json

from .npy_analysis import analyze_npy


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        usage="%(prog)s ORIGIN --frame PATH [SOURCE_RECORD_REF] [--frame ...]",
        allow_abbrev=False,
    )
    parser.add_argument("origin", choices=("test_fixture", "historical_measurement", "own_measurement"))
    parser.add_argument(
        "--frame", action="append", nargs="+", required=True, metavar="VALUE",
        help="local NPY path and its source-record reference (optional for test_fixture)",
    )
    args = parser.parse_args()
    fixture = args.origin == "test_fixture"
    frames = []
    for path, *references in args.frame:
        if len(references) > 1:
            parser.error(f"{path}: expected one path and at most one source-record reference per --frame")
        try:
            result = analyze_npy(
                path, data_origin="test_fixture" if fixture else "real_measurement",
                source_record_ref=references[0] if references else None,
            )
        except (ValueError, OSError) as exc:
            parser.error(f"{path}: {exc}")
        frames.append({"path": path, **result})

    report = {
        "question": "How much of each frame occupies the endpoints of its stored code range?",
        "method": "For each frame, report the fractions of pixels at zero and at the stored dtype maximum.",
        "session_origin": args.origin,
        "evidence": (
            "Synthetic fixtures for software validation only." if fixture
            else "Measurement origin and source records are caller declarations, unverified."
        ),
        "frames": frames,
        "interpretation_limits": [
            "A nonzero maximum-code fraction records pixels at the upper endpoint. "
            "Physical sensor saturation requires independent evidence.",
            "Fixed-drive frames alone cannot establish voltage response, calibrated transmission, "
            "or scattering efficiency.",
        ],
    }
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

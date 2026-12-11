"""Compare observed raw shutter values using an offline C26 ROI review packet."""

import argparse
from decimal import Decimal, DecimalException
import json
import os
from pathlib import Path
import re
import stat

from .measurement_bundle import _is_link, _json_object, _reject_constant


TARGET_PERCENT = Decimal(5)


def _read_json(path, label):
    try:
        path = path.absolute()
        if os.name == "nt" and (
            path.anchor.startswith("\\\\")
            or any(":" in part or part.endswith((".", " ")) for part in path.parts[1:])
        ):
            raise ValueError("expected an ordinary local path")
        for component in (*reversed(path.parents), path):
            info = component.lstat()
            if _is_link(info):
                raise ValueError(f"symlink or reparse point in path: {component}")
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("expected a regular JSON file")
        return json.loads(
            path.read_text(encoding="utf-8"), parse_float=Decimal,
            object_pairs_hook=_json_object, parse_constant=_reject_constant,
        )
    except (OSError, ValueError, DecimalException, RecursionError) as exc:
        raise ValueError(f"{label}: {exc}") from exc


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonblank string")
    return value


def _integer(value, label, minimum):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}")
    return value


def _indexed_frames(document, label):
    frames = document.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError(f"{label}.frames must be a nonempty list")
    indexed = {}
    for index, frame in enumerate(frames):
        location = f"{label}.frames[{index}]"
        frame = _object(frame, location)
        ref = _text(frame.get("source_record_ref"), f"{location}.source_record_ref")
        digest = frame.get("sha256")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-fA-F]{64}", digest) is None:
            raise ValueError(f"{location}.sha256 must contain 64 hexadecimal digits")
        key = (ref, digest.lower())
        if key in indexed:
            raise ValueError(f"{label} has an ambiguous duplicate reference/hash pair for {ascii(ref)}")
        indexed[key] = frame
    return indexed


def _endpoint_percent(metrics, key, label):
    fraction = metrics.get(key)
    if (type(fraction) not in (int, Decimal)
            or not Decimal(fraction).is_finite()
            or not 0 <= fraction <= 1):
        raise ValueError(f"{label}.roi.metrics.{key} must be a finite number in [0, 1]")
    return fraction * Decimal(100)


def _roi_result(frame, label):
    roi = _object(frame.get("roi"), f"{label}.roi")
    metrics = _object(roi.get("metrics"), f"{label}.roi.metrics")
    if type(metrics.get("bit_depth")) is not int or metrics["bit_depth"] != 8:
        raise ValueError(f"{label} requires stored 8-bit ROI metrics for Mono8 comparison")
    x = _integer(roi.get("x"), f"{label}.roi.x", 0)
    y = _integer(roi.get("y"), f"{label}.roi.y", 0)
    width = _integer(metrics.get("width_px"), f"{label}.roi.metrics.width_px", 1)
    height = _integer(metrics.get("height_px"), f"{label}.roi.metrics.height_px", 1)
    count = _integer(metrics.get("pixel_count"), f"{label}.roi.metrics.pixel_count", 1)
    if count != width * height:
        raise ValueError(f"{label}.roi.metrics.pixel_count must equal width_px * height_px")
    zero = _endpoint_percent(metrics, "zero_code_fraction", label)
    maximum = _endpoint_percent(metrics, "maximum_code_fraction", label)
    return (x, y, width, height), (count, zero, maximum)


def _table(headers, rows):
    widths = [max(map(len, column)) for column in zip(headers, *rows, strict=True)]
    lines = []
    for row in (headers, *rows):
        reference = row[0].ljust(widths[0])
        values = (value.rjust(width) for value, width in zip(row[1:], widths[1:], strict=True))
        lines.append("  ".join((reference, *values)).rstrip())
    return lines


def _compare(packet, series):
    packet = _object(packet, "review packet")
    if packet.get("operation") != "offline_frame_qc":
        raise ValueError("review packet operation must be offline_frame_qc")
    computed = _object(packet.get("computed_output"), "computed_output")
    report = _object(computed.get("analyst_report"), "analyst_report")
    origin = report.get("session_origin")
    if origin not in ("test_fixture", "historical_measurement", "own_measurement"):
        raise ValueError("analyst_report has an unsupported session_origin")

    series = _object(series, "series record")
    condition = _text(series.get("lc_condition"), "lc_condition")
    held_fixed = series.get("held_fixed")
    if not isinstance(held_fixed, list):
        raise ValueError("held_fixed must be a list of operator declarations")
    fixed = [_text(item, f"held_fixed[{index}]") for index, item in enumerate(held_fixed)]
    acquisition_order = series.get("acquisition_order_known", False)
    if type(acquisition_order) is not bool:
        raise ValueError("acquisition_order_known must be a boolean")

    observed = _indexed_frames(series, "series record")
    analyzed = _indexed_frames(report, "analyst_report")
    missing = analyzed.keys() - observed.keys()
    extra = observed.keys() - analyzed.keys()
    if missing or extra:
        raise ValueError(
            f"reference/hash mismatch: missing from series {sorted(missing)!r}; "
            f"extra in series {sorted(extra)!r}"
        )

    common_roi = None
    results = []
    for key in observed if acquisition_order else analyzed:
        ref = ascii(key[0])
        shutter = _integer(observed[key].get("shutter_raw"), f"frame {ref}.shutter_raw", 0)
        roi, (count, zero, maximum) = _roi_result(analyzed[key], f"frame {ref}")
        if common_roi is None:
            common_roi = roi
        elif roi != common_roi:
            raise ValueError(f"frame {ref} does not share the saved-array ROI")
        results.append((ref, shutter, count, zero, maximum, maximum - TARGET_PERCENT))

    closest = min(abs(result[-1]) for result in results)
    rows = [
        (ref, str(shutter), str(count), f"{zero:.6f}", f"{maximum:.6f}",
         f"{deviation:+.6f}", "yes" if abs(deviation) == closest else "")
        for ref, shutter, count, zero, maximum, deviation in results
    ]
    order = "operator-declared acquisition-record order" if acquisition_order else "packet order"
    lines = [
        "Offline exposure comparison",
        f"Session origin  {origin}",
        f"LC condition (operator declaration)  {ascii(condition)}",
        "Operator-declared fixed conditions  " + (", ".join(map(ascii, fixed)) or "none declared"),
        f"Row order  {order}",
        f"Saved-array ROI (x, y, width, height)  {common_roi}",
        "Closest marks the smallest absolute deviation from the mentor's approximate 5% target.",
        "",
    ]
    if origin == "test_fixture":
        lines.insert(2, "Synthetic fixtures for software validation only.")
    lines.extend(_table(
        ("Frame reference", "shutter_raw", "ROI pixels", "Zero-code %", "Maximum-code %",
         "Deviation (pp)", "Closest"), rows,
    ))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_packet", type=Path)
    parser.add_argument("series_record", type=Path)
    args = parser.parse_args()
    try:
        result = _compare(
            _read_json(args.review_packet, "review packet"),
            _read_json(args.series_record, "series record"),
        )
    except (ValueError, DecimalException) as exc:
        parser.error(str(exc))
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

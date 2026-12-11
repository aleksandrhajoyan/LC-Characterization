"""Offline digital-number statistics for grayscale NumPy camera arrays."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import stat

import numpy as np

from .measurement_bundle import _is_link


MAX_NPY_FILE_BYTES = 64 * 1024 * 1024
_NPY_MAGIC = b"\x93NUMPY"
_DATA_ORIGINS = ("test_fixture", "real_measurement")


def analyze_array(image: np.ndarray) -> dict[str, int | float]:
    """Return raw DN statistics for one nonempty 2-D uint8 or uint16 image."""
    if not isinstance(image, np.ndarray) or isinstance(image, np.ma.MaskedArray):
        raise ValueError("Expected a NumPy array without masked samples.")
    image = np.asarray(image)
    if image.ndim != 2 or image.size == 0:
        raise ValueError("Expected a nonempty two-dimensional grayscale array.")
    if image.dtype.kind != "u" or image.dtype.itemsize not in (1, 2):
        raise ValueError("Expected uint8 or uint16 samples.")

    height, width = image.shape
    pixel_count = image.size
    bit_depth = 8 * image.dtype.itemsize
    maximum_code = (1 << bit_depth) - 1
    return {
        "width_px": width,
        "height_px": height,
        "pixel_count": pixel_count,
        "bit_depth": bit_depth,
        "minimum_dn": int(image.min()),
        "maximum_dn": int(image.max()),
        "mean_dn": float(image.mean(dtype=np.float64)),
        "population_std_dn": float(image.std(dtype=np.float64, ddof=0)),
        "zero_code_fraction": np.count_nonzero(image == 0) / pixel_count,
        "maximum_code_fraction": np.count_nonzero(image == maximum_code) / pixel_count,
    }


def _read_npy_bytes(path: Path) -> bytes:
    if path.suffix.lower() != ".npy":
        raise ValueError("Expected an explicit .npy file path.")
    path = path.absolute()
    if ".." in path.parts:
        raise ValueError("The input path cannot contain parent traversal (..).")
    if os.name == "nt" and (
        path.anchor.startswith("\\\\")
        or any(":" in part or part.endswith((".", " ")) for part in path.parts[1:])
    ):
        raise ValueError("Expected an ordinary local Windows file path.")

    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if _is_link(info):
            raise ValueError("Symlinks and reparse points are not accepted in the input path.")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Input must be a regular file.")

    with path.open("rb") as file:
        size = os.fstat(file.fileno()).st_size
        if size > MAX_NPY_FILE_BYTES:
            raise ValueError("The .npy file exceeds the 64 MiB size limit.")
        data = file.read(size + 1)
    if len(data) != size:
        raise ValueError("The .npy file size changed while reading.")
    return data


def analyze_npy(
    path: str | Path,
    *,
    data_origin: str,
    source_record_ref: str | None = None,
    roi: tuple[int, int, int, int] | list[int] | None = None,
) -> dict:
    """Analyze one local .npy frame and an optional (x, y, width, height) ROI."""
    if not isinstance(data_origin, str) or data_origin not in _DATA_ORIGINS:
        raise ValueError("data_origin must be test_fixture or real_measurement.")
    if source_record_ref is not None and (
        not isinstance(source_record_ref, str) or not source_record_ref.strip()
    ):
        raise ValueError("source_record_ref must be a nonblank string when supplied.")
    if data_origin == "real_measurement" and source_record_ref is None:
        raise ValueError("real_measurement requires a source_record_ref.")

    data = _read_npy_bytes(Path(path))
    if not data.startswith(_NPY_MAGIC):
        raise ValueError("Expected a NumPy .npy file signature.")
    with io.BytesIO(data) as stream:
        try:
            image = np.load(stream, allow_pickle=False, max_header_size=10_000)
        except (EOFError, ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"Invalid or unsupported .npy file: {exc}") from exc
        if stream.tell() != len(data):
            raise ValueError("Unexpected bytes after the .npy array.")

    metrics = analyze_array(image)
    report = {
        "data_origin": data_origin,
        "source_record_ref": source_record_ref,
        "sha256": hashlib.sha256(data).hexdigest(),
        "metrics": metrics,
    }
    if roi is not None:
        if not isinstance(roi, (tuple, list)) or len(roi) != 4 or any(
            isinstance(value, bool) or not isinstance(value, (int, np.integer))
            for value in roi
        ):
            raise ValueError("ROI must contain four integers: X Y WIDTH HEIGHT.")
        x, y, width, height = map(int, roi)
        if x < 0 or y < 0 or width <= 0 or height <= 0:
            raise ValueError("ROI origins must be nonnegative and sizes must be positive.")
        rows, columns = image.shape
        if x + width > columns or y + height > rows:
            raise ValueError(f"ROI extends beyond the saved frame ({columns} columns, {rows} rows).")
        report["roi"] = {
            "x": x,
            "y": y,
            "metrics": analyze_array(image[y:y + height, x:x + width]),
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Report raw DN statistics for one trusted .npy image."
    )
    parser.add_argument("path", type=Path, help="explicit path to a local .npy file")
    parser.add_argument("--data-origin", required=True, choices=_DATA_ORIGINS)
    parser.add_argument("--source-record-ref", help="required for real_measurement")
    parser.add_argument(
        "--roi", nargs=4, type=int, metavar=("X", "Y", "WIDTH", "HEIGHT"),
        help="optional rectangle in zero-based saved-frame coordinates",
    )
    args = parser.parse_args()
    try:
        report = analyze_npy(
            args.path, data_origin=args.data_origin, source_record_ref=args.source_record_ref,
            roi=args.roi,
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

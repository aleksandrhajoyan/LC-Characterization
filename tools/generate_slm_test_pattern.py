"""Generate an offline uint8 SLM test pattern as a new NPY file."""

import argparse
import json
import os
from pathlib import Path
import stat

import numpy as np


def _matrix(text):
    try:
        matrix = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"--matrix must be a valid JSON matrix: {exc}") from exc
    if not isinstance(matrix, list) or len(matrix) != 4 or any(
        not isinstance(row, list) or len(row) != 4 for row in matrix
    ):
        raise ValueError("--matrix must have exactly 4 rows and 4 columns")
    for row_index, row in enumerate(matrix):
        for column_index, code in enumerate(row):
            if type(code) is not int or not 0 <= code <= 255:
                raise ValueError(f"--matrix[{row_index}][{column_index}] must be an integer in 0..255")
    return matrix


def _output_path(path):
    if path.suffix.lower() != ".npy" or ".." in path.parts:
        raise ValueError("--output must name a local .npy file without parent traversal")
    if path.anchor and not path.is_absolute():
        raise ValueError("--output requires an absolute or ordinary relative path")
    path = path.absolute()
    if os.name == "nt" and (
        path.anchor.startswith("\\\\")
        or path.is_reserved()
        or any(":" in part or part.endswith((".", " ")) for part in path.parts[1:])
    ):
        raise ValueError("--output must be an ordinary local Windows path")
    for parent in reversed(path.parents):
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"--output parent contains a symlink or reparse point: {parent}")
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"--output parent is not a directory: {parent}")
    return path


def _pattern(matrix, width, height):
    block_height, block_width = height // 4, width // 4
    image = np.empty((height, width), dtype=np.uint8)
    for row_index, row in enumerate(matrix):
        top = row_index * block_height
        for column_index, code in enumerate(row):
            left = column_index * block_width
            image[top:top + block_height, left:left + block_width] = code
    # Adding 128 modulo 256 is equivalent to toggling the most significant bit.
    image[:, ::2] ^= 128
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--matrix", required=True, help="4x4 JSON matrix of integer codes")
    parser.add_argument("--width", required=True, type=int, help="canvas width in pixels")
    parser.add_argument("--height", required=True, type=int, help="canvas height in pixels")
    parser.add_argument("--output", required=True, type=Path, help="new local .npy file")
    args = parser.parse_args()
    try:
        matrix = _matrix(args.matrix)
        if any(size <= 0 or size % 4 for size in (args.width, args.height)):
            raise ValueError("--width and --height must be positive integers divisible by four")
        output = _output_path(args.output)
        image = _pattern(matrix, args.width, args.height)
        with output.open("xb") as stream:
            np.save(stream, image, allow_pickle=False)
    except FileExistsError:
        parser.error(f"output already exists: {args.output}")
    except MemoryError:
        parser.error("canvas allocation failed for the requested dimensions")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

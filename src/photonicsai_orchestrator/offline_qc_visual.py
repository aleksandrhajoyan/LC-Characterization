"""Render one hash-verified Mono8 frame from an offline QC review packet."""

import argparse
import base64
import hashlib
from html import escape
import io
import json
import math
from pathlib import Path
import stat
import struct
import zlib

import numpy as np

from photonicsai_analyst.npy_analysis import _NPY_MAGIC, _read_npy_bytes

from .offline_qc import _local_path, _text, _unique_fields, _unlinked_mode


ENDPOINT_COLORS = ("#35bdf6", "#303744", "#ff826e")


def _select_frame(packet_path, number):
    path = _local_path(packet_path, Path.cwd(), "packet", suffix=".json")
    if not stat.S_ISREG(_unlinked_mode(path, "packet")):
        raise ValueError("packet must name a regular JSON file")
    packet = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_fields)
    if not isinstance(packet, dict) or packet.get("operation") != "offline_frame_qc":
        raise ValueError("expected an offline_frame_qc review packet")
    status = packet.get("status")
    if status == "needs_clarification":
        raise ValueError(f"packet needs_clarification: {packet.get('message', 'Resolve the missing field.')}")
    if status != "awaiting_human_review":
        raise ValueError(f"expected packet status awaiting_human_review, got {status!r}")
    report = packet["computed_output"]["analyst_report"]
    origin = report["session_origin"]
    if origin not in ("test_fixture", "historical_measurement", "own_measurement"):
        raise ValueError("Analyst report has an unsupported session_origin")
    frames = report["frames"]
    if not isinstance(frames, list) or not 1 <= number <= len(frames):
        raise ValueError("--frame-number must select an entry in the Analyst frames list (starting at 1)")
    return origin, frames[number - 1]


def _verified_image(path, frame, number):
    expected = _text(frame["sha256"], "packet frame SHA-256").lower()
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise ValueError("packet frame SHA-256 must contain 64 hexadecimal digits")
    data = _read_npy_bytes(path)
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected:
        raise ValueError(
            f"SHA-256 mismatch for {path.name} and Analyst frame {number}: "
            f"expected {expected}, got {digest}"
        )
    if not data.startswith(_NPY_MAGIC):
        raise ValueError("expected a NumPy .npy file signature")
    with io.BytesIO(data) as stream:
        image = np.load(stream, allow_pickle=False, max_header_size=10_000)
        if stream.tell() != len(data):
            raise ValueError("unexpected bytes after the .npy array")
    if image.ndim != 2 or not image.size or image.dtype != np.uint8:
        raise ValueError("visual review requires a nonempty two-dimensional Mono8 (uint8) array")
    return image, digest


def _stats_row(metrics, label, width, height):
    counts = (metrics["width_px"], metrics["height_px"], metrics["pixel_count"], metrics["bit_depth"])
    total = width * height
    if any(type(count) is not int for count in counts) or counts != (width, height, total, 8):
        raise ValueError(f"{label} dimensions, pixel count or bit depth disagree with the review scope")
    cells = []
    for key in ("zero_code_fraction", "maximum_code_fraction"):
        fraction = metrics[key]
        if type(fraction) not in (int, float) or not 0 <= fraction <= 1:
            raise ValueError(f"{label} has an invalid {key}")
        count = round(fraction * total)
        if not math.isclose(fraction * total, count, rel_tol=0, abs_tol=1e-7):
            raise ValueError(f"{label} has a {key} inconsistent with its pixel count")
        cells.append(f"<td>{count}/{total} ({fraction * 100:.6g}%)</td>")
    return f'<tr><th scope="row">{label}</th>{"".join(cells)}</tr>'


def _png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def _png_data_urls(image, *, include_endpoints=True):
    height, width = image.shape
    # PNG filter 0 leaves each row's stored codes unchanged.
    scanlines = np.empty((height, width + 1), dtype=np.uint8)
    scanlines[:, 0] = 0
    scanlines[:, 1:] = image
    image_data = _png_chunk(b"IDAT", zlib.compress(scanlines))
    encodings = [(0, b"")]
    if include_endpoints:
        palette = [bytes.fromhex(color[1:]) for color in ENDPOINT_COLORS]
        encodings.append((3, _png_chunk(b"PLTE", palette[0] + palette[1] * 254 + palette[2])))
    for color_type, colors in encodings:
        header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
        png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header) + colors + image_data + _png_chunk(b"IEND", b"")
        yield "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _render(image, filename, origin, digest, frame):
    height, width = image.shape
    rows = _stats_row(frame["metrics"], "Full frame (entire saved array)", width, height)
    outline = roi_caption = roi_detail = ""
    if "roi" in frame:
        roi = frame["roi"]
        x, y = roi["x"], roi["y"]
        w, h = roi["metrics"]["width_px"], roi["metrics"]["height_px"]
        if (any(type(value) is not int for value in (x, y, w, h))
                or min(x, y) < 0 or min(w, h) <= 0 or x + w > width or y + h > height):
            raise ValueError("Analyst saved-array ROI is invalid or extends beyond the saved array")
        rows += _stats_row(roi["metrics"], "Saved-array ROI", w, h)
        outline = (
            f'<span class="roi-outline" aria-hidden="true" style="left:{100*x/width}%;'
            f'top:{100*y/height}%;width:{100*w/width}%;height:{100*h/height}%"></span>'
        )
        roi_caption = f'<p><span class="roi-key"></span> Saved-array ROI (x={x}, y={y}, width={w}, height={h})</p>'
        detail_image, = _png_data_urls(image[y:y + h, x:x + w], include_endpoints=False)
        detail_width = min(800, max(1, 480 * w / h))
        roi_detail = f"""  <div class="views">
    <figure class="roi-detail">
      <figcaption><h2>Saved-array ROI detail</h2>Fixed scale 0–255 (black to white)</figcaption>
      <div class="raster" style="max-width: {detail_width:.12g}px">
        <img src="{detail_image}" width="{w}" height="{h}" alt="Grayscale pixels from the saved-array ROI">
      </div>
    </figure>
  </div>
"""
    grayscale, endpoints = _png_data_urls(image)
    legend = "".join(
        f'<li><span class="swatch" style="background:{color}"></span>{label}</li>'
        for color, label in zip(ENDPOINT_COLORS, ("Code 0", "Codes 1–254", "Code 255"), strict=True)
    )
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Offline Mono8 frame review</title>
<style>
  body {{ max-width: 68rem; margin: 2rem auto; padding: 0 1.25rem; font: 1rem/1.5 system-ui, sans-serif;
          color: #182133; background: #f4f6fa; overflow-wrap: anywhere; }}
  h1, h2 {{ line-height: 1.2; }}
  h1 {{ margin-bottom: .35rem; }}
  h2 {{ font-size: 1.15rem; margin: 0 0 .45rem; }}
  p {{ margin: .5rem 0; }}
  .views {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 25rem), 1fr));
            gap: 1rem; margin: 1rem 0; }}
  figure {{ background: white; border: 1px solid #cbd2df; border-radius: .5rem; margin: 0; padding: 1rem; }}
  .raster {{ position: relative; width: 100%; max-width: {min(520, 400 * width / height):.12g}px;
             margin: .75rem 0; outline: 1px solid #303744; }}
  .raster img {{ display: block; width: 100%; height: auto; image-rendering: pixelated; }}
  .roi-outline {{ position: absolute; outline: 2px solid #facc15; box-shadow: 0 0 0 3px #151515; }}
  .legend {{ display: flex; gap: .35rem 1rem; flex-wrap: wrap; list-style: none; padding: 0; margin: .5rem 0; }}
  .swatch, .roi-key {{ display: inline-block; width: .85em; height: .85em; margin-right: .35em;
                        border: 1px solid #303744; vertical-align: -.04em; }}
  .roi-key {{ background: #facc15; }}
  table {{ border-collapse: collapse; background: white; font-variant-numeric: tabular-nums; }}
  th, td {{ border: 1px solid #cbd2df; padding: .4rem .65rem; text-align: left; }}
  .notes {{ margin-top: 1rem; }}
</style>
<main>
  <h1>Offline Mono8 frame review</h1>
  <p><strong>{escape(filename)}</strong> · Origin <code>{escape(origin)}</code> · {width} columns × {height} rows</p>
  <p>Saved-array origin (0, 0) is the top-left pixel. Columns increase rightward and rows increase downward.</p>
  <div class="views">
    <figure>
      <figcaption><h2>Grayscale frame</h2>Fixed scale 0–255 (black to white)</figcaption>
      <div class="raster"><img src="{grayscale}" width="{width}" height="{height}"
        alt="Stored grayscale codes on a fixed black-to-white scale">{outline}</div>
      {roi_caption}
    </figure>
    <figure>
      <figcaption><h2>Endpoint pixels</h2>Stored codes in the same saved-array coordinates</figcaption>
      <div class="raster"><img src="{endpoints}" width="{width}" height="{height}"
        alt="Stored codes colored by endpoint category">{outline}</div>
      <ul class="legend" aria-label="Endpoint color legend">{legend}</ul>
    </figure>
  </div>
{roi_detail}  <section aria-labelledby="stats">
    <h2 id="stats">Analyst endpoint statistics</h2>
    <table>
      <thead><tr><th scope="col">Pixel population</th><th scope="col">Code 0</th><th scope="col">Code 255</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </section>
  <div class="notes">
    <p>Sensor acquisition-window offset and optical first-order registration require independent evidence.</p>
    <p>Approximately 5% at code 255 is mentor-reported tuning context only.</p>
    <p>Verified SHA-256 <code>{digest}</code></p>
  </div>
</main>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("packet", help="existing offline_qc JSON packet")
    parser.add_argument("frame", help="selected local .npy file")
    parser.add_argument("--frame-number", required=True, type=int, help="Analyst frame entry, starting at 1")
    parser.add_argument("--output", required=True, help="new local .html file")
    args = parser.parse_args()
    try:
        origin, frame = _select_frame(args.packet, args.frame_number)
        path = _local_path(args.frame, Path.cwd(), "frame", suffix=".npy")
        image, digest = _verified_image(path, frame, args.frame_number)
        output = _local_path(args.output, Path.cwd(), "output", suffix=".html")
        if not stat.S_ISDIR(_unlinked_mode(output.parent, "output directory")):
            raise ValueError("output parent must be a directory")
        page = _render(image, path.name, origin, digest, frame)
        stream = output.open("x", encoding="utf-8", newline="\n")
        try:
            with stream as report:
                report.write(page)
        except BaseException as write_error:
            try:
                output.unlink(missing_ok=True)
            except OSError as cleanup_error:
                raise OSError(
                    f"{write_error}; could not remove incomplete report: {cleanup_error}"
                ) from write_error
            raise
    except (KeyError, TypeError) as exc:
        parser.error(f"invalid packet or frame data: {exc}")
    except (OSError, ValueError, EOFError, OverflowError, RecursionError, MemoryError) as exc:
        parser.error(str(exc) or type(exc).__name__)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

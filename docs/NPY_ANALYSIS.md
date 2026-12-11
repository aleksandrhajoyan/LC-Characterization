# Offline NPY image analysis

C20A adds an offline numerical quality check for one grayscale image. It uses
Python and NumPy, verified with CPython 3.12.10 and NumPy 2.5.2. The separate
[Measurement Input v1](MEASUREMENT_INPUT_V1.md) bundle validator retains its
existing API, CLI, and PNG contract.

## Run the CLI

From the repository root in PowerShell, supply an existing local `.npy` file
and declare its origin. `PYTHONPATH` here is process-local.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -B -m photonicsai_analyst.npy_analysis 'C:\path\to\test_fixture.npy' --data-origin test_fixture
```

Use `--data-origin real_measurement` for an authorized acquired image and
provide `--source-record-ref` with an explicit nonblank source-record
identifier. The report preserves the declaration and reference as supplied.
For `test_fixture`, an omitted reference appears as JSON `null`. The CLI
does not open the reference or authenticate provenance. Acquisition metadata
stays absent.

A successful run exits 0 and prints one JSON object to stdout, with
`data_origin`, `source_record_ref`, `sha256`, and `metrics`. Rejected inputs
and usage errors exit 2 with a diagnostic on stderr and no report on stdout.

### Optional region of interest

For the single-frame CLI, supply a rectangle in the saved frame:

```powershell
python -B -m photonicsai_analyst.npy_analysis 'C:\path\to\test_fixture.npy' --data-origin test_fixture --roi 2 1 3 2
```

The four integers are `X Y WIDTH HEIGHT`. X counts columns and Y counts
rows from zero. The rectangle selects `[y:y+height, x:x+width]`. Origins
must be nonnegative, sizes must be positive, and a rectangle may end
exactly at the right or bottom edge. The operator supplies these coordinates
in the saved array. The analysis makes no inference about the SLM footprint,
sensor offset, or a pass/fail threshold.

With an ROI, the report adds `roi.x`, `roi.y`, and `roi.metrics`. Its
`width_px`, `height_px`, and `pixel_count` describe the selected rectangle.
Full-frame results stay in `metrics`. Each set of endpoint fractions uses
its own `pixel_count` as the denominator. The hash identifies the original
NPY bytes. Both sets of metrics use one decode, and no cropped file is
written. Without an ROI, the report has its original fields.

## Fixed-drive session frame QC

With the same PowerShell `PYTHONPATH`, name each local input in report order.
The example uses two synthetic fixtures in the current directory.

```powershell
python -B -m photonicsai_analyst.frame_qc_workflow test_fixture --frame fixture_a.npy --frame fixture_b.npy
```

Supply one session origin. Repeat `--frame PATH [SOURCE_RECORD_REF]` for each
input, quoting values that contain spaces. For `historical_measurement` and
`own_measurement`, each path requires its own nonblank reference immediately
after it. References are recorded verbatim without opening them. The workflow
prints one JSON report with each frame's SHA-256, zero-code and maximum-code
fractions, and remaining Analyst metrics. A rejected input sends a diagnostic
to stderr and leaves stdout empty. Fixture results validate software only.

## Python API

With the same source path configured, start `python -B` and use the array API
directly. This example uses a synthetic `test_fixture` array.

```python
import numpy as np
from photonicsai_analyst.npy_analysis import analyze_array, analyze_npy

test_fixture = np.array([[0, 1024], [65535, 65535]], dtype=">u2")
metrics = analyze_array(test_fixture)

# Optional file-based analysis of an existing synthetic fixture.
report = analyze_npy(r"C:\path\to\test_fixture.npy", data_origin="test_fixture")
```

`analyze_array` accepts a nonempty two-dimensional NumPy array with `uint8`
or `uint16` samples in either byte order. Masked arrays and inputs with a
channel dimension are rejected. The array API reports metrics only. It does
not modify the array or attach a provenance declaration. `analyze_npy`
requires a declaration and returns the same report as the CLI. The API uses
`ValueError` for input rejections and can raise `OSError` on filesystem errors.
Pass `roi=(x, y, width, height)` to `analyze_npy` to include the optional
region report.

Metrics include image dimensions, pixel count, stored dtype bit depth,
minimum, maximum, mean, population standard deviation (`ddof=0`), and the
fractions of zero and maximum representable codes. Mean and standard
deviation accumulate in float64. Sample values remain in raw digital numbers
(DN). `maximum_code_fraction` counts 255 for `uint8` and 65535 for `uint16`.
The camera's effective bit depth, physical saturation, calibrated optical
power, transmission, scattering efficiency, and voltage response cannot be
established from these metrics.

## File handling and limits

- Provide one regular `.npy` file. The adapter rejects symlinks and reparse
  points reported by the OS in the input path or its ancestors. It also
  rejects `..`, Windows UNC/device paths, alternate data streams, and
  Windows path components with trailing dots or spaces.
- The limit is 64 MiB (67,108,864 bytes), including the NPY header. This
  accommodates a 4096 × 4096 `uint16` frame with room for its header. The
  adapter uses NumPy's NPY decoder with `allow_pickle=False` and a
  10,000-byte header limit. NPZ, other formats, and trailing bytes after the
  array are rejected.
- The decoder and SHA-256 use the same immutable byte buffer. The adapter
  opens the source read-only and writes the report to stdout through the CLI.
- Supply trusted local files from a stable directory. Path checks have a
  race window if another process replaces a path component during the read.
  The file size limit bounds bytes read, while NumPy can allocate memory based
  on a malformed header and statistics may allocate additional memory. This
  interface is unsuitable for hostile uploads. A SHA-256 identifies the
  bytes used for analysis, independent of the declared origin.

Run the existing and new tests from the repository root with the same
`PYTHONPATH` and `python -B -m unittest discover -s tests -v`.

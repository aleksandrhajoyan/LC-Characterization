# Offline frame-QC review packet

From the home repository root in PowerShell, run this example using the
existing Python and NumPy environment. It creates two temporary synthetic
frames, writes a UTF-8 request, and runs the Local Orchestrator CLI.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$qcFixtureDir = Join-Path ([IO.Path]::GetTempPath()) ([Guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $qcFixtureDir | Out-Null
$qcRequestPath = Join-Path $qcFixtureDir 'request.json'
$qcRequest = @'
{
  "workflow_id": "fixture-review",
  "operation": "offline_frame_qc",
  "scientist": {
    "question": "Which stored endpoints do these synthetic camera frames occupy?",
    "review_criterion": "Check zero-code and maximum-code fractions for both frames."
  },
  "experimentalist": {
    "data_description": "Two synthetic uint8 frames.",
    "known_limitations": ["No acquired measurements."]
  },
  "session_origin": "test_fixture",
  "frames": [
    {"path": "fixture_a.npy", "source_record_ref": "synthetic fixture A"},
    {"path": "fixture_b.npy", "source_record_ref": "synthetic fixture B"}
  ]
}
'@
[IO.File]::WriteAllText($qcRequestPath, $qcRequest)
python -B -c "import sys, numpy as np; from pathlib import Path; p = Path(sys.argv[1]); np.save(p / 'fixture_a.npy', np.array([[0,255],[255,2]], dtype=np.uint8)); np.save(p / 'fixture_b.npy', np.array([[1,2],[3,4]], dtype=np.uint8))" $qcFixtureDir
python -B -m photonicsai_orchestrator.offline_qc $qcRequestPath
```

### Dataset directory

By default, the request's parent directory is the dataset root. To keep the
request separate from its frames, continue the example by moving the two
fixtures to a dataset subdirectory. The request JSON stays in its original
directory.

```powershell
$qcDataRoot = Join-Path $qcFixtureDir 'dataset'
New-Item -ItemType Directory -Path $qcDataRoot | Out-Null
Move-Item -LiteralPath (Join-Path $qcFixtureDir 'fixture_a.npy'),(Join-Path $qcFixtureDir 'fixture_b.npy') -Destination $qcDataRoot
python -B -m photonicsai_orchestrator.offline_qc $qcRequestPath --data-root $qcDataRoot
```

Each request names at least one frame in JSON array order. Relative frame
paths start at the selected root. A relative `--data-root` starts at the
caller's working directory. An absolute frame path must name a file below
the selected root and use the same spelling for the root's path components,
including case. Only the CLI selects the root.

The orchestrator checks containment before inspecting a candidate path. It
rejects parent traversal, special Windows paths, and symlink or reparse
components in the root and frame paths. Every frame must be a regular file
before the Analyst starts. Use trusted local directories that stay stable
through validation and analysis, since another process could otherwise
replace a path component between checks.

### Analysis scope and session region of interest

Set the optional top-level `analysis_scope` to `"full_frame"` for an
intentional full-frame request, or to `"roi"` for a shared region of interest.
The Scientist and Experimentalist text has no effect on scope. With
`analysis_scope` omitted, a request without `roi` runs full-frame QC and a
request with valid `roi` runs ROI QC. A `roi` field is invalid with
`"full_frame"`. A supplied `roi` must be an object with valid coordinates.

An otherwise valid `"roi"` request with the `roi` field absent exits 0 with
status `needs_clarification`, `missing_field` set to `"roi"`, and a message
asking for coordinates. The Analyst runs only after the operator supplies
the rectangle and resubmits. Check `status` before reading computed metrics.

Add one top-level `"roi": {"x": 2, "y": 1, "width": 3, "height": 2}` to the
request to analyze the same rectangle in each frame. X counts columns and Y
counts rows from zero in each saved array. Use all four integer fields, with
nonnegative origins and positive dimensions. Per-frame ROI fields are
rejected. A rectangle outside any saved frame rejects the entire session.
A shared rectangle alone does not verify optical alignment across acquisitions.

Continue the dataset example with two larger synthetic fixtures. Submit an
explicit ROI request, then complete the clarification by adding the rectangle
to the same request and rerunning the command.

```powershell
@'
from pathlib import Path
import sys
import numpy as np

root = Path(sys.argv[1])
a = np.full((4, 6), 10, dtype=np.uint8)
a[0, 0] = a[1, 2] = 0
a[1, 3] = a[2, 4] = a[3, 5] = 255
b = np.array([[255, 0, 10, 10, 10],
              [10, 10, 0, 10, 255],
              [10, 10, 255, 0, 10]], dtype=np.uint8)
np.save(root / "fixture_a.npy", a, allow_pickle=False)
np.save(root / "fixture_b.npy", b, allow_pickle=False)
'@ | python -B - $qcDataRoot
$qcRoiRequest = $qcRequest | ConvertFrom-Json
$qcRoiRequest | Add-Member -NotePropertyName analysis_scope -NotePropertyValue 'roi'
$qcRoiRequestPath = Join-Path $qcFixtureDir 'request_roi.json'
[IO.File]::WriteAllText($qcRoiRequestPath, ($qcRoiRequest | ConvertTo-Json -Depth 6))
python -B -m photonicsai_orchestrator.offline_qc $qcRoiRequestPath --data-root $qcDataRoot

$qcRoiRequest | Add-Member -NotePropertyName roi -NotePropertyValue @{x=2; y=1; width=3; height=2}
[IO.File]::WriteAllText($qcRoiRequestPath, ($qcRoiRequest | ConvertTo-Json -Depth 6))
python -B -m photonicsai_orchestrator.offline_qc $qcRoiRequestPath --data-root $qcDataRoot
```

Within `computed_output.analyst_report.frames`, each frame has full-frame
`metrics` and, when requested, `roi.x`, `roi.y` and `roi.metrics`. Each set
of endpoint fractions uses the `pixel_count` in its own metrics. To call the
Analyst session CLI directly, supply `--roi X Y WIDTH HEIGHT` once.
The explicit ROI review packet also includes a top-level
`interpretation_limit`. Saved-array coordinates define the pixel population
for numerical QC. Identifying the physical first-order SLM image requires
independent registration evidence.

### References and review

Both `historical_measurement` and
`own_measurement` require a nonblank `source_record_ref` on every frame.
For `test_fixture` the field may be omitted. Supply references without a
leading hyphen or NUL so they can be passed as values to the Analyst CLI.
`known_limitations` is a list of nonblank strings and can be empty.
The other fields in the first request example are required. Unknown fields
are rejected.

The review packet carries the original role text under `supplied_input` and the
complete [frame-QC report](NPY_ANALYSIS.md#fixed-drive-session-frame-qc) under
`computed_output.analyst_report`. Its status is `awaiting_human_review`.
The reviewer evaluates the submitted criterion against the listed frame
sources and metrics. Source references are recorded as supplied, and file
hashes identify the analyzed bytes. Fixture results exercise the software.
An invalid request or failed analysis exits 2 with a stderr diagnostic and
empty stdout.

### Single-frame source-record review

For a single-frame request, use this operator convention. Keep the completed
first-frame record beside `request.json` and enter its exact filename in
`frames[0].source_record_ref`. The CLI carries the reference as supplied and
does not open the record.

At human review, open the referenced record relative to `request.json`, even
when `--data-root` selects a separate frame directory. Check that the saved
frame filename in the record matches the filename in `path` for the frame in
`computed_output.analyst_report.frames`. Compute the SHA-256 of that saved
`.npy` and compare it with both the record's `Raw frame path / SHA-256` entry
and the frame's `sha256` in the Analyst report. If the record cannot be
located or any of the values disagree, leave the association unresolved
until the discrepancy is corrected.

### Static visual review of one saved Mono8 frame

Continue the larger synthetic ROI example above. Capture the existing JSON
packet and select fixture A, the first entry in
`computed_output.analyst_report.frames`. Open the resulting self-contained
HTML in a local browser to see the grayscale and endpoint overviews. When
the packet includes an ROI, the **Saved-array ROI detail** shows the exact
crop from the hash-verified frame at a larger scale, with the same fixed
0–255 grayscale and aspect ratio.

```powershell
$qcPacketPath = Join-Path $qcFixtureDir 'review_packet.json'
$qcPacket = python -B -m photonicsai_orchestrator.offline_qc $qcRoiRequestPath --data-root $qcDataRoot
if ($LASTEXITCODE -ne 0) { throw 'Offline QC failed' }
[IO.File]::WriteAllLines($qcPacketPath, [string[]]$qcPacket, [Text.UTF8Encoding]::new($false))
$qcFramePath = Join-Path $qcDataRoot 'fixture_a.npy'
$qcVisualPath = Join-Path $qcFixtureDir 'fixture_a_review.html'
python -B -m photonicsai_orchestrator.offline_qc_visual $qcPacketPath $qcFramePath --frame-number 1 --output $qcVisualPath
if ($LASTEXITCODE -ne 0) { throw 'Visual review failed' }
Invoke-Item -LiteralPath $qcVisualPath
```

For another saved frame, supply its local `.npy` path, the corresponding
one-based Analyst entry number, and a new `.html` output path. The renderer
checks the packet status and verifies the selected file against that entry's
SHA-256 before decoding the same bytes. A hash mismatch or
`needs_clarification` packet exits 2 with a diagnostic and creates no report.
Use an existing output directory. Existing files are protected from overwrite.

Fixture A has 3/24 pixels at code 255 in the full frame (the entire saved
array) and 2/6 in the saved-array ROI at x=2, y=1, width=3, height=2. A
full-frame-only packet displays without an outline, detail view, or ROI
statistics.
The top-left saved pixel is (0, 0). Sensor acquisition-window offset and
optical first-order registration require independent observations.
Approximately 5% at code 255 is mentor-reported tuning context only.

### Record a human decision for one saved packet

After inspecting an `awaiting_human_review` packet, save a separate review
record with `--decision accept` or `--decision request_revision`. Supply a
nonblank `--rationale` describing the conclusion you accept or the correction
you request. This test example uses the saved synthetic ROI packet above.

```powershell
python -B -m photonicsai_orchestrator.offline_qc_review $qcPacketPath --decision accept --rationale '[TEST ONLY] Accept the numerical saved-array ROI result of 2/6 pixels at code 255. First-order optical registration remains unresolved.' --output (Join-Path $qcFixtureDir 'human_review.json')
```

Choose a new output path in an existing local directory. The record stores
the workflow ID, SHA-256 of the exact packet bytes, decision and rationale.
The decision applies only to review of that packet. The CLI preserves the
packet and any existing output. An invalid packet or failed write exits 2
with a diagnostic on stderr.

### C38A Responses API trial on synthetic fixture A

For an authorized live trial, open PowerShell in the checkout's `src`
directory with the existing Python and NumPy environment and
`OPENAI_API_KEY` available in the terminal. Run this single command. It
sends up to three requests to the Responses API using `gpt-4.1-mini`.

```powershell
python -B -m photonicsai_orchestrator.offline_qc_responses --live --output-dir (Join-Path ([IO.Path]::GetTempPath()) 'photonicsai-qc-runs')
```

Replace `--output-dir` with the path where you want to keep the evidence.
Each invocation creates a fresh `run-*` directory and prints the contents
of `stage_report.json`, including the run path and stage outcomes. The
directory retains `fixture_a.npy` and the stage report on an HTTP or role
validation failure. A successful run also saves `review_packet.json`
with status `awaiting_human_review`. Compare the Analyst's frame SHA-256
with the saved fixture and check for code 255 in 2/6 ROI pixels and 3/24
full-frame pixels.

`--help` and invocations missing `--live` make zero HTTP requests. The
command exits 1 after an unsuccessful trial and 2 for command or setup
errors. The scripted replay remains available from the same directory.

```powershell
python -B -m photonicsai_orchestrator.offline_qc_handoff --scripted-c33a
```

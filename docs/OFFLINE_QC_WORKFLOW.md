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

### References and review

Both `historical_measurement` and
`own_measurement` require a nonblank `source_record_ref` on every frame.
For `test_fixture` the field may be omitted. Supply references without a
leading hyphen or NUL so they can be passed as values to the Analyst CLI.
`known_limitations` is a list of nonblank strings and can be empty.
Every other field in the example is required. Unknown fields are rejected.

The packet carries the original role text under `supplied_input` and the
complete [frame-QC report](NPY_ANALYSIS.md#fixed-drive-session-frame-qc) under
`computed_output.analyst_report`. Its status is `awaiting_human_review`.
The reviewer evaluates the submitted criterion against the listed frame
sources and metrics. Source references are recorded as supplied, and file
hashes identify the analyzed bytes. Fixture results exercise the software.
An invalid request or failed analysis exits 2 with a stderr diagnostic and
empty stdout.

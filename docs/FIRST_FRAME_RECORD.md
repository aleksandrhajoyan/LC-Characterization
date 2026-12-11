# First own camera frame record

## Prepared offline pattern reference

Recreate the reference from the repository root in PowerShell. Set
`$slmOutput` to a new local NPY path in an existing directory.

```powershell
$slmMatrix = '[[200,10,128,255],[0,1,127,129],[2,64,192,254],[3,100,250,42]]'
$slmOutput = 'C:\path\to\new-pattern-1920x1152.npy'
python -B tools/generate_slm_test_pattern.py --matrix $slmMatrix --width 1920 --height 1152 --output $slmOutput
```

Verified on ALEX with Python 3.12.10 and NumPy 2.5.2. Two NPY files were
byte-identical. Both reopened with `allow_pickle=False` as `uint8` arrays
of shape `(1152, 1920)`. An independent matrix lookup and global even-column
`+128 mod 256` check matched all 2,211,840 pixels in each file.

| Offline NPY | SHA-256 |
|---|---|
| 1920 columns × 1152 rows, prepared reference | `a49e31430048a93fda4159e3f67ec862a56f5a2fd4472617c7724abc590388f4` |
| 12 columns × 8 rows, C28A regression fixture | `40dc5445e99cf7c8103570fb72a544cd8b853db9c9031331ce50a6e015ea9edd` |

The reported SLM canvas is used here for offline generation. Device upload
format and optical alignment remain unverified. This form records
observations. Authorization and device settings come from the separately
approved run.

## Blank operator record

Leave observation fields blank until recorded. Enter `UNKNOWN` wherever an
item is unverified. Include a time-zone offset or name with the timestamp.

| Field | Operator entry |
|---|---|
| Run ID / frame ID | |
| Operator / timestamp with time zone | |
| Approval reference | |
| Prepared pattern reference (identifier or path, SHA-256) | |
| Confirmed pattern identity and actual display state | |
| Confirmed active SLM area and coordinate convention, if known | |
| LC condition / illumination | |
| Camera profile / `shutter_raw` | |
| Shutter factor / unit / evidence source, if established | |
| Camera crop origin / binning, if known | |
| Saved frame width × height / dtype | |
| Analysis ROI `(x, y, width, height)` in saved-array coordinates | |
| Evidence that the ROI contains the first-order SLM image, if established | |

Complete the following only after an authorized run.

| Field | Operator entry |
|---|---|
| Raw frame path / SHA-256 | |
| Source-record reference | |
| Acquisition outcome | |
| Cleanup outcome | |

For the Source-record reference field in a single-frame QC request, follow the
[single-frame source-record review](OFFLINE_QC_WORKFLOW.md#single-frame-source-record-review) procedure.

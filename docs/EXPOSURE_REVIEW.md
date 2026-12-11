# Offline exposure comparison

From the repository root in PowerShell, supply a saved
[C26 offline frame QC packet](OFFLINE_QC_WORKFLOW.md) and an operator-prepared
series record. Both inputs are trusted local UTF-8 JSON files.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -B -m photonicsai_analyst.exposure_review .\packet.json .\series.json
```

The packet must contain a session origin and frames under
`computed_output.analyst_report`. Each frame needs an identical saved-array
ROI rectangle, stored 8-bit ROI metrics, a pixel count consistent with the
rectangle, and finite zero- and maximum-code fractions in `[0, 1]`. The
saved ROI coordinates describe array pixels. Optical registration across
acquisitions requires separate evidence.

## Series record

- `lc_condition` identifies one operator-declared LC condition.
- `held_fixed` lists the conditions the operator declares were held fixed,
  such as illumination, optical alignment, or the saved ROI. An empty list
  displays as “none declared.”
- `frames` lists one record per packet frame. Each record supplies the
  exact `source_record_ref`, its 64-digit hexadecimal `sha256`, and the
  observed `shutter_raw` as a nonnegative integer. Booleans are rejected.
- Set `acquisition_order_known` to `true` only when the list is in known
  acquisition-record order. Omit it or set it to `false` to use packet
  order. The table labels the order it uses.

The join uses the reference and digest together, independent of input
order. Digest hex letter case is ignored. Duplicate, missing, and extra
matches are errors. Only the two supplied JSON files are read. References
and hashes are compared as recorded, without opening linked records or
raw images.

The following example uses synthetic fixture values and lists C, B, A.
With the matching packet ordered A, B, C, it prints A, B, C.

```json
{
  "lc_condition": "Synthetic fixed-drive condition",
  "held_fixed": ["Synthetic illumination label", "Saved-array ROI"],
  "acquisition_order_known": false,
  "frames": [
    {
      "source_record_ref": "fixture-C",
      "sha256": "57915f2b4980808c69abebd510e181667c240f32bf64737739f451c26fdf4237",
      "shutter_raw": 30
    },
    {
      "source_record_ref": "fixture-B",
      "sha256": "1aa4ae81acbfabb4926ff512d65cd82c893aa59815ac5f7c49214c05b3541280",
      "shutter_raw": 20
    },
    {
      "source_record_ref": "fixture-A",
      "sha256": "454388f4fb2ee581f96fa584593900ec17a8f5c2107b5953f84879cb48866241",
      "shutter_raw": 10
    }
  ]
}
```

## Reading the table

Endpoint percentages use the saved ROI pixel count. The signed deviation
in percentage points is `100 * maximum_code_fraction - 5`. Every row tied
for the smallest absolute deviation is marked `yes` in the Closest column.
The comparison uses the saved fractions before rounding for display. The
mentor's approximate 5% target is a comparison reference. The table ranks
observed frames only and displays shutter values in their original raw units.

The table preserves the packet's session origin and labels fixture results
as synthetic. An invalid input exits 2 with a diagnostic on stderr and
empty stdout.

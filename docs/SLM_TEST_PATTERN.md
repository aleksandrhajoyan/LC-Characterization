# Offline 4 × 4 SLM test pattern

From the repository root in PowerShell, pass the complete 4 × 4 JSON
matrix inline, the canvas dimensions in pixels, and a new local .npy path.
The command uses the existing Python and NumPy environment.

```powershell
$slmPatternMatrix = '[[200,10,128,255],[0,1,127,129],[2,64,192,254],[3,100,250,42]]'
$slmFixtureDir = Join-Path ([IO.Path]::GetTempPath()) ([Guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $slmFixtureDir | Out-Null
python -B tools/generate_slm_test_pattern.py --matrix $slmPatternMatrix --width 12 --height 8 --output (Join-Path $slmFixtureDir 'pattern-a.npy')
```

Supply integers from 0 to 255 for all 16 codes and positive dimensions
divisible by four. Each matrix entry fills a block of `height / 4` rows by
`width / 4` columns. Matrix row zero starts at the top and column zero starts
at the left. The saved array is indexed by row and then column.

After expansion, the generator adds 128 modulo 256 at saved-array columns
0, 2, 4, and so on. Parity is global across the canvas, and odd columns keep
their expanded codes. The example saves an array of shape `(8, 12)` with
this first row:

```text
[72, 200, 72, 10, 138, 10, 0, 128, 0, 255, 127, 255]
```

The output directory must already exist. The generator validates the inputs
before creating the output and opens the destination exclusively to preserve
existing files. The same matrix and dimensions reproduce the same pixel
array. The NPY stores a two-dimensional `uint8` array with pickle disabled.

`uint8` is the offline storage representation. Device upload format,
optical alignment, and physical diffraction efficiency remain unverified.

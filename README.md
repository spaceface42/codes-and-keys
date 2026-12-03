# Pure-Python 2D Barcode Generators (Aztec, QR, Micro QR)

Zero-dependency, standard-library-only Python 3 generators for **Aztec Code**, **QR Code (Model 2)**, and **Micro QR Code**, supporting crisp vector **SVG**, 1-bit pixel **PNG**, and Unicode terminal preview.

## Included Scripts

| Script | Symbology | Standard | Sizes / Variants |
| --- | --- | --- | --- |
| [`aztec.py`](aztec.py) | Aztec Code | ISO/IEC 24778 | Compact `1–4` (`15×15`–`27×27`), Full `1–32` (`19×19`–`151×151`) |
| [`qrcode.py`](qrcode.py) | QR Code (Model 2) | ISO/IEC 18004 | Versions `1–40` (`21×21`–`177×177`), EC `L`/`M`/`Q`/`H` |
| [`micro_qr.py`](micro_qr.py) | Micro QR Code | ISO/IEC 18004 | `M1` (`11×11`), `M2` (`13×13`), `M3` (`15×15`), `M4` (`17×17`) |

All three share:
- **Zero external dependencies**: Pure Python stdlib (`zlib`, `struct`, `argparse`, `dataclasses`, `functools`, `tempfile`, `xml.sax.saxutils`).
- **Vector & Pixel output**: Run-merged **SVG** (custom colors, transparent background, `--responsive` `viewBox`-only), compact **1-bit PNG** (grayscale or indexed `PLTE` + `tRNS` transparency), and Unicode half-block terminal art.
- **Failsafe CLI**: Atomic file writes, bounded stream reads, TTY binary-PNG guard, and clean error exits.
- **Unified decoding**: Auto-detect QR, Micro QR, and Aztec from binary matrices, PNG, or SVG files, including rotation handling and Reed–Solomon recovery.

---

## Quick Start

> **Shell tip (`zsh`):** Use single quotes (`'...'`) when your text contains `!` or `$` so the shell does not treat `!` as history expansion.

```bash
# Aztec Code
python3 aztec.py 'Hello, Aztec!' -o sample.svg
python3 aztec.py 'Hello, Aztec!' -o sample.png

# QR Code (Model 2)
python3 qrcode.py 'Hello, QR!' -o sample_qr.svg
python3 qrcode.py 'Hello, QR!' -o sample_qr.png

# Micro QR Code
python3 micro_qr.py 'Hello, Micro!' -o sample_micro_qr.svg
python3 micro_qr.py 'Hello, Micro!' -o sample_micro_qr.png

# Terminal preview (omit -o)
python3 aztec.py 'Hello!'

# Decode PNG/SVG files
python3 decode.py sample.png
python3 decode.py sample.svg --raw
```

Or run them directly after `chmod +x`:

```bash
./aztec.py 'https://example.com' -o aztec.svg -v
./qrcode.py 'https://example.com' --ec H -o qr.png -v
./micro_qr.py '01234' --version M1 -o m1.png -v
```

---

## CLI Reference

### Common Options (all three scripts)

| Option | Default | Description |
| --- | --- | --- |
| `data` | — | Positional text payload (UTF-8 encoded) |
| `-i`, `--input-file` | — | Read raw bytes from a file |
| `--stdin` | `false` | Read raw bytes from standard input |
| `-o`, `--output` | stdout | Output path (`.svg`, `.png`, or text) |
| `-f`, `--format` | inferred | Force `svg`, `png`, or `ascii` |
| `--scale` | `10` | Module size in pixels (`>= 1`) |
| `--border` | `2` (`4` for `qrcode.py`) | Quiet zone width in modules (`>= 0`) |
| `--fg` | `#000000` | Foreground hex color |
| `--bg` | `#ffffff` | Background hex color or `transparent` / `none` |
| `--responsive` | `false` | Omit `width`/`height` on SVG output (keep `viewBox`) |
| `-v`, `--verbose` | `false` | Print symbol metadata to stderr |

### Symbology-Specific Options

- **`aztec.py`**:
  - `--ec <0..99>`: Minimum error correction percentage (default: `23`).
  - `--compact` / `--full`: Force compact (`1–4` layers) or full-range (`1–32` layers).
  - `--layers <int>`: Force exact layer count.
  - `--eci <0..999999>`: Optional ECI header (e.g., `26` for UTF-8; omitted by default).
  - `--fnc1`: Prepend GS1/FNC1 (`FLG(0)`) indicator.
- **`qrcode.py`**:
  - `--ec {L,M,Q,H}`: Error correction level `L` (~7%), `M` (~15%, default), `Q` (~25%), `H` (~30%).
  - `--version <1..40>`: Force exact QR version.
  - `--mask <0..7>`: Force exact mask pattern.
  - `--eci <0..999999>`: Optional ECI header (e.g., `26` for UTF-8; omitted by default).
  - `--fnc1`: Prepend GS1/FNC1 (1st position) indicator.
- **`micro_qr.py`**:
  - `--version {M1,M2,M3,M4}`: Force exact Micro QR version (`M1`: numeric ≤5 digits; `M2`: numeric ≤10 / alnum ≤6; `M3`: numeric ≤23 / alnum ≤14 / byte ≤9; `M4`: numeric ≤35 / alnum ≤21 / byte ≤15).
  - `--ec {-,L,M,Q}`: Error correction level (`-` detection-only for `M1`; `L`/`M` for `M2`/`M3`; `L`/`M`/`Q` for `M4`).
  - `--mask <0..3>`: Force exact Micro QR mask pattern.

### Examples

```bash
# Read from a .txt file
python3 aztec.py -i ../texts/secret.txt -o secret_aztec.png
python3 qrcode.py -i ../texts/secret.txt --ec Q -o secret_qr.svg

# Transparent background + custom color
python3 qrcode.py 'https://example.com' --fg '#112233' --bg transparent --responsive -o badge.svg
python3 aztec.py 'Hello' --fg '#112233' --bg transparent --scale 8 -o badge.png

# Strict ISO UTF-8 ECI header (only for ECI-capable scanners)
python3 aztec.py 'Árvíztűrő tükörfúrógép' --eci 26 -o utf8_eci.png
```

---

## Python API

Each script exposes `encode_*`, `generate_*_matrix`, `to_svg`, `to_png`, and `to_ascii`:

```python
from aztec import encode_aztec, to_svg, to_png
from qrcode import encode_qr
from micro_qr import encode_micro_qr

az = encode_aztec("Hello, Aztec!", ec_percent=23)
qr = encode_qr("Hello, QR!", ec_level="M")
mq = encode_micro_qr("01234", version="M1")

svg_str = to_svg(az.matrix, module_size=10, border=2)
png_bytes = to_png(qr.matrix, module_size=8, border=4, bg_color="transparent")
```

`to_svg()` and `to_png()` both use `module_size` for the number of output pixels per barcode module. The older `scale=` keyword remains accepted by `to_png()` for compatibility.

The unified decoder is available from the package API:

```python
from pybarcode import decode_file, decode_matrix

result = decode_file("sample.png")
print(result.symbology, result.text)
```

---

## Encoding & Scanner Notes

- **ASCII vs. UTF-8**: Stick to pure ASCII when designing protocols/IDs/URLs—it is unambiguous on every scanner and packs into smaller symbols. For Unicode text, all three scripts encode `str` as UTF-8 without an ECI header by default because many consumer mobile scanners misread or ignore ECI headers; pass `--eci 26` (`aztec.py` / `qrcode.py`) only when targeting strict ECI-capable readers.
- **Micro QR reader support**: Default smartphone camera apps often do not decode Micro QR (`M1–M4`); use a Micro-QR-capable scanner or industrial reader.
- **Decoder resource limits**: PNG/SVG inputs are capped at 16 MiB, decoded PNGs at 16 million pixels, SVG matrices and direct matrices at 177×177, and irregular pixel grids are rejected.

---

## Tests

[`tests/`](tests) contains an independent pure-Python decoder and verification suite covering all 36 Aztec sizes, all 40 QR versions, all 8 Micro QR configurations, Reed-Solomon & BCH syndromes, bit-stuffing boundaries, SVG/PNG rendering, decoder resource limits, and CLI error handling:

```bash
python3 -m unittest discover -s tests -v
```

Optional interoperability tests use the independent [Segno](https://segno.readthedocs.io/) encoder to validate QR and Micro QR decoding against externally generated matrices:

```bash
python3 -m pip install segno
python3 -m unittest tests.test_interoperability -v
```

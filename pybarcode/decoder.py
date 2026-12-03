"""Unified auto-detecting barcode decoder for matrices, PNG, and SVG files."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .aztec import decode_aztec_matrix, detect_aztec
from .micro_qr import decode_micro_qr_oriented, is_micro_qr_oriented
from .qr import decode_qr_oriented, is_qr_oriented
from .render import (
    MAX_DECODE_INPUT_BYTES,
    MAX_MATRIX_SIZE,
    raster_to_module_matrix,
    read_png_pixels,
    read_svg_matrix,
)


@dataclass(frozen=True)
class DecodedBarcode:
    """Decoded barcode payload and metadata."""

    symbology: str          # "aztec", "qr", or "micro_qr"
    data: bytes
    text: str
    version: str
    ec_level: str
    eci: Optional[int] = None
    fnc1: bool = False
    corrected_errors: int = 0


def rotate_cw(mat: Sequence[Sequence[int]]) -> List[List[int]]:
    n = len(mat)
    return [[mat[n - 1 - c][r] for c in range(n)] for r in range(n)]


def decode_matrix(matrix: Sequence[Sequence[int]]) -> DecodedBarcode:
    """Auto-detect symbology (QR, Micro QR, or Aztec) and decode a 2D binary matrix."""
    mat = [list(row) for row in matrix]
    n = len(mat)
    if n < 11 or any(len(r) != n for r in mat):
        raise ValueError("Matrix must be square with size >= 11")
    if n > MAX_MATRIX_SIZE:
        raise ValueError(
            f"Matrix size {n} exceeds decode limit ({MAX_MATRIX_SIZE})"
        )

    cur = mat
    for _ in range(4):
        if is_qr_oriented(cur):
            raw, ver, ec, _, eci, fnc1, errs = decode_qr_oriented(cur)
            return DecodedBarcode(
                symbology="qr",
                data=raw,
                text=raw.decode("utf-8", errors="replace"),
                version=ver,
                ec_level=ec,
                eci=eci,
                fnc1=fnc1,
                corrected_errors=errs,
            )
        cur = rotate_cw(cur)

    cur = mat
    for _ in range(4):
        if is_micro_qr_oriented(cur):
            raw, ver, ec, _, errs = decode_micro_qr_oriented(cur)
            return DecodedBarcode(
                symbology="micro_qr",
                data=raw,
                text=raw.decode("utf-8", errors="replace"),
                version=ver,
                ec_level=ec,
                corrected_errors=errs,
            )
        cur = rotate_cw(cur)

    is_compact = detect_aztec(mat)
    if is_compact is not None:
        raw, ver, ec, eci, fnc1, errs = decode_aztec_matrix(mat, is_compact=is_compact)
        return DecodedBarcode(
            symbology="aztec",
            data=raw,
            text=raw.decode("utf-8", errors="replace"),
            version=ver,
            ec_level=ec,
            eci=eci,
            fnc1=fnc1,
            corrected_errors=errs,
        )

    raise ValueError(f"Could not recognize QR, Micro QR, or Aztec finder pattern in {n}x{n} matrix")


def decode_file(path: str, fmt: Optional[str] = None) -> DecodedBarcode:
    """Decode a PNG or SVG barcode file."""
    chosen = fmt
    if chosen is None:
        lower = path.lower()
        if lower.endswith(".png"):
            chosen = "png"
        elif lower.endswith(".svg"):
            chosen = "svg"
        else:
            with open(path, "rb") as f:
                head = f.read(16)
            chosen = "png" if head.startswith(b"\x89PNG\r\n\x1a\n") else "svg"

    if chosen == "png":
        with open(path, "rb") as f:
            data = f.read(MAX_DECODE_INPUT_BYTES + 1)
        if len(data) > MAX_DECODE_INPUT_BYTES:
            raise ValueError(
                f"Input file exceeds decode limit ({MAX_DECODE_INPUT_BYTES} bytes)"
            )
        pixels = read_png_pixels(data)
        mat = raster_to_module_matrix(pixels)
    elif chosen == "svg":
        with open(path, "rb") as f:
            data = f.read(MAX_DECODE_INPUT_BYTES + 1)
        if len(data) > MAX_DECODE_INPUT_BYTES:
            raise ValueError(
                f"Input file exceeds decode limit ({MAX_DECODE_INPUT_BYTES} bytes)"
            )
        mat = read_svg_matrix(data.decode("utf-8"))
    else:
        raise ValueError(f"Unsupported format: {chosen!r}")

    return decode_matrix(mat)

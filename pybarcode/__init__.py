"""Pure-Python standard-library 2D barcode library (Aztec, QR, Micro QR)."""

from __future__ import annotations

from .aztec import AztecSymbol, encode_aztec, generate_aztec_matrix
from .decoder import DecodedBarcode, decode_file, decode_matrix
from .gf import GaloisField, get_gf, rs_correct, rs_encode
from .micro_qr import MicroQRSymbol, encode_micro_qr, generate_micro_qr_matrix
from .qr import QRSymbol, encode_qr, generate_qr_matrix
from .render import (
    raster_to_module_matrix,
    read_png_pixels,
    read_svg_matrix,
    to_ascii,
    to_png,
    to_svg,
)

__all__ = [
    "AztecSymbol",
    "DecodedBarcode",
    "GaloisField",
    "MicroQRSymbol",
    "QRSymbol",
    "decode_file",
    "decode_matrix",
    "encode_aztec",
    "encode_micro_qr",
    "encode_qr",
    "generate_aztec_matrix",
    "generate_micro_qr_matrix",
    "generate_qr_matrix",
    "get_gf",
    "raster_to_module_matrix",
    "read_png_pixels",
    "read_svg_matrix",
    "rs_correct",
    "rs_encode",
    "to_ascii",
    "to_png",
    "to_svg",
]

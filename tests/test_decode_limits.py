"""Resource-limit tests for decoding untrusted PNG, SVG, and matrix inputs."""

from __future__ import annotations

import struct
import unittest
import zlib

from pybarcode.decoder import decode_matrix
from pybarcode.render import (
    MAX_DECODE_INPUT_BYTES,
    MAX_MATRIX_SIZE,
    MAX_PNG_PIXELS,
    MAX_SVG_CHARS,
    read_png_pixels,
    read_svg_matrix,
    raster_to_module_matrix,
)


def _png_with_dimensions(width: int, height: int) -> bytes:
    """Build the smallest PNG header needed to exercise dimension validation."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)


class TestDecodeLimits(unittest.TestCase):
    def test_png_input_byte_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "PNG input exceeds decode limit"):
            read_png_pixels(b"\x89PNG\r\n\x1a\n" + b"x" * MAX_DECODE_INPUT_BYTES)

    def test_png_pixel_limit_before_decompression(self) -> None:
        with self.assertRaisesRegex(ValueError, "PNG pixel count exceeds decode limit"):
            read_png_pixels(_png_with_dimensions(MAX_PNG_PIXELS, 2))

    def test_svg_input_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "SVG input exceeds decode limit"):
            read_svg_matrix(" " * (MAX_SVG_CHARS + 1))

    def test_svg_matrix_limit(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<rect x="0" y="0" width="1" height="1"/>'
            f'<rect x="{MAX_MATRIX_SIZE}" y="0" width="1" height="1"/>'
            "</svg>"
        )
        with self.assertRaisesRegex(ValueError, "exceeds decode limit"):
            read_svg_matrix(svg)

    def test_matrix_limit(self) -> None:
        matrix = [[0] * (MAX_MATRIX_SIZE + 1) for _ in range(MAX_MATRIX_SIZE + 1)]
        with self.assertRaisesRegex(ValueError, "Matrix size .* exceeds decode limit"):
            decode_matrix(matrix)

    def test_raster_grid_limit_and_shape(self) -> None:
        with self.assertRaisesRegex(ValueError, "Pixel grid must be rectangular"):
            raster_to_module_matrix([[0, 0], [0]])


if __name__ == "__main__":
    unittest.main(verbosity=2)

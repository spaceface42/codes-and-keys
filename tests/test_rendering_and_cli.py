"""Tests for SVG, 1-bit PNG, ASCII rendering, and CLI behavior/failsafes."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib
from typing import List, Tuple

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_NEW_DIR = os.path.dirname(_TESTS_DIR)
for _p in (_TESTS_DIR, _NEW_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import aztec  # noqa: E402


def parse_png_chunks(data: bytes) -> List[Tuple[bytes, bytes]]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    chunks: List[Tuple[bytes, bytes]] = []
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        cdata = data[pos + 8 : pos + 8 + length]
        crc = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])[0]
        assert (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) == crc
        chunks.append((ctype, cdata))
        pos += 12 + length
    return chunks


class TestRenderers(unittest.TestCase):
    def test_svg_standard_transparent_and_responsive(self) -> None:
        m = aztec.generate_aztec_matrix("SVG Render Test")
        svg = aztec.to_svg(m, module_size=4, border=3, fg_color="#112233", bg_color="#fafafa")
        root = ET.fromstring(svg)
        expected_px = (len(m) + 6) * 4
        self.assertEqual(root.attrib["width"], str(expected_px))
        self.assertEqual(root.attrib["height"], str(expected_px))
        self.assertEqual(root.attrib["viewBox"], f"0 0 {expected_px} {expected_px}")
        self.assertIn('fill="#112233"', svg)
        self.assertIn('fill="#fafafa"', svg)

        # Transparent + responsive SVG omits background rect and width/height
        for bg in ("transparent", "none", None):
            svg_tr = aztec.to_svg(m, module_size=4, border=2, bg_color=bg, responsive=True)
            root_tr = ET.fromstring(svg_tr)
            self.assertNotIn("width", root_tr.attrib)
            self.assertNotIn("height", root_tr.attrib)
            self.assertIn("viewBox", root_tr.attrib)
            self.assertNotIn('width="100%"', svg_tr)

        # Escaping prevents broken XML attributes
        svg_esc = aztec.to_svg(m, fg_color='black"data')
        ET.fromstring(svg_esc)

    def test_png_1bit_pixels_across_alignments(self) -> None:
        m = aztec.generate_aztec_matrix("PNG Pixel Test")
        # Test multiple scale/border pairs to exercise non-byte-aligned row widths (1..7 bit remainders)
        for scale, border in [(1, 0), (1, 1), (3, 2), (7, 1), (8, 2)]:
            with self.subTest(scale=scale, border=border):
                expected_px = (len(m) + 2 * border) * scale
                png_bw = aztec.to_png(m, scale=scale, border=border)
                chunks = parse_png_chunks(png_bw)
                self.assertEqual([c[0] for c in chunks], [b"IHDR", b"IDAT", b"IEND"])
                w, h, depth, ctype, *_ = struct.unpack(">IIBBBBB", chunks[0][1])
                self.assertEqual((w, h, depth, ctype), (expected_px, expected_px, 1, 0))

                raw = zlib.decompress(chunks[1][1])
                stride = 1 + (expected_px + 7) // 8
                self.assertEqual(len(raw), expected_px * stride)
                for y in range(expected_px):
                    row_start = y * stride
                    self.assertEqual(raw[row_start], 0)
                    my = y // scale - border
                    for x in range(expected_px):
                        mx = x // scale - border
                        bit = (raw[row_start + 1 + (x >> 3)] >> (7 - (x & 7))) & 1
                        expected_bit = (
                            0 if (0 <= mx < len(m) and 0 <= my < len(m) and m[my][mx]) else 1
                        )
                        self.assertEqual(bit, expected_bit, (x, y))

    def test_png_palette_and_transparency(self) -> None:
        m = aztec.generate_aztec_matrix("Palette PNG")
        png_rgb = aztec.to_png(m, scale=3, border=2, fg_color="#123456", bg_color="#fedcba")
        chunks_rgb = parse_png_chunks(png_rgb)
        self.assertEqual([c[0] for c in chunks_rgb], [b"IHDR", b"PLTE", b"IDAT", b"IEND"])
        _, _, depth, ctype, *_ = struct.unpack(">IIBBBBB", chunks_rgb[0][1])
        self.assertEqual((depth, ctype), (1, 3))
        self.assertEqual(chunks_rgb[1][1], bytes([0x12, 0x34, 0x56, 0xFE, 0xDC, 0xBA]))

        png_tr = aztec.to_png(m, scale=3, border=2, fg_color=(17, 34, 51), bg_color="transparent")
        chunks_tr = parse_png_chunks(png_tr)
        self.assertEqual([c[0] for c in chunks_tr], [b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"])
        self.assertEqual(chunks_tr[2][1], b"\xff\x00")

    def test_ascii_output(self) -> None:
        m = aztec.generate_aztec_matrix("ASCII")
        art = aztec.to_ascii(m, border=1)
        lines = art.splitlines()
        expected_w = len(m) + 2
        self.assertTrue(all(len(line) == expected_w for line in lines))


class TestCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.script = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "aztec.py"
        )

    def test_cli_svg_png_ascii_and_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = os.path.join(tmp, "out.svg")
            png_path = os.path.join(tmp, "out.png")
            in_path = os.path.join(tmp, "in.bin")
            with open(in_path, "wb") as f:
                f.write(b"Binary\x00\xffPayload")

            res_svg = subprocess.run(
                [
                    sys.executable, self.script, "Hello CLI", "-o", svg_path,
                    "--fg", "#111111", "--bg", "transparent", "--responsive", "--fnc1", "-v",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Aztec ", res_svg.stderr)
            with open(svg_path, "r", encoding="utf-8") as f:
                ET.fromstring(f.read())

            subprocess.run(
                [sys.executable, self.script, "-i", in_path, "-o", png_path, "--scale", "4", "--bg", "none"],
                capture_output=True,
                check=True,
            )
            with open(png_path, "rb") as f:
                chunks = parse_png_chunks(f.read())
                self.assertIn(b"tRNS", [c[0] for c in chunks])

            # Piping via --stdin -> stdout SVG
            res_stdin = subprocess.run(
                [sys.executable, self.script, "--stdin", "-f", "svg", "--eci", "26"],
                input="Árvíztűrő\n".encode("utf-8"),
                capture_output=True,
                check=True,
            )
            ET.fromstring(res_stdin.stdout.decode("utf-8"))

            # ASCII stdout
            res_ascii = subprocess.run(
                [sys.executable, self.script, "Hi", "--compact"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("█", res_ascii.stdout)

    def test_cli_failsafe_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            huge_path = os.path.join(tmp, "huge.bin")
            with open(huge_path, "wb") as f:
                f.write(b"A" * 20000)

            for bad_args in [
                ["-i", huge_path, "-o", os.path.join(tmp, "out.svg")],
                ["-i", os.path.join(tmp, "missing.bin")],
                ["hello", "--ec", "105"],
                ["hello", "--compact", "--layers", "5"],
                ["hello", "-o", os.path.join(tmp, "nonexistent_dir", "out.svg")],
            ]:
                res = subprocess.run(
                    [sys.executable, self.script, *bad_args],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 1, bad_args)
                self.assertIn("Error:", res.stderr)
                self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)

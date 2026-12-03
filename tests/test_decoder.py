"""Comprehensive pure-stdlib tests for _new/decode.py (PNG, SVG, RS recovery, rotation)."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from typing import List

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_NEW_DIR = os.path.dirname(_TESTS_DIR)
for _p in (_TESTS_DIR, _NEW_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import aztec  # noqa: E402
import decode  # noqa: E402
import micro_qr  # noqa: E402
import qrcode  # noqa: E402


def _build_rgba_png(matrix: List[List[int]], scale: int = 3, border: int = 2) -> bytes:
    """Build an 8-bit RGBA PNG using Sub filter (filter type 1) to exercise PNG unfiltering."""
    n = len(matrix)
    img_sz = (n + 2 * border) * scale
    raw_rows: List[bytes] = []
    for py in range(img_sz):
        my = py // scale - border
        rgba = bytearray()
        for px in range(img_sz):
            mx = px // scale - border
            dark = 0 <= mx < n and 0 <= my < n and bool(matrix[my][mx])
            if dark:
                rgba.extend((20, 40, 80, 255))
            else:
                rgba.extend((0, 0, 0, 0))  # transparent background!
        # Apply PNG Sub filter (type 1, bpp=4)
        filtered = bytearray([1])
        for i, val in enumerate(rgba):
            left = rgba[i - 4] if i >= 4 else 0
            filtered.append((val - left) & 0xFF)
        raw_rows.append(bytes(filtered))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", img_sz, img_sz, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"".join(raw_rows)))
        + chunk(b"IEND", b"")
    )


class TestDecodePNGAndSVG(unittest.TestCase):
    def test_round_trip_png_and_svg_all_symbologies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Aztec (compact, full, ECI 26, FNC1, transparent, custom scale/border)
            for idx, (payload, kwargs, rkwargs) in enumerate([
                ("Hello, Aztec!", {"ec_percent": 23}, {"scale": 5, "border": 2}),
                ("Silencioso como una sombra ñ", {}, {"scale": 7, "border": 3, "fg_color": "#112233", "bg_color": "transparent"}),
                ("Árvíztűrő 🚀", {"eci": 26, "fnc1": True}, {"scale": 4, "border": 1}),
                (b"\x00\x01\xffBinary\x80", {}, {"scale": 1, "border": 0}),
            ]):
                sym = aztec.encode_aztec(payload, **kwargs)
                png_p = os.path.join(tmp, f"az_{idx}.png")
                svg_p = os.path.join(tmp, f"az_{idx}.svg")
                with open(png_p, "wb") as f:
                    f.write(aztec.to_png(sym.matrix, **rkwargs))
                with open(svg_p, "w", encoding="utf-8") as f:
                    f.write(
                        aztec.to_svg(
                            sym.matrix,
                            module_size=rkwargs["scale"],
                            border=rkwargs["border"],
                            fg_color=rkwargs.get("fg_color", "#000000"),
                            bg_color=rkwargs.get("bg_color", "#ffffff"),
                            responsive=True,
                        )
                    )
                expected_bytes = payload.encode("utf-8") if isinstance(payload, str) else payload
                for path in (png_p, svg_p):
                    res = decode.decode_file(path)
                    self.assertEqual(res.symbology, "aztec")
                    self.assertEqual(res.data, expected_bytes)
                    self.assertEqual(res.eci, kwargs.get("eci"))
                    self.assertEqual(res.fnc1, kwargs.get("fnc1", False))

            # 2. QR (v1..v10, L/M/Q/H, ECI, FNC1, transparent/responsive)
            for idx, (payload, kwargs) in enumerate([
                ("1234567890", {"ec_level": "L"}),
                ("HELLO QR $%", {"ec_level": "Q", "version": 3}),
                ("Árvíztűrő 🚀", {"ec_level": "H", "eci": 26, "fnc1": True}),
                ("https://example.com/?a=1&b=2", {"ec_level": "M", "version": 8}),
            ]):
                sym = qrcode.encode_qr(payload, **kwargs)
                png_p = os.path.join(tmp, f"qr_{idx}.png")
                svg_p = os.path.join(tmp, f"qr_{idx}.svg")
                with open(png_p, "wb") as f:
                    f.write(qrcode.to_png(sym.matrix, scale=6, border=4, bg_color="transparent"))
                with open(svg_p, "w", encoding="utf-8") as f:
                    f.write(qrcode.to_svg(sym.matrix, module_size=6, border=4, bg_color="none", responsive=True))
                for path in (png_p, svg_p):
                    res = decode.decode_file(path)
                    self.assertEqual(res.symbology, "qr")
                    self.assertEqual(res.data, payload.encode("utf-8"))
                    self.assertEqual(res.ec_level, kwargs["ec_level"])

            # 3. Micro QR (M1..M4)
            for idx, (payload, ver, ec) in enumerate([
                ("01234", "M1", "-"),
                ("ABC123", "M2", "L"),
                ("Café!", "M3", "L"),
                ("01234567890123456789012345678901234", "M4", "L"),
            ]):
                sym = micro_qr.encode_micro_qr(payload, version=ver, ec_level=ec)
                png_p = os.path.join(tmp, f"mqr_{idx}.png")
                svg_p = os.path.join(tmp, f"mqr_{idx}.svg")
                with open(png_p, "wb") as f:
                    f.write(micro_qr.to_png(sym.matrix, scale=5, border=2))
                with open(svg_p, "w", encoding="utf-8") as f:
                    f.write(micro_qr.to_svg(sym.matrix, module_size=5, border=2))
                for path in (png_p, svg_p):
                    res = decode.decode_file(path)
                    self.assertEqual(res.symbology, "micro_qr")
                    self.assertEqual(res.version, ver)
                    self.assertEqual(res.data, payload.encode("utf-8"))

    def test_rgba_subfilter_png_and_path_svg(self) -> None:
        m = qrcode.generate_qr_matrix("RGBA + Path SVG")
        rgba_png = _build_rgba_png(m, scale=4, border=2)
        px = decode.read_png_pixels(rgba_png)
        res_png = decode.decode_matrix(decode.raster_to_module_matrix(px))
        self.assertEqual(res_png.data, b"RGBA + Path SVG")

        # Build an SVG using <path> subpaths + translate()
        n = len(m)
        parts = []
        for y, row in enumerate(m):
            for x, val in enumerate(row):
                if val:
                    parts.append(f"M{x} {y}h1v1h-1z")
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n + 4} {n + 4}">'
            f'<g transform="translate(2, 2)" fill="#000"><path d="{" ".join(parts)}"/></g></svg>'
        )
        res_svg = decode.decode_matrix(decode.read_svg_matrix(svg))
        self.assertEqual(res_svg.data, b"RGBA + Path SVG")

    def test_rotation_invariance(self) -> None:
        for gen_fn, expected in [
            (lambda: aztec.generate_aztec_matrix("Rotated Aztec"), b"Rotated Aztec"),
            (lambda: qrcode.generate_qr_matrix("Rotated QR"), b"Rotated QR"),
            (lambda: micro_qr.generate_micro_qr_matrix("ROTATE"), b"ROTATE"),
        ]:
            mat = gen_fn()
            for rot in range(4):
                res = decode.decode_matrix(mat)
                self.assertEqual(res.data, expected)
                mat = decode.rotate_cw(mat)

    def test_reed_solomon_error_correction_recovery(self) -> None:
        # 1. Corrupt 3 modules in QR (EC=H) and verify RS + BCH recover cleanly
        qr_sym = qrcode.encode_qr("Error recovery QR!", ec_level="H")
        mat_qr = [list(r) for r in qr_sym.matrix]
        mat_qr[12][12] ^= 1
        mat_qr[14][15] ^= 1
        mat_qr[8][1] ^= 1  # corrupt 1 format info bit as well
        res_qr = decode.decode_matrix(mat_qr)
        self.assertEqual(res_qr.data, b"Error recovery QR!")
        self.assertGreater(res_qr.corrected_errors, 0)

        # 2. Corrupt modules in Aztec (EC=30%) and verify RS recovery
        az_sym = aztec.encode_aztec("Error recovery Aztec!", ec_percent=30)
        mat_az = [list(r) for r in az_sym.matrix]
        mat_az[0][0] ^= 1
        mat_az[1][3] ^= 1
        res_az = decode.decode_matrix(mat_az)
        self.assertEqual(res_az.data, b"Error recovery Aztec!")
        self.assertGreater(res_az.corrected_errors, 0)

        # 3. Corrupt 1 data module in Micro QR M4-Q and verify recovery
        mq_sym = micro_qr.encode_micro_qr("M4-Q-OK", version="M4", ec_level="Q")
        mat_mq = [list(r) for r in mq_sym.matrix]
        mat_mq[10][10] ^= 1
        res_mq = decode.decode_matrix(mat_mq)
        self.assertEqual(res_mq.data, b"M4-Q-OK")
        self.assertGreater(res_mq.corrected_errors, 0)

    def test_cli(self) -> None:
        script = os.path.join(_NEW_DIR, "decode.py")
        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "a.png")
            p2 = os.path.join(tmp, "q.svg")
            with open(p1, "wb") as f:
                f.write(aztec.to_png(aztec.generate_aztec_matrix("CLI Aztec")))
            with open(p2, "w", encoding="utf-8") as f:
                f.write(qrcode.to_svg(qrcode.generate_qr_matrix("CLI QR")))

            res = subprocess.run(
                [sys.executable, script, p1, p2, "-v"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("CLI Aztec", res.stdout)
            self.assertIn("CLI QR", res.stdout)
            self.assertIn("aztec", res.stderr)
            self.assertIn("qr", res.stderr)

            res_raw = subprocess.run(
                [sys.executable, script, p1, "--raw"],
                capture_output=True,
                check=True,
            )
            self.assertEqual(res_raw.stdout, b"CLI Aztec")

            res_err = subprocess.run(
                [sys.executable, script, os.path.join(tmp, "missing.png")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_err.returncode, 1)
            self.assertIn("Error:", res_err.stderr)
            self.assertNotIn("Traceback", res_err.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)

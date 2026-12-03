"""Comprehensive pure-stdlib tests for _new/micro_qr.py with independent Micro QR decoder."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from typing import List, Tuple

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_NEW_DIR = os.path.dirname(_TESTS_DIR)
for _p in (_TESTS_DIR, _NEW_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pybarcode import micro_qr  # noqa: E402
from pybarcode.gf import get_gf  # noqa: E402
from pybarcode.render import to_png, to_svg  # noqa: E402


def _bits_to_int(bits: List[int]) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v


def _verify_rs_syndrome(cw: List[int], num_ecc: int) -> None:
    gf = get_gf(8, micro_qr._QR_GF_POLY)
    for root_pow in range(num_ecc):
        x = gf.exp[root_pow]
        val = 0
        for c in cw:
            val = gf.mul(val, x) ^ c
        if val != 0:
            raise AssertionError(f"Micro QR RS syndrome non-zero at alpha^{root_pow}: {val}")


def decode_micro_qr_matrix(matrix: List[List[int]]) -> Tuple[bytes, str, str, int]:
    """Verify Micro QR structure/BCH/RS and return (payload, version, ec_level, mask)."""
    size = len(matrix)
    assert size in (11, 13, 15, 17)

    # 1. Verify top-left finder + separator + timing patterns
    for y in range(8):
        for x in range(8):
            exp = 0 if (y == 7 or x == 7 or max(abs(y - 3), abs(x - 3)) == 2) else 1
            assert matrix[y][x] == exp
    for i in range(8, size):
        exp = 1 if (i % 2 == 0) else 0
        assert matrix[0][i] == exp and matrix[i][0] == exp

    # 2. Extract and verify BCH(15, 5) format info (LSB at (1, 8) -> MSB at (8, 1))
    fmt = 0
    for i in range(15):
        bit = matrix[i + 1][8] if i < 8 else matrix[8][15 - i]
        fmt |= bit << i
    raw_fmt = fmt ^ 0x4445
    sym_num = (raw_fmt >> 12) & 0x7
    mask_id = (raw_fmt >> 10) & 0x3
    assert fmt == micro_qr._bch_micro_format(sym_num, mask_id)

    ver, exp_size, ec_level, data_bits_cap, ec_cw, term_bits = micro_qr._SYMBOL_TABLE[sym_num]
    assert size == exp_size

    # 3. Extract unmasked bits in zigzag order
    _, is_func = micro_qr._build_base_micro_matrix(size)
    mfn = micro_qr._MICRO_MASK_FUNCS[mask_id]
    bits: List[int] = []
    going_up = True
    x = size - 1
    while x > 0:
        ys = range(size - 1, -1, -1) if going_up else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if not is_func[y][xx]:
                    bits.append(matrix[y][xx] ^ (1 if mfn(y, xx) else 0))
        going_up = not going_up
        x -= 2

    assert len(bits) == data_bits_cap + ec_cw * 8

    # 4. Verify RS syndrome (with right-aligned 4-bit final data codeword for M1/M3)
    data_cw: List[int] = []
    pos = 0
    while pos + 8 <= data_bits_cap:
        data_cw.append(_bits_to_int(bits[pos : pos + 8]))
        pos += 8
    if pos < data_bits_cap:
        data_cw.append(_bits_to_int(bits[pos:data_bits_cap]))

    ecc_cw = [
        _bits_to_int(bits[data_bits_cap + i * 8 : data_bits_cap + (i + 1) * 8])
        for i in range(ec_cw)
    ]
    _verify_rs_syndrome(data_cw + ecc_cw, ec_cw)

    # 5. Decode data bitstream
    d_bits = bits[:data_bits_cap]
    mode_w = micro_qr._MODE_IND_BITS[ver]
    cci_tuple = micro_qr._CCI_BITS[ver]
    out = bytearray()
    p = 0

    def read(w: int) -> int:
        nonlocal p
        v = _bits_to_int(d_bits[p : p + w])
        p += w
        return v

    while p < len(d_bits):
        if len(d_bits) - p < term_bits:
            break
        if _bits_to_int(d_bits[p : p + term_bits]) == 0:
            break
        if mode_w > 0:
            if p + mode_w > len(d_bits):
                break
            mode = read(mode_w)
        else:
            mode = micro_qr.MODE_NUM

        cci_w = cci_tuple[mode]
        assert cci_w is not None
        cnt = read(cci_w)
        if mode == micro_qr.MODE_NUM:
            while cnt >= 3:
                out.extend(f"{read(10):03d}".encode("ascii"))
                cnt -= 3
            if cnt == 2:
                out.extend(f"{read(7):02d}".encode("ascii"))
            elif cnt == 1:
                out.extend(f"{read(4):01d}".encode("ascii"))
        elif mode == micro_qr.MODE_ALNUM:
            while cnt >= 2:
                val = read(11)
                out.append(ord(micro_qr._ALPHANUM_CHARS[val // 45]))
                out.append(ord(micro_qr._ALPHANUM_CHARS[val % 45]))
                cnt -= 2
            if cnt == 1:
                out.append(ord(micro_qr._ALPHANUM_CHARS[read(6)]))
        elif mode == micro_qr.MODE_BYTE:
            for _ in range(cnt):
                out.append(read(8))
        else:
            raise AssertionError(f"Unsupported mode {mode}")

    return bytes(out), ver, ec_level, mask_id


class TestMicroQR(unittest.TestCase):
    def test_all_8_symbol_configurations_and_4_masks(self) -> None:
        max_cases = [
            ("M1", "-", b"01234"),         # 5 digits max
            ("M2", "L", b"1234567890"),    # 10 digits max
            ("M2", "M", b"AB12C"),         # 5 alnum max (32 bits)
            ("M3", "L", b"12345678901234567890123"),  # 23 digits max
            ("M3", "M", b"HELLO 1234"),
            ("M4", "L", b"Hello Micro QR!"),  # 15 bytes max
            ("M4", "M", b"123456789012345678901234567890"),  # 30 digits
            ("M4", "Q", b"AB1234567890"),
        ]
        for idx, (ver, ec, payload) in enumerate(max_cases):
            mask = idx % 4
            with self.subTest(ver=ver, ec=ec, mask=mask):
                sym = micro_qr.encode_micro_qr(payload, ec_level=ec, version=ver, mask=mask)
                self.assertEqual((sym.version, sym.ec_level, sym.mask), (ver, ec, mask))
                dec, d_ver, d_ec, d_mask = decode_micro_qr_matrix(sym.matrix)
                self.assertEqual((dec, d_ver, d_ec, d_mask), (payload, ver, ec, mask))

    def test_auto_selection_and_mixed_modes(self) -> None:
        # 5 digits -> M1
        s1 = micro_qr.encode_micro_qr("01234")
        self.assertEqual((s1.version, s1.ec_level, s1.size), ("M1", "-", 11))
        self.assertEqual(decode_micro_qr_matrix(s1.matrix)[0], b"01234")

        # 6 alnum -> M2-M (13x13)
        s2 = micro_qr.encode_micro_qr("ABC123")
        self.assertEqual((s2.version, s2.size), ("M2", 13))
        self.assertEqual(decode_micro_qr_matrix(s2.matrix)[0], b"ABC123")

        # UTF-8 / lowercase -> M3 or M4
        s3 = micro_qr.encode_micro_qr("Hi!")
        self.assertIn(s3.version, ("M3", "M4"))
        self.assertEqual(decode_micro_qr_matrix(s3.matrix)[0], b"Hi!")

        s4 = micro_qr.encode_micro_qr("Café ñ")  # UTF-8 8 bytes -> fits M3-L
        self.assertEqual(decode_micro_qr_matrix(s4.matrix)[0].decode("utf-8"), "Café ñ")

    def test_validation_errors(self) -> None:
        for bad in [
            lambda: micro_qr.encode_micro_qr(""),
            lambda: micro_qr.encode_micro_qr(b""),
            lambda: micro_qr.encode_micro_qr("12345678901234567890" * 2),  # > 35 digits
            lambda: micro_qr.encode_micro_qr("ABC", version="M1"),  # M1 is numeric-only
            lambda: micro_qr.encode_micro_qr("abc", version="M2"),  # M2 is numeric/alnum only
            lambda: micro_qr.encode_micro_qr("1", version="M1", ec_level="L"),
            lambda: micro_qr.encode_micro_qr("1", version="M5"),
            lambda: micro_qr.encode_micro_qr("1", mask=4),
            lambda: micro_qr.encode_micro_qr("1", mask=True),
        ]:
            with self.assertRaises(ValueError):
                bad()

    def test_renderers_and_cli(self) -> None:
        script = os.path.join(_NEW_DIR, "micro_qr.py")
        m = micro_qr.generate_micro_qr_matrix("01234")
        svg = to_svg(m, border=2, bg_color="transparent", responsive=True)
        root = ET.fromstring(svg)
        self.assertNotIn("width", root.attrib)

        png = to_png(m, scale=4, border=2)
        w, h, depth, ctype, *_ = struct.unpack(">IIBBBBB", png[16:29])
        self.assertEqual((w, h, depth, ctype), (60, 60, 1, 0))  # (11 + 4) * 4 = 60

        with tempfile.TemporaryDirectory() as tmp:
            out_svg = os.path.join(tmp, "m.svg")
            out_png = os.path.join(tmp, "m.png")
            res = subprocess.run(
                [sys.executable, script, "HELLO", "-o", out_svg, "-v"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Micro QR M2", res.stderr)
            with open(out_svg, encoding="utf-8") as f:
                ET.fromstring(f.read())

            subprocess.run(
                [sys.executable, script, "--stdin", "-o", out_png, "--bg", "transparent"],
                input=b"12345",
                capture_output=True,
                check=True,
            )
            with open(out_png, "rb") as f:
                self.assertIn(b"tRNS", f.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)

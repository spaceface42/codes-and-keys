"""Comprehensive pure-stdlib tests for _new/qrcode.py with an independent QR decoder."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib
from typing import List, Optional, Tuple

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_NEW_DIR = os.path.dirname(_TESTS_DIR)
for _p in (_TESTS_DIR, _NEW_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pybarcode import qr as qrcode  # noqa: E402
from pybarcode.gf import get_gf  # noqa: E402


# ---------------------------------------------------------------------------
# Independent QR Matrix Decoder
# ---------------------------------------------------------------------------

def _bits_to_int(bits: List[int]) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v


def _verify_qr_rs_syndrome(block: List[int], num_ecc: int) -> None:
    gf = get_gf(8, qrcode._QR_GF_POLY)
    for root_pow in range(num_ecc):
        x = gf.exp[root_pow]
        val = 0
        for b in block:
            val = gf.mul(val, x) ^ b
        if val != 0:
            raise AssertionError(f"QR RS syndrome non-zero at alpha^{root_pow}: {val}")


def decode_qr_matrix(matrix: List[List[int]]) -> Tuple[bytes, int, str, int, Optional[int], bool]:
    """Verify QR structure/BCH/RS and return (payload, version, ec_level, mask, eci, fnc1)."""
    size = len(matrix)
    assert (size - 17) % 4 == 0
    version = (size - 17) // 4
    assert 1 <= version <= 40

    # 1. Verify format info copies match and pass BCH(15, 5)
    fmt1 = 0
    for i in range(15):
        if i < 6:
            bit = matrix[8][i]
        elif i < 8:
            bit = matrix[8][i + 1]
        elif i == 8:
            bit = matrix[7][8]
        else:
            bit = matrix[14 - i][8]
        fmt1 = (fmt1 << 1) | bit

    fmt2 = 0
    for i in range(15):
        bit = matrix[size - 1 - i][8] if i < 7 else matrix[8][size - 15 + i]
        fmt2 = (fmt2 << 1) | bit

    assert fmt1 == fmt2, (bin(fmt1), bin(fmt2))
    raw_fmt = fmt1 ^ 0x5412
    ec_bits = (raw_fmt >> 13) & 0x3
    mask_id = (raw_fmt >> 10) & 0x7
    assert fmt1 == qrcode._bch_format_info(
        [qrcode._EC_LEVEL_ORDER.index(k) for k, v in qrcode._EC_LEVEL_BITS.items() if v == ec_bits][0],
        mask_id,
    )
    ec_level = [k for k, v in qrcode._EC_LEVEL_BITS.items() if v == ec_bits][0]
    ec_idx = qrcode._EC_LEVEL_ORDER.index(ec_level)

    # 2. Verify version info if version >= 7
    if version >= 7:
        v1 = 0
        v2 = 0
        for i in range(18):
            a = size - 11 + (i % 3)
            b = i // 3
            v1 |= matrix[b][a] << i
            v2 |= matrix[a][b] << i
        assert v1 == v2 == qrcode._bch_version_info(version)

    # 3. Verify dark module and timing patterns
    assert matrix[size - 8][8] == 1
    for i in range(8, size - 8):
        exp = 1 if (i % 2 == 0) else 0
        assert matrix[6][i] == exp and matrix[i][6] == exp

    # 4. Build function mask and extract unmasked bits in zigzag order
    _, is_func = qrcode._build_base_matrix(version)
    mfn = qrcode._MASK_FUNCS[mask_id]
    raw_bits: List[int] = []
    going_up = True
    x = size - 1
    while x > 0:
        if x == 6:
            x -= 1
        ys = range(size - 1, -1, -1) if going_up else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if not is_func[y][xx]:
                    raw_bits.append(matrix[y][xx] ^ (1 if mfn(y, xx) else 0))
        going_up = not going_up
        x -= 2

    # 5. De-interleave blocks and verify RS syndromes
    ec_per_blk, g1_b, g1_d, g2_b, g2_d = qrcode._VERSION_EC_TABLE[version - 1][ec_idx]
    total_data = g1_b * g1_d + g2_b * g2_d
    total_blocks = g1_b + g2_b
    total_cw = total_data + total_blocks * ec_per_blk
    codewords = [_bits_to_int(raw_bits[i * 8 : (i + 1) * 8]) for i in range(total_cw)]
    # Verify remainder bits are 0
    assert all(b == 0 for b in raw_bits[total_cw * 8 :])

    blocks_data: List[List[int]] = [[] for _ in range(total_blocks)]
    pos = 0
    for col in range(max(g1_d, g2_d)):
        for bi in range(total_blocks):
            blk_len = g1_d if bi < g1_b else g2_d
            if col < blk_len:
                blocks_data[bi].append(codewords[pos])
                pos += 1
    blocks_ecc: List[List[int]] = [[] for _ in range(total_blocks)]
    for _ in range(ec_per_blk):
        for bi in range(total_blocks):
            blocks_ecc[bi].append(codewords[pos])
            pos += 1

    stream_bytes: List[int] = []
    for d_blk, e_blk in zip(blocks_data, blocks_ecc):
        _verify_qr_rs_syndrome(d_blk + e_blk, ec_per_blk)
        stream_bytes.extend(d_blk)

    # 6. Decode data segments
    bit_stream: List[int] = []
    for b in stream_bytes:
        for shift in range(7, -1, -1):
            bit_stream.append((b >> shift) & 1)

    tier = qrcode._version_tier(version)
    cci = qrcode._CCI_BITS[tier]
    out = bytearray()
    eci_found: Optional[int] = None
    fnc1_found = False
    p = 0

    def read(w: int) -> int:
        nonlocal p
        v = _bits_to_int(bit_stream[p : p + w])
        p += w
        return v

    while p + 4 <= len(bit_stream):
        mode = read(4)
        if mode == 0b0000:
            break
        elif mode == 0b0101:
            fnc1_found = True
        elif mode == 0b0111:
            b1 = read(8)
            if (b1 & 0x80) == 0:
                eci_found = b1
            elif (b1 & 0xC0) == 0x80:
                eci_found = ((b1 & 0x3F) << 8) | read(8)
            else:
                eci_found = ((b1 & 0x1F) << 16) | read(16)
        elif mode == 0b0001:  # Numeric
            cnt = read(cci[0])
            while cnt >= 3:
                out.extend(f"{read(10):03d}".encode("ascii"))
                cnt -= 3
            if cnt == 2:
                out.extend(f"{read(7):02d}".encode("ascii"))
            elif cnt == 1:
                out.extend(f"{read(4):01d}".encode("ascii"))
        elif mode == 0b0010:  # Alphanumeric
            cnt = read(cci[1])
            while cnt >= 2:
                val = read(11)
                out.append(ord(qrcode._ALPHANUM_CHARS[val // 45]))
                out.append(ord(qrcode._ALPHANUM_CHARS[val % 45]))
                cnt -= 2
            if cnt == 1:
                out.append(ord(qrcode._ALPHANUM_CHARS[read(6)]))
        elif mode == 0b0100:  # Byte
            cnt = read(cci[2])
            for _ in range(cnt):
                out.append(read(8))
        else:
            raise AssertionError(f"Unsupported mode {mode:#06b}")

    return bytes(out), version, ec_level, mask_id, eci_found, fnc1_found


# ---------------------------------------------------------------------------
# Unit Tests
# ---------------------------------------------------------------------------

class TestQRCodeEncoding(unittest.TestCase):
    def test_modes_and_mixed_dp_round_trip(self) -> None:
        cases = [
            b"1",
            b"12",
            b"1234567890",
            b"A",
            b"AB",
            b"HELLO WORLD $%*+-./:",
            b"https://example.com/path?a=1&b=2#frag",
            b"1234567890ABCDEFGHhello1234567890",
            "Silencioso como una sombra ñ".encode("utf-8"),
            "Árvíztűrő tükörfúrógép 🚀 日本語".encode("utf-8"),
            bytes(range(256)),
        ]
        for payload in cases:
            for ec in ("L", "M", "Q", "H"):
                with self.subTest(len=len(payload), ec=ec):
                    sym = qrcode.encode_qr(payload, ec_level=ec)
                    dec, ver, dec_ec, mask, eci, fnc1 = decode_qr_matrix(sym.matrix)
                    self.assertEqual(dec, payload)
                    self.assertEqual(ver, sym.version)
                    self.assertEqual(dec_ec, ec)
                    self.assertEqual(mask, sym.mask)
                    self.assertIsNone(eci)
                    self.assertFalse(fnc1)

    def test_all_40_versions_and_all_8_masks(self) -> None:
        # Test every single version 1..40 with EC level M (exercises v1..40 tables, alignment, BCH v>=7)
        for v in range(1, 41):
            with self.subTest(version=v):
                sym = qrcode.encode_qr("QR40", ec_level="M", version=v, mask=v % 8)
                self.assertEqual(sym.version, v)
                self.assertEqual(sym.size, 17 + 4 * v)
                self.assertEqual(sym.mask, v % 8)
                dec, dec_v, dec_ec, dec_m, _, _ = decode_qr_matrix(sym.matrix)
                self.assertEqual(dec, b"QR40")
                self.assertEqual((dec_v, dec_ec, dec_m), (v, "M", v % 8))

        # Test all 4 EC levels on a multi-group version (v5 Q/H has Group 1 + Group 2 blocks)
        for ec in ("L", "M", "Q", "H"):
            sym = qrcode.encode_qr("Multi-block test 12345!", ec_level=ec, version=5)
            dec, dec_v, dec_ec, _, _, _ = decode_qr_matrix(sym.matrix)
            self.assertEqual((dec, dec_v, dec_ec), (b"Multi-block test 12345!", 5, ec))

    def test_eci_and_fnc1(self) -> None:
        for eci in (26, 300, 123456):
            sym = qrcode.encode_qr("Café 🚀", eci=eci, fnc1=True)
            dec, _, _, _, dec_eci, fnc1 = decode_qr_matrix(sym.matrix)
            self.assertEqual(dec.decode("utf-8"), "Café 🚀")
            self.assertEqual(dec_eci, eci)
            self.assertTrue(fnc1)

    def test_validation_errors(self) -> None:
        for bad in [
            lambda: qrcode.encode_qr(""),
            lambda: qrcode.encode_qr(b""),
            lambda: qrcode.encode_qr("A" * 9000),
            lambda: qrcode.encode_qr("hi", ec_level="X"),
            lambda: qrcode.encode_qr("hi", version=0),
            lambda: qrcode.encode_qr("hi", version=41),
            lambda: qrcode.encode_qr("hi", version=True),
            lambda: qrcode.encode_qr("hi", mask=8),
            lambda: qrcode.encode_qr("hi", mask=False),
            lambda: qrcode.encode_qr("hi", eci=True),
            lambda: qrcode.encode_qr("A" * 30, version=1, ec_level="H"),
        ]:
            with self.assertRaises(ValueError):
                bad()


class TestQRRenderAndCLI(unittest.TestCase):
    def test_svg_and_png(self) -> None:
        m = qrcode.generate_qr_matrix("Hello QR")
        from pybarcode.render import to_png, to_svg
        svg = to_svg(m, border=4, fg_color="#123456", bg_color="transparent", responsive=True)
        root = ET.fromstring(svg)
        self.assertNotIn("width", root.attrib)
        self.assertIn("viewBox", root.attrib)

        png = to_png(m, scale=3, border=4)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        # Check IHDR size
        w, h, depth, ctype, *_ = struct.unpack(">IIBBBBB", png[16:29])
        expected = (len(m) + 8) * 3
        self.assertEqual((w, h, depth, ctype), (expected, expected, 1, 0))

        png_tr = to_png(m, scale=2, border=2, fg_color="#112233", bg_color="transparent")
        self.assertIn(b"tRNS", png_tr)

    def test_cli(self) -> None:
        script = os.path.join(_NEW_DIR, "qrcode.py")
        with tempfile.TemporaryDirectory() as tmp:
            svg_p = os.path.join(tmp, "q.svg")
            png_p = os.path.join(tmp, "q.png")
            res = subprocess.run(
                [sys.executable, script, "Silencioso como una sombra ñ", "-o", svg_p, "--ec", "Q", "-v"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("QR v", res.stderr)
            with open(svg_p, encoding="utf-8") as f:
                ET.fromstring(f.read())

            subprocess.run(
                [sys.executable, script, "--stdin", "-o", png_p, "--bg", "transparent"],
                input=b"Stdin QR payload",
                capture_output=True,
                check=True,
            )
            with open(png_p, "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)

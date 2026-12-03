"""Tests for Aztec data encoding modes, bit stuffing, and Reed-Solomon."""

from __future__ import annotations

import os
import sys
import unittest

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_NEW_DIR = os.path.dirname(_TESTS_DIR)
for _p in (_TESTS_DIR, _NEW_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import aztec  # noqa: E402
from pybarcode.aztec import _GF_POLY, _stuff_bits  # noqa: E402
from pybarcode.gf import rs_encode  # noqa: E402
from decoder import decode_aztec_matrix, verify_rs_syndrome  # noqa: E402


class TestEncodingModes(unittest.TestCase):
    def test_all_modes_and_transitions_round_trip(self) -> None:
        cases = [
            b"A",
            b"ABCDEFGHIJKLMNOPQRSTUVWXYZ ",
            b"abcdefghijklmnopqrstuvwxyz ",
            b"0123456789,. 0123456789",
            b" \x01\x02\x08\t\n\x0b\x0c\r\x1b\x1f@\\^_`|~\x7f",
            b"\r\r\n. , : !\"#$%&'()*+,-./:;<=>?[]{}",
            b"Hello\r\nWorld. Test, more: end!",
            b"https://example.com/path?a=1&b=2#frag",
            b"aA0!bB1@cC2\r\ndD3",  # rapid mode switching across all 5 text modes
            bytes(range(256)),
        ]
        for payload in cases:
            with self.subTest(payload_len=len(payload)):
                sym = aztec.encode_aztec(payload)
                decoded, eci, fnc1 = decode_aztec_matrix(sym.matrix)
                self.assertEqual(decoded, payload)
                self.assertIsNone(eci)
                self.assertFalse(fnc1)

    def test_binary_dp_optimality_and_boundaries(self) -> None:
        # '@' inside binary run should stay in binary (8 bits) rather than switching out and back
        bits = aztec.encode_data(b"\x80\x81\x82@\x83\x84\x85")
        self.assertEqual(len(bits), 5 + 5 + 7 * 8)

        # Crossing 31 -> 32 byte binary length header boundary
        for length in (30, 31, 32, 33):
            payload = bytes(128 + (i % 128) for i in range(length))
            sym = aztec.encode_aztec(payload)
            decoded, _, _ = decode_aztec_matrix(sym.matrix)
            self.assertEqual(decoded, payload)

        # Crossing 2078 byte binary chunk limit
        payload = bytes((i * 73 + 131) & 0xFF for i in range(2150))
        sym = aztec.encode_aztec(payload, ec_percent=10)
        self.assertGreaterEqual(sym.layers, 23)
        decoded, _, _ = decode_aztec_matrix(sym.matrix)
        self.assertEqual(decoded, payload)


class TestBitStuffingAndRS(unittest.TestCase):
    def test_bit_stuffing_extremes(self) -> None:
        for ws in (6, 8, 10, 12):
            max_w = (1 << ws) - 1
            for bits in [
                [0] * 30,
                [1] * 30,
                [0] * (ws - 1),
                [1] * (ws - 1),
                [1] * (ws - 1) + [0, 1, 0, 1],
                [0] * (ws - 1) + [1, 0, 1, 0],
                [0],
                [1],
            ]:
                with self.subTest(ws=ws, bits_len=len(bits)):
                    words = _stuff_bits(bits, ws)
                    self.assertTrue(all(1 <= w < max_w for w in words), words)

    def test_stuffed_matrix_round_trip_extremes(self) -> None:
        for payload in [b"\x00" * 50, b"\xff" * 50, b"\x00\xff" * 30]:
            sym = aztec.encode_aztec(payload)
            decoded, _, _ = decode_aztec_matrix(sym.matrix)
            self.assertEqual(decoded, payload)

    def test_reed_solomon_all_fields_and_error_detection(self) -> None:
        for bits in (4, 6, 8, 10, 12):
            data = [1, 2, 3, 5, 7, 11]
            ecc = rs_encode(data, 5, bits, _GF_POLY[bits], fcr=1)
            cw = data + ecc
            verify_rs_syndrome(cw, 5, bits)

            # Flipping a symbol must produce a non-zero syndrome
            corrupted = list(cw)
            corrupted[2] ^= 1
            with self.assertRaises(AssertionError):
                verify_rs_syndrome(corrupted, 5, bits)


if __name__ == "__main__":
    unittest.main(verbosity=2)

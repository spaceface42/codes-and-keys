"""Tests for all 36 Aztec symbol configurations, UTF-8/ECI, FNC1, and validation."""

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
from decoder import decode_aztec_matrix  # noqa: E402


class TestSymbolsAndLayout(unittest.TestCase):
    def test_all_36_symbol_configurations(self) -> None:
        for compact, max_layers in [(True, 4), (False, 32)]:
            for layers in range(1, max_layers + 1):
                with self.subTest(compact=compact, layers=layers):
                    sym = aztec.encode_aztec("A", compact=compact, layers=layers)
                    self.assertEqual(sym.compact, compact)
                    self.assertEqual(sym.layers, layers)
                    decoded, eci, fnc1 = decode_aztec_matrix(sym.matrix)
                    self.assertEqual(decoded, b"A")
                    self.assertIsNone(eci)
                    self.assertFalse(fnc1)

    def test_compact_64_data_codeword_cap(self) -> None:
        # Compact L4 holds 76 codewords total, but mode message restricts data words to 64
        payload = bytes((i * 37 + 128) % 256 for i in range(66))
        sym = aztec.encode_aztec(payload, ec_percent=10)
        self.assertFalse(sym.compact)
        decoded, _, _ = decode_aztec_matrix(sym.matrix)
        self.assertEqual(decoded, payload)

    def test_reference_grid_boundaries(self) -> None:
        expected_sizes = {
            (False, 4): 31,
            (False, 5): 37,
            (False, 11): 61,
            (False, 12): 67,
            (False, 19): 95,
            (False, 20): 101,
            (False, 26): 125,
            (False, 27): 131,
            (False, 32): 151,
        }
        for (compact, layers), size in expected_sizes.items():
            sym = aztec.encode_aztec("Grid check", compact=compact, layers=layers)
            self.assertEqual(sym.size, size)
            decoded, _, _ = decode_aztec_matrix(sym.matrix)
            self.assertEqual(decoded, b"Grid check")


class TestUTF8AndFlags(unittest.TestCase):
    def test_utf8_default_and_explicit_eci(self) -> None:
        samples = [
            "Café",
            "Árvíztűrő tükörfúrógép",
            "日本語テスト",
            "Привет мир",
            "Hello 🚀 世界! €100",
        ]
        for text in samples:
            with self.subTest(text=text):
                # Default omits ECI for broad scanner compatibility
                sym = aztec.encode_aztec(text)
                decoded, eci, fnc1 = decode_aztec_matrix(sym.matrix)
                self.assertIsNone(eci)
                self.assertFalse(fnc1)
                self.assertEqual(decoded.decode("utf-8"), text)

                # Explicit ECI 26 emits FLG(2)26
                sym_eci = aztec.encode_aztec(text, eci=26)
                decoded_eci, eci_val, _ = decode_aztec_matrix(sym_eci.matrix)
                self.assertEqual(eci_val, 26)
                self.assertEqual(decoded_eci.decode("utf-8"), text)

    def test_explicit_eci_codes(self) -> None:
        sym_ascii_eci = aztec.encode_aztec("ASCII", eci=26)
        decoded2, eci2, _ = decode_aztec_matrix(sym_ascii_eci.matrix)
        self.assertEqual(eci2, 26)
        self.assertEqual(decoded2, b"ASCII")

        sym_long_eci = aztec.encode_aztec("Test", eci=123456)
        decoded3, eci3, _ = decode_aztec_matrix(sym_long_eci.matrix)
        self.assertEqual(eci3, 123456)
        self.assertEqual(decoded3, b"Test")

    def test_fnc1_standalone_and_with_utf8_eci(self) -> None:
        sym = aztec.encode_aztec("0101234567890128", fnc1=True)
        decoded, eci, fnc1 = decode_aztec_matrix(sym.matrix)
        self.assertTrue(fnc1)
        self.assertIsNone(eci)
        self.assertEqual(decoded, b"0101234567890128")

        sym2 = aztec.encode_aztec("Café", eci=26, fnc1=True)
        decoded2, eci2, fnc1_2 = decode_aztec_matrix(sym2.matrix)
        self.assertTrue(fnc1_2)
        self.assertEqual(eci2, 26)
        self.assertEqual(decoded2.decode("utf-8"), "Café")


class TestValidation(unittest.TestCase):
    def test_input_and_parameter_validation(self) -> None:
        for bad_call in [
            lambda: aztec.encode_aztec(""),
            lambda: aztec.encode_aztec(b""),
            lambda: aztec.encode_aztec("A" * 9000),
            lambda: aztec.encode_aztec(123),  # type: ignore[arg-type]
            lambda: aztec.encode_aztec("hi", ec_percent=-1),
            lambda: aztec.encode_aztec("hi", ec_percent=100),
            lambda: aztec.encode_aztec("hi", ec_percent=True),
            lambda: aztec.encode_aztec("hi", compact="yes"),  # type: ignore[arg-type]
            lambda: aztec.encode_aztec("hi", compact=True, layers=5),
            lambda: aztec.encode_aztec("hi", layers=33),
            lambda: aztec.encode_aztec("hi", layers=False),
            lambda: aztec.encode_aztec("hi", eci=True),
            lambda: aztec.encode_aztec("hi", eci=1000000),
            lambda: aztec.encode_aztec("hi", fnc1=1),  # type: ignore[arg-type]
            lambda: aztec.to_svg([]),
            lambda: aztec.to_svg([[1, 0]]),
            lambda: aztec.to_svg([[1]], module_size=0),
            lambda: aztec.to_svg([[1]], module_size=True),
            lambda: aztec.to_png([[1]], border=-1),
            lambda: aztec.to_png([[1]], border=False),
            lambda: aztec.to_png([[1]], fg_color="notacolor"),
            lambda: aztec.to_png([[1]], fg_color=(True, 0, 0)),
            lambda: aztec.to_ascii([[1]], border=-1),
        ]:
            with self.assertRaises(ValueError):
                bad_call()


if __name__ == "__main__":
    unittest.main(verbosity=2)

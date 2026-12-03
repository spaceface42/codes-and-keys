"""Interoperability checks against the independent Segno QR encoder.

These tests are optional: the project itself remains standard-library-only.
Install Segno to run them:

    python3 -m pip install segno
    python3 -m unittest tests.test_interoperability -v
"""

from __future__ import annotations

import unittest

from pybarcode.decoder import decode_matrix

try:
    import segno  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - depends on the test environment
    segno = None  # type: ignore[assignment]


def _segno_matrix(code) -> list[list[int]]:
    """Convert Segno's immutable boolean matrix to this project's matrix type."""
    return [[int(cell) for cell in row] for row in code.matrix]


@unittest.skipUnless(segno is not None, "optional interoperability dependency 'segno' is not installed")
class TestSegnoInteroperability(unittest.TestCase):
    """Decode matrices produced by an independent QR implementation."""

    def test_standard_qr_reference_matrices(self) -> None:
        cases = (
            ("1234567890", "L", 1),
            ("HELLO WORLD", "M", 1),
            ("ABC123", "Q", 2),
            ("01234567890123456789", "H", 2),
        )
        for payload, ec_level, version in cases:
            with self.subTest(payload=payload, ec_level=ec_level, version=version):
                reference = segno.make(  # type: ignore[union-attr]
                    payload,
                    error=ec_level.lower(),
                    version=version,
                    micro=False,
                    boost_error=False,
                )
                decoded = decode_matrix(_segno_matrix(reference))
                self.assertEqual(decoded.symbology, "qr")
                self.assertEqual(decoded.data, payload.encode("utf-8"))
                self.assertEqual(decoded.version, f"v{version}")
                self.assertEqual(decoded.ec_level, ec_level)

    def test_standard_micro_qr_reference_matrices(self) -> None:
        cases = (
            ("ABC123", "M2", "L"),
            ("MICRO QR", "M3", "L"),
            ("12345678901234567890123456789012345", "M4", "L"),
        )
        for payload, version, ec_level in cases:
            with self.subTest(payload=payload, version=version, ec_level=ec_level):
                reference = segno.make(  # type: ignore[union-attr]
                    payload,
                    micro=True,
                    version=version,
                    error=ec_level.lower(),
                    boost_error=False,
                )
                decoded = decode_matrix(_segno_matrix(reference))
                self.assertEqual(decoded.symbology, "micro_qr")
                self.assertEqual(decoded.data, payload.encode("utf-8"))
                self.assertEqual(decoded.version, version)
                self.assertEqual(decoded.ec_level, ec_level)


if __name__ == "__main__":
    unittest.main(verbosity=2)

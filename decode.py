#!/usr/bin/env python3
"""Thin CLI client for decoding Aztec, QR, and Micro QR PNG/SVG files (powered by pybarcode)."""

from __future__ import annotations

import argparse
import os
import sys
import xml.etree.ElementTree as ET
import zlib
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from pybarcode.decoder import DecodedBarcode, decode_file, decode_matrix, rotate_cw  # noqa: E402,F401
from pybarcode.render import raster_to_module_matrix, read_png_pixels, read_svg_matrix  # noqa: E402,F401


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decode Aztec, QR, and Micro QR barcodes from PNG or SVG files."
    )
    parser.add_argument("files", nargs="+", help="PNG or SVG file(s) to decode")
    parser.add_argument("-f", "--format", choices=["png", "svg"], help="Force input format")
    parser.add_argument(
        "--raw", action="store_true", help="Write raw decoded bytes to stdout (single file)"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Print symbology and metadata")
    args = parser.parse_args(argv)

    if args.raw and len(args.files) != 1:
        print("Error: --raw only supports a single input file", file=sys.stderr)
        return 2

    try:
        for path in args.files:
            res = decode_file(path, fmt=args.format)
            if args.verbose:
                extras = []
                if res.eci is not None:
                    extras.append(f"ECI={res.eci}")
                if res.fnc1:
                    extras.append("FNC1")
                if res.corrected_errors:
                    extras.append(f"RS_fixed={res.corrected_errors}")
                extra_str = f" [{', '.join(extras)}]" if extras else ""
                print(
                    f"{path}: {res.symbology} {res.version} (EC={res.ec_level}){extra_str}",
                    file=sys.stderr,
                )
            if args.raw:
                sys.stdout.buffer.write(res.data)
            else:
                prefix = f"{path}: " if len(args.files) > 1 else ""
                print(f"{prefix}{res.text}")
    except (ValueError, OSError, ET.ParseError, zlib.error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

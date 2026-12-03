#!/usr/bin/env python3
"""Thin CLI client for Micro QR Code (M1-M4) generation (powered by pybarcode)."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from pybarcode.io_utils import add_common_cli_args, resolve_cli_payload_and_format  # noqa: E402
from pybarcode.micro_qr import MicroQRSymbol, encode_micro_qr, generate_micro_qr_matrix  # noqa: E402,F401
from pybarcode.render import emit_rendered_output, to_ascii, to_png, to_svg  # noqa: E402,F401


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate Micro QR codes (M1-M4, SVG vector & 1-bit PNG pixel) using pybarcode."
    )
    add_common_cli_args(parser, default_border=2)
    parser.add_argument(
        "--ec",
        default=None,
        choices=["-", "L", "M", "Q", "l", "m", "q"],
        help="Error correction level: - (M1 only), L, M, or Q (M4 only)",
    )
    parser.add_argument(
        "--version",
        default=None,
        choices=["M1", "M2", "M3", "M4", "m1", "m2", "m3", "m4"],
        help="Force exact Micro QR version (M1-M4)",
    )
    parser.add_argument("--mask", type=int, default=None, help="Force exact mask pattern (0-3)")

    args = parser.parse_args(argv)
    try:
        payload, fmt = resolve_cli_payload_and_format(args, parser)
        if fmt == "png" and not args.output and sys.stdout.isatty():
            print(
                "Error: refusing to write binary PNG to interactive terminal; pass -o <file.png> or redirect stdout.",
                file=sys.stderr,
            )
            return 2

        symbol = encode_micro_qr(
            payload,
            ec_level=args.ec,
            version=args.version,
            mask=args.mask,
        )
        if args.verbose:
            print(
                f"Micro QR {symbol.version} ({symbol.size}x{symbol.size}, EC={symbol.ec_level}, "
                f"mask={symbol.mask}, {symbol.data_bits}/{symbol.capacity_bits} data bits)",
                file=sys.stderr,
            )
        emit_rendered_output(
            symbol.matrix,
            fmt=fmt,
            output=args.output,
            scale=args.scale,
            border=args.border,
            fg=args.fg,
            bg=args.bg,
            responsive=args.responsive,
            tmp_prefix=".micro_qr_",
        )
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

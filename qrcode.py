#!/usr/bin/env python3
"""Thin CLI client for QR Code (Model 2) generation (powered by pybarcode)."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from pybarcode.io_utils import add_common_cli_args, resolve_cli_payload_and_format  # noqa: E402
from pybarcode.qr import QRSymbol, encode_qr, generate_qr_matrix  # noqa: E402,F401
from pybarcode.render import emit_rendered_output, to_ascii, to_png, to_svg  # noqa: E402,F401


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate QR codes (SVG vector & 1-bit PNG pixel) using pybarcode."
    )
    add_common_cli_args(parser, default_border=4)
    parser.add_argument(
        "--ec",
        default="M",
        choices=["L", "M", "Q", "H", "l", "m", "q", "h"],
        help="Error correction level: L (~7%%), M (~15%%), Q (~25%%), H (~30%%) (default: M)",
    )
    parser.add_argument("--version", type=int, default=None, help="Force exact QR version (1-40)")
    parser.add_argument("--mask", type=int, default=None, help="Force exact mask pattern (0-7)")
    parser.add_argument(
        "--eci", type=int, default=None, help="Explicit ECI code (e.g., 26 for UTF-8; omitted by default)"
    )
    parser.add_argument("--fnc1", action="store_true", help="Prepend GS1/FNC1 (1st position) indicator")

    args = parser.parse_args(argv)
    try:
        payload, fmt = resolve_cli_payload_and_format(args, parser)
        if fmt == "png" and not args.output and sys.stdout.isatty():
            print(
                "Error: refusing to write binary PNG to interactive terminal; pass -o <file.png> or redirect stdout.",
                file=sys.stderr,
            )
            return 2

        symbol = encode_qr(
            payload,
            ec_level=args.ec,
            version=args.version,
            mask=args.mask,
            eci=args.eci,
            fnc1=args.fnc1,
        )
        if args.verbose:
            print(
                f"QR v{symbol.version} ({symbol.size}x{symbol.size}, EC={symbol.ec_level}, "
                f"mask={symbol.mask}, {symbol.data_codewords}/{symbol.total_codewords} data)",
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
            tmp_prefix=".qrcode_",
        )
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

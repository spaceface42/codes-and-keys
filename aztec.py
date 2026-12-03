#!/usr/bin/env python3
"""Thin CLI client for Aztec Code generation (powered by pybarcode)."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from pybarcode.aztec import (  # noqa: E402,F401
    AztecSymbol,
    encode_aztec,
    encode_data,
    generate_aztec_matrix,
)
from pybarcode.io_utils import add_common_cli_args, resolve_cli_payload_and_format  # noqa: E402
from pybarcode.render import emit_rendered_output, to_ascii, to_png, to_svg  # noqa: E402,F401


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate Aztec barcodes (SVG vector & 1-bit PNG pixel) using pybarcode."
    )
    add_common_cli_args(parser, default_border=2)
    parser.add_argument(
        "--ec", type=int, default=23, help="Minimum error correction percentage 0..99 (default: 23)"
    )
    parser.add_argument(
        "--layers", type=int, default=None, help="Force layer count (1-4 compact, 1-32 full)"
    )
    parser.add_argument(
        "--eci", type=int, default=None, help="Explicit ECI code (e.g., 26 for UTF-8; omitted by default)"
    )
    parser.add_argument(
        "--fnc1", action="store_true", help="Prepend GS1/FNC1 (FLG(0)) indicator"
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--compact", action="store_true", help="Force compact symbol (1-4 layers)")
    mode_group.add_argument("--full", action="store_true", help="Force full-range symbol (1-32 layers)")

    args = parser.parse_args(argv)
    try:
        payload, fmt = resolve_cli_payload_and_format(args, parser)
        if fmt == "png" and not args.output and sys.stdout.isatty():
            print(
                "Error: refusing to write binary PNG to interactive terminal; pass -o <file.png> or redirect stdout.",
                file=sys.stderr,
            )
            return 2

        compact_flag: Optional[bool] = True if args.compact else (False if args.full else None)
        symbol = encode_aztec(
            payload,
            ec_percent=args.ec,
            compact=compact_flag,
            layers=args.layers,
            eci=args.eci,
            fnc1=args.fnc1,
        )
        if args.verbose:
            kind = "compact" if symbol.compact else "full"
            print(
                f"Aztec {symbol.size}x{symbol.size} ({kind}, {symbol.layers} layers, "
                f"{symbol.word_size}-bit words, {symbol.data_codewords}/{symbol.total_codewords} data, "
                f"{symbol.ec_percent_actual}% ECC)",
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
            tmp_prefix=".aztec_",
        )
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

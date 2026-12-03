"""Shared bit, validation, and safe file/CLI I/O helpers."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from typing import List, Optional, Sequence, Tuple, Union


def require_int(
    name: str,
    val: object,
    min_val: Optional[int] = None,
    max_val: Optional[int] = None,
) -> int:
    """Validate that `val` is a true int (not bool) within optional bounds."""
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be an integer, got {val!r}")
    if min_val is not None and val < min_val:
        raise ValueError(f"{name} must be >= {min_val}, got {val}")
    if max_val is not None and val > max_val:
        raise ValueError(f"{name} must be <= {max_val}, got {val}")
    return val


def append_bits(bits: List[int], val: int, width: int) -> None:
    """Append `width` MSB-first bits of `val` onto `bits`."""
    for shift in range(width - 1, -1, -1):
        bits.append((val >> shift) & 1)


def bits_to_int(bits: Sequence[int]) -> int:
    """Convert an MSB-first bit sequence to an integer."""
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v


def read_bounded_stream(stream, max_bytes: int = 16384) -> bytes:
    """Read up to `max_bytes` from a binary stream, rejecting oversized input."""
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Input exceeds read limit ({max_bytes} bytes)")
    return data


def write_atomic(path: str, data: Union[str, bytes], prefix: str = ".barcode_") -> None:
    """Write `data` to `path` via a temporary file in the same directory."""
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path) or "."
    is_bytes = isinstance(data, (bytes, bytearray))
    mode = "wb" if is_bytes else "w"
    kwargs = {} if is_bytes else {"encoding": "utf-8"}

    fd, tmp_path = tempfile.mkstemp(prefix=prefix, dir=parent)
    try:
        with os.fdopen(fd, mode, **kwargs) as f:
            f.write(data)
        os.replace(tmp_path, abs_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def add_common_cli_args(parser: argparse.ArgumentParser, default_border: int) -> None:
    """Register shared payload, rendering, and output CLI options."""
    parser.add_argument("data", nargs="?", help="Text or data to encode")
    parser.add_argument(
        "-i", "--input-file", help="Read payload bytes from a file instead of CLI argument"
    )
    parser.add_argument(
        "--stdin", action="store_true", help="Read payload bytes from standard input"
    )
    parser.add_argument(
        "-o", "--output", help="Output file path (.svg or .png). Omit to print ASCII."
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=["svg", "png", "ascii"],
        help="Output format (inferred from --output extension if omitted)",
    )
    parser.add_argument(
        "--scale", type=int, default=10, help="Module size in pixels (default: 10)"
    )
    parser.add_argument(
        "--border",
        type=int,
        default=default_border,
        help=f"Quiet zone in modules (default: {default_border})",
    )
    parser.add_argument(
        "--fg", default="#000000", help="Foreground color as hex (default: #000000)"
    )
    parser.add_argument(
        "--bg",
        default="#ffffff",
        help="Background color as hex or 'transparent' (default: #ffffff)",
    )
    parser.add_argument(
        "--responsive",
        action="store_true",
        help="Omit width/height attributes on SVG output (viewBox only)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Print symbol metadata to stderr"
    )


def resolve_cli_payload_and_format(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> Tuple[Union[str, bytes], str]:
    """Read CLI payload (arg / file / stdin) and infer output format."""
    payload: Union[str, bytes]
    if args.input_file:
        with open(args.input_file, "rb") as f:
            payload = read_bounded_stream(f)
    elif args.stdin:
        payload = read_bounded_stream(sys.stdin.buffer)
    elif args.data is not None:
        payload = args.data
    else:
        parser.error("Provide positional data, --input-file, or --stdin")
        raise SystemExit(2)

    fmt = args.format
    if fmt is None:
        if args.output:
            lower = args.output.lower()
            if lower.endswith(".svg"):
                fmt = "svg"
            elif lower.endswith(".png"):
                fmt = "png"
            else:
                fmt = "ascii"
        else:
            fmt = "ascii"

    return payload, fmt

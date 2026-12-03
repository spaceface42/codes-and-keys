"""Shared SVG, 1-bit PNG, and Unicode ASCII renderers plus PNG/SVG readers."""

from __future__ import annotations

from collections import Counter
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from xml.sax.saxutils import escape as _xml_escape
from typing import List, Optional, Sequence, Tuple, Union

from .io_utils import require_int, write_atomic

Color = Union[str, Tuple[int, int, int]]

# Decoder-side resource limits. They are deliberately much larger than the
# largest supported barcode matrix (177x177) while preventing untrusted files
# from allocating unbounded Python lists or decompressed buffers.
MAX_DECODE_INPUT_BYTES = 16 * 1024 * 1024
MAX_PNG_PIXELS = 16 * 1024 * 1024
MAX_SVG_CHARS = 4 * 1024 * 1024
MAX_MATRIX_SIZE = 177


def _is_transparent(color: Optional[Color]) -> bool:
    if color is None:
        return True
    return isinstance(color, str) and color.strip().lower() in ("none", "transparent")


def _parse_rgb(color: Color) -> Tuple[int, int, int]:
    if isinstance(color, tuple):
        if len(color) != 3 or any(
            isinstance(c, bool) or not isinstance(c, int) or not (0 <= c <= 255)
            for c in color
        ):
            raise ValueError(f"RGB tuple must be 3 ints in 0..255, got {color!r}")
        return color
    if not isinstance(color, str):
        raise ValueError(f"Color must be hex string or RGB tuple, got {color!r}")
    s = color.strip()
    if s.startswith("#"):
        s = s[1:]
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise ValueError(f"Unsupported hex color: {color!r}")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _validate_matrix(matrix: Sequence[Sequence[int]]) -> int:
    n = len(matrix)
    if n == 0 or any(len(row) != n for row in matrix):
        raise ValueError("matrix must be a non-empty square 2D sequence")
    return n


def _validate_render_params(scale: int, border: int) -> None:
    require_int("scale/module_size", scale, 1)
    require_int("border", border, 0)


# ---------------------------------------------------------------------------
# Writers: SVG, 1-bit PNG, Unicode ASCII
# ---------------------------------------------------------------------------

def to_svg(
    matrix: Sequence[Sequence[int]],
    module_size: int = 10,
    border: int = 2,
    fg_color: str = "#000000",
    bg_color: Optional[str] = "#ffffff",
    responsive: bool = False,
) -> str:
    """Render a 2D binary matrix as a crisp vector SVG string."""
    _validate_render_params(module_size, border)
    n = _validate_matrix(matrix)
    total = (n + 2 * border) * module_size
    rects: List[str] = []
    for y, row in enumerate(matrix):
        x = 0
        while x < n:
            if row[x]:
                start_x = x
                while x < n and row[x]:
                    x += 1
                w = (x - start_x) * module_size
                px = (start_x + border) * module_size
                py = (y + border) * module_size
                rects.append(f'<rect x="{px}" y="{py}" width="{w}" height="{module_size}"/>')
            else:
                x += 1

    fg_esc = _xml_escape(fg_color, {'"': "&quot;"})
    bg_rect = ""
    if not _is_transparent(bg_color):
        assert bg_color is not None
        bg_esc = _xml_escape(bg_color, {'"': "&quot;"})
        bg_rect = f'  <rect width="100%" height="100%" fill="{bg_esc}"/>\n'

    dims = "" if responsive else f' width="{total}" height="{total}"'
    body = "\n  ".join(rects)
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {total} {total}"{dims} '
        f'shape-rendering="crispEdges">\n'
        f"{bg_rect}"
        f'  <g fill="{fg_esc}">\n'
        f'  {body}\n'
        f'  </g>\n'
        f'</svg>\n'
    )


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    chunk = chunk_type + data
    crc = zlib.crc32(chunk) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk + struct.pack(">I", crc)


def _clear_bit_range(buf: bytearray, offset: int, p0: int, p1: int) -> None:
    b0, o0 = divmod(p0, 8)
    b1, o1 = divmod(p1, 8)
    if b0 == b1:
        mask = (0xFF >> o0) & (0xFF << (8 - o1)) & 0xFF
        buf[offset + b0] &= ~mask
    else:
        buf[offset + b0] &= ~(0xFF >> o0) & 0xFF
        if b1 > b0 + 1:
            buf[offset + b0 + 1 : offset + b1] = b"\x00" * (b1 - b0 - 1)
        if o1 > 0:
            buf[offset + b1] &= ~(0xFF << (8 - o1)) & 0xFF


def to_png(
    matrix: Sequence[Sequence[int]],
    module_size: int = 10,
    border: int = 2,
    fg_color: Color = (0, 0, 0),
    bg_color: Optional[Color] = (255, 255, 255),
    *,
    scale: Optional[int] = None,
) -> bytes:
    """
    Render a 2D binary matrix as a compact 1-bit PNG using only stdlib (`zlib` + `struct`).

    Uses 1-bit grayscale (color type 0) for black-on-white, or 1-bit indexed
    palette (color type 3) for custom colors or transparent backgrounds.
    """
    # ``scale`` was the original public name. Keep accepting it for callers
    # upgrading from older versions, while making ``module_size`` consistent
    # with ``to_svg``.
    if scale is not None:
        if module_size != 10:
            raise ValueError("Pass either module_size or the deprecated scale alias, not both")
        module_size = scale

    _validate_render_params(module_size, border)
    n = _validate_matrix(matrix)
    fg = _parse_rgb(fg_color)
    transparent_bg = _is_transparent(bg_color)
    bg = (255, 255, 255) if transparent_bg else _parse_rgb(bg_color)  # type: ignore[arg-type]
    is_bw = (not transparent_bg) and fg == (0, 0, 0) and bg == (255, 255, 255)

    img_size = (n + 2 * border) * module_size
    row_byte_len = (img_size + 7) // 8

    bg_row_bytes = bytearray([0xFF] * row_byte_len)
    unused_bits = (8 - (img_size % 8)) % 8
    if unused_bits:
        bg_row_bytes[-1] = (0xFF << unused_bits) & 0xFF
    bg_scanline = b"\x00" + bytes(bg_row_bytes)

    raw_rows: List[bytes] = [bg_scanline] * (border * module_size)

    for row in matrix:
        line = bytearray(1 + row_byte_len)
        line[1:] = bg_row_bytes
        x = 0
        while x < n:
            if row[x]:
                start_x = x
                while x < n and row[x]:
                    x += 1
                _clear_bit_range(
                    line,
                    1,
                    (border + start_x) * module_size,
                    (border + x) * module_size,
                )
            else:
                x += 1
        scanline = bytes(line)
        raw_rows.extend([scanline] * module_size)

    raw_rows.extend([bg_scanline] * (border * module_size))

    compressed = zlib.compress(b"".join(raw_rows), level=9)
    color_type = 0 if is_bw else 3
    ihdr = struct.pack(">IIBBBBB", img_size, img_size, 1, color_type, 0, 0, 0)

    chunks = [b"\x89PNG\r\n\x1a\n", _png_chunk(b"IHDR", ihdr)]
    if not is_bw:
        chunks.append(_png_chunk(b"PLTE", bytes(fg + bg)))
        if transparent_bg:
            chunks.append(_png_chunk(b"tRNS", b"\xff\x00"))
    chunks.append(_png_chunk(b"IDAT", compressed))
    chunks.append(_png_chunk(b"IEND", b""))
    return b"".join(chunks)


def to_ascii(matrix: Sequence[Sequence[int]], border: int = 1) -> str:
    """Render a 2D binary matrix using Unicode half-block characters."""
    require_int("border", border, 0)
    n = _validate_matrix(matrix)
    padded: List[List[int]] = [[0] * (n + 2 * border) for _ in range(border)]
    for row in matrix:
        padded.append([0] * border + list(row) + [0] * border)
    padded.extend([[0] * (n + 2 * border) for _ in range(border)])

    lines: List[str] = []
    h = len(padded)
    for y in range(0, h, 2):
        top = padded[y]
        bot = padded[y + 1] if y + 1 < h else [0] * len(top)
        chars: List[str] = []
        for t, b in zip(top, bot):
            if t and b:
                chars.append("█")
            elif t and not b:
                chars.append("▀")
            elif not t and b:
                chars.append("▄")
            else:
                chars.append(" ")
        lines.append("".join(chars))
    return "\n".join(lines)


def emit_rendered_output(
    matrix: Sequence[Sequence[int]],
    fmt: str,
    output: Optional[str],
    scale: int,
    border: int,
    fg: str,
    bg: Optional[str],
    responsive: bool,
    tmp_prefix: str = ".barcode_",
) -> None:
    """Render `matrix` as svg/png/ascii and write atomically to file or stdout."""
    if fmt == "svg":
        svg = to_svg(
            matrix,
            module_size=scale,
            border=border,
            fg_color=fg,
            bg_color=bg,
            responsive=responsive,
        )
        if output:
            write_atomic(output, svg, prefix=tmp_prefix)
        else:
            sys.stdout.write(svg)
    elif fmt == "png":
        png = to_png(
            matrix,
            module_size=scale,
            border=border,
            fg_color=fg,
            bg_color=bg,
        )
        if output:
            write_atomic(output, png, prefix=tmp_prefix)
        else:
            sys.stdout.buffer.write(png)
    else:
        ascii_art = to_ascii(matrix, border=border)
        if output:
            write_atomic(output, ascii_art + "\n", prefix=tmp_prefix)
        else:
            print(ascii_art)


# ---------------------------------------------------------------------------
# Readers: PNG & SVG -> Binary Matrix
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def read_png_pixels(data: bytes) -> List[List[int]]:
    """Decode PNG bytes into a 2D binary pixel grid (1 = dark, 0 = light)."""
    if len(data) > MAX_DECODE_INPUT_BYTES:
        raise ValueError(
            f"PNG input exceeds decode limit ({MAX_DECODE_INPUT_BYTES} bytes)"
        )
    if len(data) < 8 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a valid PNG file")

    pos = 8
    ihdr: Optional[Tuple[int, int, int, int, int, int, int]] = None
    plte: Optional[bytes] = None
    trns: Optional[bytes] = None
    idat_parts: List[bytes] = []

    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        if pos + 12 + length > len(data):
            raise ValueError("Truncated PNG chunk")
        cdata = data[pos + 8 : pos + 8 + length]
        crc = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])[0]
        if (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) != crc:
            raise ValueError(f"Corrupt PNG CRC in chunk {ctype!r}")
        pos += 12 + length

        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", cdata)
        elif ctype == b"PLTE":
            plte = cdata
        elif ctype == b"tRNS":
            trns = cdata
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break

    if ihdr is None:
        raise ValueError("Missing PNG IHDR chunk")
    width, height, bit_depth, color_type, comp, filt, interlace = ihdr
    if width == 0 or height == 0:
        raise ValueError("PNG dimensions must be positive")
    if width * height > MAX_PNG_PIXELS:
        raise ValueError(
            f"PNG pixel count exceeds decode limit ({MAX_PNG_PIXELS} pixels)"
        )
    if comp != 0 or filt != 0 or interlace != 0:
        raise ValueError("Unsupported PNG compression/filter/interlace mode")

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ValueError(f"Unsupported PNG color type: {color_type}")

    raw = zlib.decompress(b"".join(idat_parts))
    bits_per_pixel = channels * bit_depth
    row_bytes = (width * bits_per_pixel + 7) // 8
    bpp_step = max(1, bits_per_pixel // 8)
    expected_len = height * (1 + row_bytes)
    if len(raw) != expected_len:
        raise ValueError(f"Unexpected decompressed PNG size: {len(raw)} != {expected_len}")

    prev = bytearray(row_bytes)
    rows_bytes: List[bytes] = []
    for y in range(height):
        start = y * (1 + row_bytes)
        ftype = raw[start]
        cur = bytearray(raw[start + 1 : start + 1 + row_bytes])
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(bpp_step, row_bytes):
                cur[i] = (cur[i] + cur[i - bpp_step]) & 0xFF
        elif ftype == 2:
            for i in range(row_bytes):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(row_bytes):
                left = cur[i - bpp_step] if i >= bpp_step else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(row_bytes):
                left = cur[i - bpp_step] if i >= bpp_step else 0
                up = prev[i]
                up_left = prev[i - bpp_step] if i >= bpp_step else 0
                cur[i] = (cur[i] + _paeth(left, up, up_left)) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter type {ftype}")
        rows_bytes.append(bytes(cur))
        prev = cur

    grid: List[List[int]] = []
    max_sample = (1 << bit_depth) - 1

    def lum_rgb(r: int, g: int, b: int, a: int = 255) -> int:
        if a < 255:
            inv = 255 - a
            r = (r * a + 255 * inv) // 255
            g = (g * a + 255 * inv) // 255
            b = (b * a + 255 * inv) // 255
        return 1 if ((299 * r + 587 * g + 114 * b) // 1000) < 128 else 0

    for rb in rows_bytes:
        row: List[int] = []
        if color_type in (0, 3) and bit_depth < 8:
            mask = (1 << bit_depth) - 1
            per_byte = 8 // bit_depth
            for x in range(width):
                byte_val = rb[x // per_byte]
                shift = 8 - bit_depth * ((x % per_byte) + 1)
                idx = (byte_val >> shift) & mask
                if color_type == 0:
                    val = (idx * 255) // max_sample
                    row.append(1 if val < 128 else 0)
                else:
                    assert plte is not None
                    r, g, b = plte[idx * 3 : idx * 3 + 3]
                    a = trns[idx] if (trns is not None and idx < len(trns)) else 255
                    row.append(lum_rgb(r, g, b, a))
        elif bit_depth == 8:
            for x in range(width):
                off = x * channels
                if color_type == 0:
                    row.append(1 if rb[off] < 128 else 0)
                elif color_type == 2:
                    row.append(lum_rgb(rb[off], rb[off + 1], rb[off + 2]))
                elif color_type == 3:
                    assert plte is not None
                    idx = rb[off]
                    r, g, b = plte[idx * 3 : idx * 3 + 3]
                    a = trns[idx] if (trns is not None and idx < len(trns)) else 255
                    row.append(lum_rgb(r, g, b, a))
                elif color_type == 4:
                    row.append(lum_rgb(rb[off], rb[off], rb[off], rb[off + 1]))
                else:
                    row.append(lum_rgb(rb[off], rb[off + 1], rb[off + 2], rb[off + 3]))
        elif bit_depth == 16:
            for x in range(width):
                off = x * channels * 2
                if color_type == 0:
                    row.append(1 if rb[off] < 128 else 0)
                elif color_type == 2:
                    row.append(lum_rgb(rb[off], rb[off + 2], rb[off + 4]))
                elif color_type == 4:
                    row.append(lum_rgb(rb[off], rb[off], rb[off], rb[off + 2]))
                else:
                    row.append(lum_rgb(rb[off], rb[off + 2], rb[off + 4], rb[off + 6]))
        else:
            raise ValueError(f"Unsupported PNG bit depth {bit_depth} for color type {color_type}")
        grid.append(row)

    return grid


def raster_to_module_matrix(pixels: List[List[int]]) -> List[List[int]]:
    """Crop quiet zone from a binary pixel raster and sample the exact module grid."""
    h = len(pixels)
    w = len(pixels[0]) if h else 0
    if h == 0 or w == 0:
        raise ValueError("Empty pixel grid")
    if h > MAX_PNG_PIXELS or w > MAX_PNG_PIXELS or h * w > MAX_PNG_PIXELS:
        raise ValueError(f"Pixel grid exceeds decode limit ({MAX_PNG_PIXELS} pixels)")
    if any(len(row) != w for row in pixels):
        raise ValueError("Pixel grid must be rectangular")

    min_y, max_y = h, -1
    min_x, max_x = w, -1
    for y in range(h):
        row = pixels[y]
        for x in range(w):
            if row[x]:
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x

    if max_y < min_y:
        raise ValueError("No dark modules found in image")

    box_h = max_y - min_y + 1
    box_w = max_x - min_x + 1

    runs: List[int] = []
    step_y = max(1, box_h // 40)
    for y in range(min_y, max_y + 1, step_y):
        row = pixels[y]
        cur = row[min_x]
        run = 1
        for x in range(min_x + 1, max_x + 1):
            if row[x] == cur:
                run += 1
            else:
                runs.append(run)
                cur = row[x]
                run = 1
        runs.append(run)

    step_x = max(1, box_w // 40)
    for x in range(min_x, max_x + 1, step_x):
        cur = pixels[min_y][x]
        run = 1
        for y in range(min_y + 1, max_y + 1):
            if pixels[y][x] == cur:
                run += 1
            else:
                runs.append(run)
                cur = pixels[y][x]
                run = 1
        runs.append(run)

    scale = 0
    for r in runs:
        scale = math.gcd(scale, r)
    if scale <= 1 and runs:
        min_run = min(runs)
        if min_run >= 2:
            small_runs = [r for r in runs if r <= int(min_run * 1.6)]
            scale = Counter(small_runs).most_common(1)[0][0]
        else:
            scale = 1
    if scale <= 0:
        scale = 1

    rows_n = round(box_h / scale)
    cols_n = round(box_w / scale)
    n = max(rows_n, cols_n)
    if n < 11:
        raise ValueError(f"Detected matrix size {n} is too small for Aztec/QR/Micro QR")

    step_f_y = box_h / rows_n
    step_f_x = box_w / cols_n
    mat = [[0] * n for _ in range(n)]
    for ry in range(rows_n):
        sy = min(h - 1, int(min_y + (ry + 0.5) * step_f_y))
        for rx in range(cols_n):
            sx = min(w - 1, int(min_x + (rx + 0.5) * step_f_x))
            mat[ry][rx] = pixels[sy][sx]
    return mat


def _parse_svg_number(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    m = re.match(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+))", val)
    return float(m.group(1)) if m else None


def _is_light_fill(fill: Optional[str]) -> bool:
    if fill is None:
        return False
    f = fill.strip().lower()
    if f in ("none", "transparent", "white", "#fff", "#ffffff"):
        return True
    if f.startswith("#"):
        h = f[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            try:
                r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
                return (299 * r + 587 * g + 114 * b) // 1000 >= 200
            except ValueError:
                return False
    return False


def _rects_from_path_d(d: str) -> List[Tuple[float, float, float, float]]:
    tokens = re.findall(r"[A-Za-z]|[+-]?(?:\d+\.?\d*|\.\d+)", d)
    rects: List[Tuple[float, float, float, float]] = []
    i = 0
    cmd = ""
    cx = cy = 0.0
    pts: List[Tuple[float, float]] = []

    def flush_poly() -> None:
        if len(pts) >= 4:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            w = max(xs) - min(xs)
            h = max(ys) - min(ys)
            if w > 0 and h > 0:
                rects.append((min(xs), min(ys), w, h))
        pts.clear()

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                flush_poly()
            continue
        if cmd == "M":
            flush_poly()
            cx, cy = float(tokens[i]), float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
            cmd = "L"
        elif cmd == "m":
            flush_poly()
            cx += float(tokens[i])
            cy += float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
            cmd = "l"
        elif cmd == "L":
            cx, cy = float(tokens[i]), float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
        elif cmd == "l":
            cx += float(tokens[i])
            cy += float(tokens[i + 1])
            pts.append((cx, cy))
            i += 2
        elif cmd == "H":
            cx = float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "h":
            cx += float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "V":
            cy = float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "v":
            cy += float(tokens[i])
            pts.append((cx, cy))
            i += 1
        else:
            i += 1
    flush_poly()
    return rects


def read_svg_matrix(svg_text: str) -> List[List[int]]:
    """Parse an SVG barcode string into a 2D binary matrix (1 = dark, 0 = light)."""
    if len(svg_text) > MAX_SVG_CHARS:
        raise ValueError(f"SVG input exceeds decode limit ({MAX_SVG_CHARS} characters)")
    root = ET.fromstring(svg_text)
    vb = root.attrib.get("viewBox")
    vb_w = vb_h = None
    if vb:
        parts = [float(p) for p in re.split(r"[\s,]+", vb.strip()) if p]
        if len(parts) == 4:
            vb_w, vb_h = parts[2], parts[3]

    rects: List[Tuple[float, float, float, float]] = []

    def walk(elem: ET.Element, cur_fill: Optional[str], tx: float, ty: float) -> None:
        tag = elem.tag.split("}")[-1]
        fill = elem.attrib.get("fill", cur_fill)
        transform = elem.attrib.get("transform", "")
        m_tr = re.search(
            r"translate\(\s*([+-]?(?:\d+\.?\d*|\.\d+))(?:\s*[\s,]\s*([+-]?(?:\d+\.?\d*|\.\d+)))?\s*\)",
            transform,
        )
        if m_tr:
            tx += float(m_tr.group(1))
            if m_tr.group(2) is not None:
                ty += float(m_tr.group(2))

        if tag == "rect":
            w_attr = elem.attrib.get("width", "")
            h_attr = elem.attrib.get("height", "")
            if w_attr.endswith("%") or h_attr.endswith("%"):
                return
            x = (_parse_svg_number(elem.attrib.get("x")) or 0.0) + tx
            y = (_parse_svg_number(elem.attrib.get("y")) or 0.0) + ty
            w = _parse_svg_number(w_attr) or 0.0
            h = _parse_svg_number(h_attr) or 0.0
            if w <= 0 or h <= 0:
                return
            if vb_w is not None and vb_h is not None and abs(w - vb_w) < 1e-6 and abs(h - vb_h) < 1e-6:
                return
            if not _is_light_fill(fill):
                rects.append((x, y, w, h))
        elif tag == "path":
            if not _is_light_fill(fill):
                for x, y, w, h in _rects_from_path_d(elem.attrib.get("d", "")):
                    if vb_w is not None and vb_h is not None and abs(w - vb_w) < 1e-6 and abs(h - vb_h) < 1e-6:
                        continue
                    rects.append((x + tx, y + ty, w, h))
        else:
            for child in elem:
                walk(child, fill, tx, ty)

    walk(root, root.attrib.get("fill"), 0.0, 0.0)
    if not rects:
        raise ValueError("No barcode rectangles found in SVG")

    min_x = min(r[0] for r in rects)
    min_y = min(r[1] for r in rects)
    max_x = max(r[0] + r[2] for r in rects)
    max_y = max(r[1] + r[3] for r in rects)

    unit = min(min(r[2], r[3]) for r in rects)
    cols_n = round((max_x - min_x) / unit)
    rows_n = round((max_y - min_y) / unit)
    n = max(rows_n, cols_n)
    if n < 11:
        raise ValueError(f"Detected SVG matrix size {n} is too small")
    if n > MAX_MATRIX_SIZE:
        raise ValueError(
            f"Detected SVG matrix size {n} exceeds decode limit ({MAX_MATRIX_SIZE})"
        )

    mat = [[0] * n for _ in range(n)]
    for x, y, w, h in rects:
        c0 = round((x - min_x) / unit)
        r0 = round((y - min_y) / unit)
        cw = max(1, round(w / unit))
        ch = max(1, round(h / unit))
        for ry in range(r0, min(n, r0 + ch)):
            for rx in range(c0, min(n, c0 + cw)):
                mat[ry][rx] = 1
    return mat

"""ISO/IEC 18004 Micro QR Code (M1-M4) encoder and decoder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from .gf import rs_correct, rs_encode
from .io_utils import append_bits, bits_to_int, require_int

_MAX_INPUT_BYTES = 128
_QR_GF_POLY = 0x11D

_SYMBOL_TABLE: Tuple[Tuple[str, int, str, int, int, int], ...] = (
    ("M1", 11, "-", 20, 2, 3),
    ("M2", 13, "L", 40, 5, 5),
    ("M2", 13, "M", 32, 6, 5),
    ("M3", 15, "L", 84, 6, 7),
    ("M3", 15, "M", 68, 8, 7),
    ("M4", 17, "L", 128, 8, 9),
    ("M4", 17, "M", 112, 10, 9),
    ("M4", 17, "Q", 80, 14, 9),
)

_ALPHANUM_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_ALPHANUM_MAP: Dict[int, int] = {ord(c): i for i, c in enumerate(_ALPHANUM_CHARS)}
_DIGIT_SET = set(range(ord("0"), ord("9") + 1))

MODE_NUM = 0
MODE_ALNUM = 1
MODE_BYTE = 2

_MODE_IND_BITS: Dict[str, int] = {"M1": 0, "M2": 1, "M3": 2, "M4": 3}
_CCI_BITS: Dict[str, Tuple[int, Optional[int], Optional[int]]] = {
    "M1": (3, None, None),
    "M2": (4, 3, None),
    "M3": (5, 4, 4),
    "M4": (6, 5, 5),
}


def _encode_segments_micro(data: bytes, ver: str) -> Optional[List[Tuple[int, int, int]]]:
    n = len(data)
    mode_w = _MODE_IND_BITS[ver]
    cci_num, cci_alnum, cci_byte = _CCI_BITS[ver]
    INF = 10**9

    dp: List[List[Tuple[int, int, int]]] = [
        [(INF, -1, 0) for _ in range(6)] for _ in range(n + 1)
    ]

    for i in range(n):
        b = data[i]
        is_num = b in _DIGIT_SET
        is_alnum = (cci_alnum is not None) and (b in _ALPHANUM_MAP)
        can_byte = cci_byte is not None
        row_i = dp[i]
        row_next = dp[i + 1]

        if i == 0:
            best_prev_cost, best_prev_state = 0, -1
        else:
            best_prev_state = min(range(6), key=lambda s: row_i[s][0])
            best_prev_cost = row_i[best_prev_state][0]
            if best_prev_cost >= INF:
                return None

        if is_num:
            c = best_prev_cost + (mode_w + cci_num) + 4
            if c < row_next[1][0]:
                row_next[1] = (c, best_prev_state, 1)
        if is_alnum:
            assert cci_alnum is not None
            c = best_prev_cost + (mode_w + cci_alnum) + 6
            if c < row_next[4][0]:
                row_next[4] = (c, best_prev_state, 1)
        if can_byte:
            assert cci_byte is not None
            c = best_prev_cost + (mode_w + cci_byte) + 8
            if c < row_next[5][0]:
                row_next[5] = (c, best_prev_state, 1)

        if i == 0:
            continue

        if is_num:
            if row_i[1][0] + 3 < row_next[2][0]:
                row_next[2] = (row_i[1][0] + 3, 1, 0)
            if row_i[2][0] + 3 < row_next[0][0]:
                row_next[0] = (row_i[2][0] + 3, 2, 0)
            if row_i[0][0] + 4 < row_next[1][0]:
                row_next[1] = (row_i[0][0] + 4, 0, 0)
        if is_alnum:
            if row_i[4][0] + 5 < row_next[3][0]:
                row_next[3] = (row_i[4][0] + 5, 4, 0)
            if row_i[3][0] + 6 < row_next[4][0]:
                row_next[4] = (row_i[3][0] + 6, 3, 0)
        if can_byte and row_i[5][0] + 8 < row_next[5][0]:
            row_next[5] = (row_i[5][0] + 8, 5, 0)

    best_end = min(range(6), key=lambda s: dp[n][s][0])
    if dp[n][best_end][0] >= INF:
        return None

    def state_mode(s: int) -> int:
        if s <= 2:
            return MODE_NUM
        if s <= 4:
            return MODE_ALNUM
        return MODE_BYTE

    segments: List[Tuple[int, int, int]] = []
    cur_s = best_end
    seg_end = n
    for i in range(n, 0, -1):
        _, prev_s, is_new = dp[i][cur_s]
        if is_new:
            segments.append((state_mode(cur_s), i - 1, seg_end))
            seg_end = i - 1
        cur_s = prev_s
    segments.reverse()
    return segments


def _build_micro_bits(
    data: bytes, ver: str, segments: List[Tuple[int, int, int]]
) -> List[int]:
    bits: List[int] = []
    mode_w = _MODE_IND_BITS[ver]
    cci_tuple = _CCI_BITS[ver]

    for mode, start, end in segments:
        chunk = data[start:end]
        cci_w = cci_tuple[mode]
        assert cci_w is not None
        if mode_w > 0:
            append_bits(bits, mode, mode_w)
        append_bits(bits, len(chunk), cci_w)
        if mode == MODE_NUM:
            i = 0
            m = len(chunk)
            while i + 3 <= m:
                val = (chunk[i] - 48) * 100 + (chunk[i + 1] - 48) * 10 + (chunk[i + 2] - 48)
                append_bits(bits, val, 10)
                i += 3
            if m - i == 2:
                append_bits(bits, (chunk[i] - 48) * 10 + (chunk[i + 1] - 48), 7)
            elif m - i == 1:
                append_bits(bits, chunk[i] - 48, 4)
        elif mode == MODE_ALNUM:
            i = 0
            m = len(chunk)
            while i + 2 <= m:
                val = _ALPHANUM_MAP[chunk[i]] * 45 + _ALPHANUM_MAP[chunk[i + 1]]
                append_bits(bits, val, 11)
                i += 2
            if m - i == 1:
                append_bits(bits, _ALPHANUM_MAP[chunk[i]], 6)
        else:
            for b in chunk:
                append_bits(bits, b, 8)
    return bits


def _pad_and_encode_rs(
    data_bits: List[int], data_cap_bits: int, ec_cw: int, term_bits: int
) -> List[int]:
    bits = list(data_bits)
    term = min(term_bits, data_cap_bits - len(bits))
    bits.extend([0] * term)

    if len(bits) < data_cap_bits:
        pad_to_byte = min((8 - (len(bits) % 8)) % 8, data_cap_bits - len(bits))
        bits.extend([0] * pad_to_byte)

    pad_toggle = 0
    while len(bits) + 8 <= data_cap_bits:
        append_bits(bits, 0xEC if pad_toggle == 0 else 0x11, 8)
        pad_toggle ^= 1

    if len(bits) < data_cap_bits:
        bits.extend([0] * (data_cap_bits - len(bits)))

    data_cw: List[int] = []
    pos = 0
    while pos + 8 <= data_cap_bits:
        data_cw.append(bits_to_int(bits[pos : pos + 8]))
        pos += 8
    if pos < data_cap_bits:
        data_cw.append(bits_to_int(bits[pos:data_cap_bits]))

    ecc = rs_encode(data_cw, ec_cw, 8, _QR_GF_POLY, fcr=0)
    out_bits = list(bits)
    for b in ecc:
        append_bits(out_bits, b, 8)
    return out_bits


def _bch_micro_format(symbol_num: int, mask_id: int) -> int:
    data = (symbol_num << 2) | mask_id
    rem = data << 10
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= 0x537 << (shift - 10)
    return ((data << 10) | rem) ^ 0x4445


def _build_base_micro_matrix(size: int) -> Tuple[List[List[int]], List[List[bool]]]:
    grid = [[0] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(y: int, x: int, val: int) -> None:
        grid[y][x] = val
        is_func[y][x] = True

    for y in range(8):
        for x in range(8):
            if y == 7 or x == 7:
                set_func(y, x, 0)
            else:
                dist = max(abs(y - 3), abs(x - 3))
                set_func(y, x, 0 if dist == 2 else 1)

    for i in range(8, size):
        val = 1 if (i % 2 == 0) else 0
        set_func(0, i, val)
        set_func(i, 0, val)

    for r in range(1, 9):
        is_func[r][8] = True
    for c in range(1, 8):
        is_func[8][c] = True

    return grid, is_func


def _write_micro_format_info(grid: List[List[int]], symbol_num: int, mask_id: int) -> None:
    fmt = _bch_micro_format(symbol_num, mask_id)
    for i in range(15):
        bit = (fmt >> i) & 1
        if i < 8:
            grid[i + 1][8] = bit
        else:
            grid[8][15 - i] = bit


def _place_micro_bits(
    grid: List[List[int]], is_func: List[List[bool]], bits: List[int]
) -> None:
    size = len(grid)
    idx = 0
    n_bits = len(bits)
    going_up = True
    x = size - 1
    while x > 0:
        ys = range(size - 1, -1, -1) if going_up else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if not is_func[y][xx]:
                    grid[y][xx] = bits[idx] if idx < n_bits else 0
                    idx += 1
        going_up = not going_up
        x -= 2


_MICRO_MASK_FUNCS: Tuple[Callable[[int, int], bool], ...] = (
    lambda y, x: y % 2 == 0,
    lambda y, x: (y // 2 + x // 3) % 2 == 0,
    lambda y, x: ((y * x) % 2 + (y * x) % 3) % 2 == 0,
    lambda y, x: ((y + x) % 2 + (y * x) % 3) % 2 == 0,
)


def _micro_mask_score(grid: List[List[int]]) -> int:
    n = len(grid)
    sum1 = sum(grid[y][n - 1] for y in range(1, n))
    sum2 = sum(grid[n - 1][x] for x in range(1, n))
    return (sum1 * 16 + sum2) if sum1 <= sum2 else (sum2 * 16 + sum1)


@dataclass(frozen=True)
class MicroQRSymbol:
    """Generated Micro QR Code matrix and encoding metadata."""

    matrix: List[List[int]]
    size: int
    version: str
    ec_level: str
    mask: int
    data_bits: int
    capacity_bits: int


def encode_micro_qr(
    data: Union[str, bytes],
    ec_level: Optional[str] = None,
    version: Optional[str] = None,
    mask: Optional[int] = None,
) -> MicroQRSymbol:
    """Encode `data` into a Micro QR Code (`M1`..`M4`) and return a `MicroQRSymbol`."""
    if isinstance(data, str):
        raw = data.encode("utf-8")
    elif isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:
        raise ValueError(f"data must be str or bytes-like, got {type(data).__name__}")

    if len(raw) == 0:
        raise ValueError("Input data must not be empty")
    if len(raw) > _MAX_INPUT_BYTES:
        raise ValueError(f"Input length {len(raw)} bytes exceeds maximum Micro QR capacity")

    ver_norm: Optional[str] = None
    if version is not None:
        if not isinstance(version, str) or version.upper() not in _MODE_IND_BITS:
            raise ValueError(f"version must be M1, M2, M3, or M4, got {version!r}")
        ver_norm = version.upper()

    ec_norm: Optional[str] = None
    if ec_level is not None:
        if not isinstance(ec_level, str) or ec_level.upper() not in ("-", "L", "M", "Q"):
            raise ValueError(f"ec_level must be '-', 'L', 'M', or 'Q', got {ec_level!r}")
        ec_norm = ec_level.upper()

    if mask is not None:
        require_int("mask", mask, 0, 3)

    candidates = []
    for sym_num, (v, sz, ec, cap_bits, ec_cw, term_bits) in enumerate(_SYMBOL_TABLE):
        if ver_norm is not None and v != ver_norm:
            continue
        if ec_norm is not None and ec != ec_norm:
            continue
        candidates.append((sym_num, v, sz, ec, cap_bits, ec_cw, term_bits))

    if not candidates:
        raise ValueError(f"Unsupported Micro QR combination: version={ver_norm}, ec_level={ec_norm}")

    candidates.sort(key=lambda item: (item[2], -item[4]))

    seg_cache: Dict[str, Optional[List[int]]] = {}
    chosen = None
    chosen_bits: List[int] = []
    for cand in candidates:
        sym_num, v, sz, ec, cap_bits, ec_cw, term_bits = cand
        if v not in seg_cache:
            segs = _encode_segments_micro(raw, v)
            seg_cache[v] = _build_micro_bits(raw, v, segs) if segs is not None else None
        bits = seg_cache[v]
        if bits is not None and len(bits) <= cap_bits:
            chosen = cand
            chosen_bits = bits
            break

    if chosen is None:
        raise ValueError("Data too large or contains characters unsupported by requested Micro QR version")

    sym_num, v, size, ec, cap_bits, ec_cw, term_bits = chosen
    stream_bits = _pad_and_encode_rs(chosen_bits, cap_bits, ec_cw, term_bits)

    base_grid, is_func = _build_base_micro_matrix(size)
    _place_micro_bits(base_grid, is_func, stream_bits)

    mask_ids = [mask] if mask is not None else [0, 1, 2, 3]
    best_mask = mask_ids[0]
    best_grid: Optional[List[List[int]]] = None
    best_score = -1

    for mid in mask_ids:
        mfn = _MICRO_MASK_FUNCS[mid]
        cand_grid = [
            [
                base_grid[y][x] ^ (1 if (not is_func[y][x] and mfn(y, x)) else 0)
                for x in range(size)
            ]
            for y in range(size)
        ]
        _write_micro_format_info(cand_grid, sym_num, mid)
        if len(mask_ids) == 1:
            best_mask = mid
            best_grid = cand_grid
            break
        score = _micro_mask_score(cand_grid)
        if score > best_score:
            best_score = score
            best_mask = mid
            best_grid = cand_grid

    assert best_grid is not None
    return MicroQRSymbol(
        matrix=best_grid,
        size=size,
        version=v,
        ec_level=ec,
        mask=best_mask,
        data_bits=len(chosen_bits),
        capacity_bits=cap_bits,
    )


def generate_micro_qr_matrix(
    data: Union[str, bytes],
    ec_level: Optional[str] = None,
    version: Optional[str] = None,
    mask: Optional[int] = None,
) -> List[List[int]]:
    """Generate a Micro QR Code as a 2D matrix of 0 (light) and 1 (dark)."""
    return encode_micro_qr(data, ec_level=ec_level, version=version, mask=mask).matrix


# ---------------------------------------------------------------------------
# Detection & Decoding
# ---------------------------------------------------------------------------

def is_micro_qr_oriented(mat: Sequence[Sequence[int]]) -> bool:
    n = len(mat)
    if n not in (11, 13, 15, 17):
        return False
    for dy in range(7):
        for dx in range(7):
            dist = max(abs(dy - 3), abs(dx - 3))
            if mat[dy][dx] != (0 if dist == 2 else 1):
                return False
    for i in range(8):
        if mat[7][i] != 0 or mat[i][7] != 0:
            return False
    for i in range(8, n):
        exp = 1 if (i % 2 == 0) else 0
        if mat[0][i] != exp or mat[i][0] != exp:
            return False
    return True


def decode_micro_qr_oriented(
    mat: Sequence[Sequence[int]],
) -> Tuple[bytes, str, str, int, int]:
    """
    Decode an upright Micro QR matrix (with BCH nearest-match & RS recovery).
    Returns `(data, version, ec_level, mask, corrected_errors)`.
    """
    size = len(mat)
    fmt = 0
    for i in range(15):
        bit = mat[i + 1][8] if i < 8 else mat[8][15 - i]
        fmt |= bit << i

    best_dist = 16
    best_sym = 0
    best_mask = 0
    for sym_num in range(8):
        if _SYMBOL_TABLE[sym_num][1] != size:
            continue
        for mid in range(4):
            dist = (fmt ^ _bch_micro_format(sym_num, mid)).bit_count()
            if dist < best_dist:
                best_dist = dist
                best_sym = sym_num
                best_mask = mid
    if best_dist > 3:
        raise ValueError("Micro QR format information unrecoverable")

    ver, _, ec_level, data_bits_cap, ec_cw, term_bits = _SYMBOL_TABLE[best_sym]
    _, is_func = _build_base_micro_matrix(size)
    mfn = _MICRO_MASK_FUNCS[best_mask]

    bits: List[int] = []
    going_up = True
    x = size - 1
    while x > 0:
        ys = range(size - 1, -1, -1) if going_up else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if not is_func[y][xx]:
                    bits.append(mat[y][xx] ^ (1 if mfn(y, xx) else 0))
        going_up = not going_up
        x -= 2

    data_cw: List[int] = []
    pos = 0
    while pos + 8 <= data_bits_cap:
        data_cw.append(bits_to_int(bits[pos : pos + 8]))
        pos += 8
    has_nibble = pos < data_bits_cap
    if has_nibble:
        data_cw.append(bits_to_int(bits[pos:data_bits_cap]))

    ecc_cw = [
        bits_to_int(bits[data_bits_cap + i * 8 : data_bits_cap + (i + 1) * 8])
        for i in range(ec_cw)
    ]

    fixed, errs = rs_correct(data_cw + ecc_cw, ec_cw, 8, _QR_GF_POLY, fcr=0)
    if ver == "M1" and errs > 0:
        raise ValueError("Micro QR M1 checksum mismatch (no error correction)")

    d_bits: List[int] = []
    n_data_cw = len(data_cw)
    for i in range(n_data_cw):
        w = 4 if (has_nibble and i == n_data_cw - 1) else 8
        for s in range(w - 1, -1, -1):
            d_bits.append((fixed[i] >> s) & 1)

    mode_w = _MODE_IND_BITS[ver]
    cci_tuple = _CCI_BITS[ver]
    out = bytearray()
    p = 0

    def read(w: int) -> int:
        nonlocal p
        if p + w > len(d_bits):
            raise ValueError("Truncated Micro QR bitstream")
        v = bits_to_int(d_bits[p : p + w])
        p += w
        return v

    while p < len(d_bits):
        if len(d_bits) - p < term_bits:
            break
        if bits_to_int(d_bits[p : p + term_bits]) == 0:
            break
        mode = read(mode_w) if mode_w > 0 else MODE_NUM
        cci_w = cci_tuple[mode]
        if cci_w is None:
            raise ValueError(f"Unsupported mode {mode} for Micro QR {ver}")
        cnt = read(cci_w)
        if mode == MODE_NUM:
            while cnt >= 3:
                out.extend(f"{read(10):03d}".encode("ascii"))
                cnt -= 3
            if cnt == 2:
                out.extend(f"{read(7):02d}".encode("ascii"))
            elif cnt == 1:
                out.extend(f"{read(4):01d}".encode("ascii"))
        elif mode == MODE_ALNUM:
            while cnt >= 2:
                val = read(11)
                out.append(ord(_ALPHANUM_CHARS[val // 45]))
                out.append(ord(_ALPHANUM_CHARS[val % 45]))
                cnt -= 2
            if cnt == 1:
                out.append(ord(_ALPHANUM_CHARS[read(6)]))
        elif mode == MODE_BYTE:
            for _ in range(cnt):
                out.append(read(8))
        else:
            raise ValueError(f"Unsupported Micro QR mode {mode}")

    return bytes(out), ver, ec_level, best_mask, errs

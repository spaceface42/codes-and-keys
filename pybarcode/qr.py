"""ISO/IEC 18004 QR Code (Model 2, versions 1-40) encoder and decoder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from .gf import rs_correct, rs_encode
from .io_utils import append_bits, bits_to_int, require_int

_MAX_INPUT_BYTES = 8192
_QR_GF_POLY = 0x11D

_EC_LEVEL_BITS: Dict[str, int] = {"L": 1, "M": 0, "Q": 3, "H": 2}
_EC_LEVEL_ORDER = ("L", "M", "Q", "H")

_VERSION_EC_TABLE: Tuple[Tuple[Tuple[int, int, int, int, int], ...], ...] = (
    ((7, 1, 19, 0, 0), (10, 1, 16, 0, 0), (13, 1, 13, 0, 0), (17, 1, 9, 0, 0)),
    ((10, 1, 34, 0, 0), (16, 1, 28, 0, 0), (22, 1, 22, 0, 0), (28, 1, 16, 0, 0)),
    ((15, 1, 55, 0, 0), (26, 1, 44, 0, 0), (18, 2, 17, 0, 0), (22, 2, 13, 0, 0)),
    ((20, 1, 80, 0, 0), (18, 2, 32, 0, 0), (26, 2, 24, 0, 0), (16, 4, 9, 0, 0)),
    ((26, 1, 108, 0, 0), (24, 2, 43, 0, 0), (18, 2, 15, 2, 16), (22, 2, 11, 2, 12)),
    ((18, 2, 68, 0, 0), (16, 4, 27, 0, 0), (24, 4, 19, 0, 0), (28, 4, 15, 0, 0)),
    ((20, 2, 78, 0, 0), (18, 4, 31, 0, 0), (18, 2, 14, 4, 15), (26, 4, 13, 1, 14)),
    ((24, 2, 97, 0, 0), (22, 2, 38, 2, 39), (22, 4, 18, 2, 19), (26, 4, 14, 2, 15)),
    ((30, 2, 116, 0, 0), (22, 3, 36, 2, 37), (20, 4, 16, 4, 17), (24, 4, 12, 4, 13)),
    ((18, 2, 68, 2, 69), (26, 4, 43, 1, 44), (24, 6, 19, 2, 20), (28, 6, 15, 2, 16)),
    ((20, 4, 81, 0, 0), (30, 1, 50, 4, 51), (28, 4, 22, 4, 23), (24, 3, 12, 8, 13)),
    ((24, 2, 92, 2, 93), (22, 6, 36, 2, 37), (26, 4, 20, 6, 21), (28, 7, 14, 4, 15)),
    ((26, 4, 107, 0, 0), (22, 8, 37, 1, 38), (24, 8, 20, 4, 21), (22, 12, 11, 4, 12)),
    ((30, 3, 115, 1, 116), (24, 4, 40, 5, 41), (20, 11, 16, 5, 17), (24, 11, 12, 5, 13)),
    ((22, 5, 87, 1, 88), (24, 5, 41, 5, 42), (30, 5, 24, 7, 25), (24, 11, 12, 7, 13)),
    ((24, 5, 98, 1, 99), (28, 7, 45, 3, 46), (24, 15, 19, 2, 20), (30, 3, 15, 13, 16)),
    ((28, 1, 107, 5, 108), (28, 10, 46, 1, 47), (28, 1, 22, 15, 23), (28, 2, 14, 17, 15)),
    ((30, 5, 120, 1, 121), (26, 9, 43, 4, 44), (28, 17, 22, 1, 23), (28, 2, 14, 19, 15)),
    ((28, 3, 113, 4, 114), (26, 3, 44, 11, 45), (26, 17, 21, 4, 22), (26, 9, 13, 16, 14)),
    ((28, 3, 107, 5, 108), (26, 3, 41, 13, 42), (30, 15, 24, 5, 25), (28, 15, 15, 10, 16)),
    ((28, 4, 116, 4, 117), (26, 17, 42, 0, 0), (28, 17, 22, 6, 23), (30, 19, 16, 6, 17)),
    ((28, 2, 111, 7, 112), (28, 17, 46, 0, 0), (30, 7, 24, 16, 25), (24, 34, 13, 0, 0)),
    ((30, 4, 121, 5, 122), (28, 4, 47, 14, 48), (30, 11, 24, 14, 25), (30, 16, 15, 14, 16)),
    ((30, 6, 117, 4, 118), (28, 6, 45, 14, 46), (30, 11, 24, 16, 25), (30, 30, 16, 2, 17)),
    ((26, 8, 106, 4, 107), (28, 8, 47, 13, 48), (30, 7, 24, 22, 25), (30, 22, 15, 13, 16)),
    ((28, 10, 114, 2, 115), (28, 19, 46, 4, 47), (28, 28, 22, 6, 23), (30, 33, 16, 4, 17)),
    ((30, 8, 122, 4, 123), (28, 22, 45, 3, 46), (30, 8, 23, 26, 24), (30, 12, 15, 28, 16)),
    ((30, 3, 117, 10, 118), (28, 3, 45, 23, 46), (30, 4, 24, 31, 25), (30, 11, 15, 31, 16)),
    ((30, 7, 116, 7, 117), (28, 21, 45, 7, 46), (30, 1, 23, 37, 24), (30, 19, 15, 26, 16)),
    ((30, 5, 115, 10, 116), (28, 19, 47, 10, 48), (30, 15, 24, 25, 25), (30, 23, 15, 25, 16)),
    ((30, 13, 115, 3, 116), (28, 2, 46, 29, 47), (30, 42, 24, 1, 25), (30, 23, 15, 28, 16)),
    ((30, 17, 115, 0, 0), (28, 10, 46, 23, 47), (30, 10, 24, 35, 25), (30, 19, 15, 35, 16)),
    ((30, 17, 115, 1, 116), (28, 14, 46, 21, 47), (30, 29, 24, 19, 25), (30, 11, 15, 46, 16)),
    ((30, 13, 115, 6, 116), (28, 14, 46, 23, 47), (30, 44, 24, 7, 25), (30, 59, 16, 1, 17)),
    ((30, 12, 121, 7, 122), (28, 12, 47, 26, 48), (30, 39, 24, 14, 25), (30, 22, 15, 41, 16)),
    ((30, 6, 121, 14, 122), (28, 6, 47, 34, 48), (30, 46, 24, 10, 25), (30, 2, 15, 64, 16)),
    ((30, 17, 122, 4, 123), (28, 29, 46, 14, 47), (30, 49, 24, 10, 25), (30, 24, 15, 46, 16)),
    ((30, 4, 122, 18, 123), (28, 13, 46, 32, 47), (30, 48, 24, 14, 25), (30, 42, 15, 32, 16)),
    ((30, 20, 117, 4, 118), (28, 40, 47, 7, 48), (30, 43, 24, 22, 25), (30, 10, 15, 67, 16)),
    ((30, 19, 118, 6, 119), (28, 18, 47, 31, 48), (30, 34, 24, 34, 25), (30, 20, 15, 61, 16)),
)

_ALIGNMENT_COORDS: Tuple[Tuple[int, ...], ...] = (
    (),
    (6, 18), (6, 22), (6, 26), (6, 30), (6, 34),
    (6, 22, 38), (6, 24, 42), (6, 26, 46), (6, 28, 50), (6, 30, 54), (6, 32, 58), (6, 34, 62),
    (6, 26, 46, 66), (6, 26, 48, 70), (6, 26, 50, 74), (6, 30, 54, 78), (6, 30, 56, 82), (6, 30, 58, 86), (6, 34, 62, 90),
    (6, 28, 50, 72, 94), (6, 26, 50, 74, 98), (6, 30, 54, 78, 102), (6, 28, 54, 80, 106), (6, 32, 58, 84, 110), (6, 30, 58, 86, 114), (6, 34, 62, 90, 118),
    (6, 26, 50, 74, 98, 122), (6, 30, 54, 78, 102, 126), (6, 26, 52, 78, 104, 130), (6, 30, 56, 82, 108, 134), (6, 34, 60, 86, 112, 138), (6, 30, 58, 86, 114, 142), (6, 34, 62, 90, 118, 146),
    (6, 30, 54, 78, 102, 126, 150), (6, 24, 50, 76, 102, 128, 154), (6, 28, 54, 80, 106, 132, 158), (6, 32, 58, 84, 110, 136, 162), (6, 26, 54, 82, 110, 138, 166), (6, 30, 58, 86, 114, 142, 170),
)

_ALPHANUM_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_ALPHANUM_MAP: Dict[int, int] = {ord(c): i for i, c in enumerate(_ALPHANUM_CHARS)}
_DIGIT_SET = set(range(ord("0"), ord("9") + 1))

MODE_NUM = 0
MODE_ALNUM = 1
MODE_BYTE = 2

_MODE_INDICATORS = (0b0001, 0b0010, 0b0100)
_CCI_BITS: Tuple[Tuple[int, int, int], ...] = (
    (10, 9, 8),
    (12, 11, 16),
    (14, 13, 16),
)


def _append_eci(bits: List[int], eci: int) -> None:
    require_int("eci", eci, 0, 999999)
    append_bits(bits, 0b0111, 4)
    if eci <= 127:
        append_bits(bits, eci, 8)
    elif eci <= 16383:
        append_bits(bits, 0x8000 | eci, 16)
    else:
        append_bits(bits, 0xC00000 | eci, 24)


def _version_tier(version: int) -> int:
    if version <= 9:
        return 0
    if version <= 26:
        return 1
    return 2


def _encode_segments(data: bytes, tier: int) -> List[Tuple[int, int, int]]:
    n = len(data)
    cci = _CCI_BITS[tier]
    INF = 10**9
    dp: List[List[Tuple[int, int, int]]] = [
        [(INF, -1, 0) for _ in range(6)] for _ in range(n + 1)
    ]

    for i in range(n):
        b = data[i]
        is_num = b in _DIGIT_SET
        is_alnum = b in _ALPHANUM_MAP
        row_i = dp[i]
        row_next = dp[i + 1]

        if i == 0:
            best_prev_cost, best_prev_state = 0, -1
        else:
            best_prev_state = min(range(6), key=lambda s: row_i[s][0])
            best_prev_cost = row_i[best_prev_state][0]

        if is_num:
            c = best_prev_cost + (4 + cci[MODE_NUM]) + 4
            if c < row_next[1][0]:
                row_next[1] = (c, best_prev_state, 1)
        if is_alnum:
            c = best_prev_cost + (4 + cci[MODE_ALNUM]) + 6
            if c < row_next[4][0]:
                row_next[4] = (c, best_prev_state, 1)
        c_byte = best_prev_cost + (4 + cci[MODE_BYTE]) + 8
        if c_byte < row_next[5][0]:
            row_next[5] = (c_byte, best_prev_state, 1)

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
        if row_i[5][0] + 8 < row_next[5][0]:
            row_next[5] = (row_i[5][0] + 8, 5, 0)

    def state_mode(s: int) -> int:
        if s <= 2:
            return MODE_NUM
        if s <= 4:
            return MODE_ALNUM
        return MODE_BYTE

    cur_s = min(range(6), key=lambda s: dp[n][s][0])
    segments: List[Tuple[int, int, int]] = []
    seg_end = n
    for i in range(n, 0, -1):
        _, prev_s, is_new = dp[i][cur_s]
        if is_new:
            segments.append((state_mode(cur_s), i - 1, seg_end))
            seg_end = i - 1
        cur_s = prev_s
    segments.reverse()
    return segments


def _append_segment_bits(bits: List[int], mode: int, cci_w: int, chunk: bytes) -> None:
    append_bits(bits, _MODE_INDICATORS[mode], 4)
    append_bits(bits, len(chunk), cci_w)
    if mode == MODE_NUM:
        i = 0
        n = len(chunk)
        while i + 3 <= n:
            val = (chunk[i] - 48) * 100 + (chunk[i + 1] - 48) * 10 + (chunk[i + 2] - 48)
            append_bits(bits, val, 10)
            i += 3
        if n - i == 2:
            append_bits(bits, (chunk[i] - 48) * 10 + (chunk[i + 1] - 48), 7)
        elif n - i == 1:
            append_bits(bits, chunk[i] - 48, 4)
    elif mode == MODE_ALNUM:
        i = 0
        n = len(chunk)
        while i + 2 <= n:
            val = _ALPHANUM_MAP[chunk[i]] * 45 + _ALPHANUM_MAP[chunk[i + 1]]
            append_bits(bits, val, 11)
            i += 2
        if n - i == 1:
            append_bits(bits, _ALPHANUM_MAP[chunk[i]], 6)
    else:
        for b in chunk:
            append_bits(bits, b, 8)


def _build_data_bits(
    data: bytes,
    tier: int,
    segments: List[Tuple[int, int, int]],
    eci: Optional[int],
    fnc1: bool,
) -> List[int]:
    bits: List[int] = []
    if fnc1:
        append_bits(bits, 0b0101, 4)
    if eci is not None:
        _append_eci(bits, eci)

    cci = _CCI_BITS[tier]
    for mode, start, end in segments:
        chunk = data[start:end]
        count = len(chunk)
        if count >= (1 << cci[mode]):
            max_chunk = (1 << cci[mode]) - 1
            for off in range(0, count, max_chunk):
                _append_segment_bits(bits, mode, cci[mode], chunk[off : off + max_chunk])
        else:
            _append_segment_bits(bits, mode, cci[mode], chunk)
    return bits


def _total_data_cw(version: int, ec_idx: int) -> int:
    _, g1_b, g1_d, g2_b, g2_d = _VERSION_EC_TABLE[version - 1][ec_idx]
    return g1_b * g1_d + g2_b * g2_d


def _choose_version_and_bits(
    data: bytes,
    ec_level: str,
    version: Optional[int],
    eci: Optional[int],
    fnc1: bool,
) -> Tuple[int, List[int]]:
    ec_idx = _EC_LEVEL_ORDER.index(ec_level)
    tier_bits: Dict[int, List[int]] = {}

    versions = [version] if version is not None else range(1, 41)
    for v in versions:
        t = _version_tier(v)
        bits = tier_bits.get(t)
        if bits is None:
            segs = _encode_segments(data, t)
            bits = _build_data_bits(data, t, segs, eci=eci, fnc1=fnc1)
            tier_bits[t] = bits
        cap_bits = _total_data_cw(v, ec_idx) * 8
        if len(bits) <= cap_bits:
            return v, list(bits)

    raise ValueError("Data too large to fit in the requested QR Code configuration")


def _pad_and_interleave(data_bits: List[int], version: int, ec_idx: int) -> List[int]:
    ec_per_blk, g1_b, g1_d, g2_b, g2_d = _VERSION_EC_TABLE[version - 1][ec_idx]
    total_data = g1_b * g1_d + g2_b * g2_d
    cap_bits = total_data * 8

    term = min(4, cap_bits - len(data_bits))
    data_bits.extend([0] * term)
    rem_bits = (8 - (len(data_bits) % 8)) % 8
    data_bits.extend([0] * rem_bits)

    data_bytes = [
        bits_to_int(data_bits[i : i + 8])
        for i in range(0, len(data_bits), 8)
    ]
    pad_toggle = 0
    while len(data_bytes) < total_data:
        data_bytes.append(0xEC if pad_toggle == 0 else 0x11)
        pad_toggle ^= 1

    blocks_data: List[List[int]] = []
    blocks_ecc: List[List[int]] = []
    pos = 0
    for _ in range(g1_b):
        blk = data_bytes[pos : pos + g1_d]
        pos += g1_d
        blocks_data.append(blk)
        blocks_ecc.append(rs_encode(blk, ec_per_blk, 8, _QR_GF_POLY, fcr=0))
    for _ in range(g2_b):
        blk = data_bytes[pos : pos + g2_d]
        pos += g2_d
        blocks_data.append(blk)
        blocks_ecc.append(rs_encode(blk, ec_per_blk, 8, _QR_GF_POLY, fcr=0))

    codewords: List[int] = []
    max_d = max(g1_d, g2_d)
    for col in range(max_d):
        for blk in blocks_data:
            if col < len(blk):
                codewords.append(blk[col])
    for col in range(ec_per_blk):
        for ecc in blocks_ecc:
            codewords.append(ecc[col])

    out_bits: List[int] = []
    for cw in codewords:
        append_bits(out_bits, cw, 8)
    return out_bits


def _bch_format_info(ec_idx: int, mask_id: int) -> int:
    data = (_EC_LEVEL_BITS[_EC_LEVEL_ORDER[ec_idx]] << 3) | mask_id
    rem = data << 10
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= 0x537 << (shift - 10)
    return ((data << 10) | rem) ^ 0x5412


def _bch_version_info(version: int) -> int:
    rem = version << 12
    for shift in range(17, 11, -1):
        if rem & (1 << shift):
            rem ^= 0x1F25 << (shift - 12)
    return (version << 12) | rem


def _build_base_matrix(version: int) -> Tuple[List[List[int]], List[List[bool]]]:
    size = 17 + 4 * version
    grid = [[0] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(y: int, x: int, val: int) -> None:
        grid[y][x] = val
        is_func[y][x] = True

    def draw_finder(top: int, left: int) -> None:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                yy, xx = top + dy, left + dx
                if 0 <= yy < size and 0 <= xx < size:
                    if dy in (-1, 7) or dx in (-1, 7):
                        set_func(yy, xx, 0)
                    else:
                        dist = max(abs(dy - 3), abs(dx - 3))
                        set_func(yy, xx, 0 if dist == 2 else 1)

    draw_finder(0, 0)
    draw_finder(0, size - 7)
    draw_finder(size - 7, 0)

    coords = _ALIGNMENT_COORDS[version - 1]
    for cy in coords:
        for cx in coords:
            if (cy <= 8 and cx <= 8) or (cy <= 8 and cx >= size - 8) or (cy >= size - 8 and cx <= 8):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_func(cy + dy, cx + dx, 0 if max(abs(dy), abs(dx)) == 1 else 1)

    for i in range(8, size - 8):
        val = 1 if (i % 2 == 0) else 0
        set_func(6, i, val)
        set_func(i, 6, val)

    set_func(size - 8, 8, 1)

    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(8):
        is_func[8][size - 1 - i] = True
        is_func[size - 1 - i][8] = True

    if version >= 7:
        ver_bits = _bch_version_info(version)
        for i in range(18):
            bit = (ver_bits >> i) & 1
            a = size - 11 + (i % 3)
            b = i // 3
            set_func(b, a, bit)
            set_func(a, b, bit)

    return grid, is_func


def _write_format_info(grid: List[List[int]], size: int, ec_idx: int, mask_id: int) -> None:
    fmt = _bch_format_info(ec_idx, mask_id)
    for i in range(15):
        bit = (fmt >> (14 - i)) & 1
        if i < 6:
            grid[8][i] = bit
        elif i < 8:
            grid[8][i + 1] = bit
        elif i == 8:
            grid[7][8] = bit
        else:
            grid[14 - i][8] = bit

        if i < 7:
            grid[size - 1 - i][8] = bit
        else:
            grid[8][size - 15 + i] = bit


_MASK_FUNCS: Tuple[Callable[[int, int], bool], ...] = (
    lambda y, x: (y + x) % 2 == 0,
    lambda y, x: y % 2 == 0,
    lambda y, x: x % 3 == 0,
    lambda y, x: (y + x) % 3 == 0,
    lambda y, x: (y // 2 + x // 3) % 2 == 0,
    lambda y, x: (y * x) % 2 + (y * x) % 3 == 0,
    lambda y, x: ((y * x) % 2 + (y * x) % 3) % 2 == 0,
    lambda y, x: ((y + x) % 2 + (y * x) % 3) % 2 == 0,
)


def _penalty_score(grid: List[List[int]]) -> int:
    n = len(grid)
    score = 0

    def eval_line(line: Sequence[int]) -> int:
        s = 0
        run_color = line[0]
        run_len = 1
        for val in line[1:]:
            if val == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    s += 3 + (run_len - 5)
                run_color = val
                run_len = 1
        if run_len >= 5:
            s += 3 + (run_len - 5)

        for i in range(n - 10):
            if (
                line[i] == 1 and line[i + 1] == 0 and line[i + 2] == 1
                and line[i + 3] == 1 and line[i + 4] == 1 and line[i + 5] == 0
                and line[i + 6] == 1 and line[i + 7] == 0 and line[i + 8] == 0
                and line[i + 9] == 0 and line[i + 10] == 0
            ) or (
                line[i] == 0 and line[i + 1] == 0 and line[i + 2] == 0
                and line[i + 3] == 0 and line[i + 4] == 1 and line[i + 5] == 0
                and line[i + 6] == 1 and line[i + 7] == 1 and line[i + 8] == 1
                and line[i + 9] == 0 and line[i + 10] == 1
            ):
                s += 40
        return s

    for y in range(n):
        score += eval_line(grid[y])
    for x in range(n):
        score += eval_line([grid[y][x] for y in range(n)])

    dark = 0
    for y in range(n):
        row = grid[y]
        dark += sum(row)
        if y < n - 1:
            row_next = grid[y + 1]
            for x in range(n - 1):
                c = row[x]
                if c == row[x + 1] == row_next[x] == row_next[x + 1]:
                    score += 3

    dark_pct = (dark * 100) / (n * n)
    prev5 = int(dark_pct // 5) * 5
    next5 = prev5 + 5
    score += min(abs(prev5 - 50) // 5, abs(next5 - 50) // 5) * 10
    return score


def _place_data_bits(
    grid: List[List[int]], is_func: List[List[bool]], data_bits: List[int]
) -> None:
    size = len(grid)
    bit_idx = 0
    num_bits = len(data_bits)
    going_up = True
    x = size - 1
    while x > 0:
        if x == 6:
            x -= 1
        ys = range(size - 1, -1, -1) if going_up else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if not is_func[y][xx]:
                    grid[y][xx] = data_bits[bit_idx] if bit_idx < num_bits else 0
                    bit_idx += 1
        going_up = not going_up
        x -= 2


@dataclass(frozen=True)
class QRSymbol:
    """Generated QR Code matrix and encoding metadata."""

    matrix: List[List[int]]
    size: int
    version: int
    ec_level: str
    mask: int
    data_codewords: int
    total_codewords: int


def encode_qr(
    data: Union[str, bytes],
    ec_level: str = "M",
    version: Optional[int] = None,
    mask: Optional[int] = None,
    eci: Optional[int] = None,
    fnc1: bool = False,
) -> QRSymbol:
    """Encode `data` into a QR Code and return a `QRSymbol`."""
    if not isinstance(ec_level, str) or ec_level.upper() not in _EC_LEVEL_BITS:
        raise ValueError(f"ec_level must be one of L, M, Q, H, got {ec_level!r}")
    ec_norm = ec_level.upper()
    ec_idx = _EC_LEVEL_ORDER.index(ec_norm)

    if version is not None:
        require_int("version", version, 1, 40)
    if mask is not None:
        require_int("mask", mask, 0, 7)
    if eci is not None and eci != -1:
        require_int("eci", eci, 0, 999999)
    if not isinstance(fnc1, bool):
        raise ValueError(f"fnc1 must be a bool, got {fnc1!r}")

    eci_to_use: Optional[int] = None if (eci is None or eci == -1) else eci

    if isinstance(data, str):
        raw = data.encode("utf-8")
    elif isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:
        raise ValueError(f"data must be str or bytes-like, got {type(data).__name__}")

    if len(raw) == 0:
        raise ValueError("Input data must not be empty")
    if len(raw) > _MAX_INPUT_BYTES:
        raise ValueError(
            f"Input length {len(raw)} bytes exceeds maximum QR capacity ({_MAX_INPUT_BYTES} bytes)"
        )

    chosen_ver, data_bits = _choose_version_and_bits(
        raw, ec_level=ec_norm, version=version, eci=eci_to_use, fnc1=fnc1
    )
    interleaved_bits = _pad_and_interleave(data_bits, chosen_ver, ec_idx)

    base_grid, is_func = _build_base_matrix(chosen_ver)
    _place_data_bits(base_grid, is_func, interleaved_bits)
    size = len(base_grid)

    mask_ids = [mask] if mask is not None else list(range(8))
    best_mask = mask_ids[0]
    best_grid: Optional[List[List[int]]] = None
    best_score = 10**12

    for mid in mask_ids:
        mfn = _MASK_FUNCS[mid]
        cand = [
            [
                base_grid[y][x] ^ (1 if (not is_func[y][x] and mfn(y, x)) else 0)
                for x in range(size)
            ]
            for y in range(size)
        ]
        _write_format_info(cand, size, ec_idx, mid)
        if len(mask_ids) == 1:
            best_mask = mid
            best_grid = cand
            break
        score = _penalty_score(cand)
        if score < best_score:
            best_score = score
            best_mask = mid
            best_grid = cand

    assert best_grid is not None
    ec_per_blk, g1_b, g1_d, g2_b, g2_d = _VERSION_EC_TABLE[chosen_ver - 1][ec_idx]
    data_cw = g1_b * g1_d + g2_b * g2_d
    total_cw = data_cw + (g1_b + g2_b) * ec_per_blk

    return QRSymbol(
        matrix=best_grid,
        size=size,
        version=chosen_ver,
        ec_level=ec_norm,
        mask=best_mask,
        data_codewords=data_cw,
        total_codewords=total_cw,
    )


def generate_qr_matrix(
    data: Union[str, bytes],
    ec_level: str = "M",
    version: Optional[int] = None,
    mask: Optional[int] = None,
    eci: Optional[int] = None,
    fnc1: bool = False,
) -> List[List[int]]:
    """Generate a QR Code as a 2D matrix of 0 (light) and 1 (dark)."""
    return encode_qr(
        data, ec_level=ec_level, version=version, mask=mask, eci=eci, fnc1=fnc1
    ).matrix


# ---------------------------------------------------------------------------
# Detection & Decoding
# ---------------------------------------------------------------------------

def _has_finder_7x7(mat: Sequence[Sequence[int]], top: int, left: int) -> bool:
    for dy in range(7):
        for dx in range(7):
            dist = max(abs(dy - 3), abs(dx - 3))
            if mat[top + dy][left + dx] != (0 if dist == 2 else 1):
                return False
    return True


def is_qr_oriented(mat: Sequence[Sequence[int]]) -> bool:
    n = len(mat)
    if n < 21 or (n - 17) % 4 != 0:
        return False
    return (
        _has_finder_7x7(mat, 0, 0)
        and _has_finder_7x7(mat, 0, n - 7)
        and _has_finder_7x7(mat, n - 7, 0)
    )


def decode_qr_oriented(
    mat: Sequence[Sequence[int]],
) -> Tuple[bytes, str, str, int, Optional[int], bool, int]:
    """
    Decode an upright QR matrix (with BCH nearest-match & RS recovery).
    Returns `(data, version_str, ec_level, mask, eci, fnc1, corrected_errors)`.
    """
    size = len(mat)
    version = (size - 17) // 4

    def read_fmt(copy: int) -> int:
        val = 0
        for i in range(15):
            if copy == 1:
                if i < 6:
                    b = mat[8][i]
                elif i < 8:
                    b = mat[8][i + 1]
                elif i == 8:
                    b = mat[7][8]
                else:
                    b = mat[14 - i][8]
            else:
                b = mat[size - 1 - i][8] if i < 7 else mat[8][size - 15 + i]
            val = (val << 1) | b
        return val

    fmt1, fmt2 = read_fmt(1), read_fmt(2)
    best_dist = 16
    best_ec_idx = 0
    best_mask_id = 0
    for f_cand in (fmt1, fmt2):
        for ec_idx in range(4):
            for mid in range(8):
                dist = (f_cand ^ _bch_format_info(ec_idx, mid)).bit_count()
                if dist < best_dist:
                    best_dist = dist
                    best_ec_idx = ec_idx
                    best_mask_id = mid
    if best_dist > 3:
        raise ValueError("QR format information unrecoverable")

    ec_level = _EC_LEVEL_ORDER[best_ec_idx]
    _, is_func = _build_base_matrix(version)
    mfn = _MASK_FUNCS[best_mask_id]

    raw_bits: List[int] = []
    going_up = True
    x = size - 1
    while x > 0:
        if x == 6:
            x -= 1
        ys = range(size - 1, -1, -1) if going_up else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if not is_func[y][xx]:
                    raw_bits.append(mat[y][xx] ^ (1 if mfn(y, xx) else 0))
        going_up = not going_up
        x -= 2

    ec_per_blk, g1_b, g1_d, g2_b, g2_d = _VERSION_EC_TABLE[version - 1][best_ec_idx]
    total_data = g1_b * g1_d + g2_b * g2_d
    total_blocks = g1_b + g2_b
    total_cw = total_data + total_blocks * ec_per_blk
    codewords = [bits_to_int(raw_bits[i * 8 : (i + 1) * 8]) for i in range(total_cw)]

    blocks_data: List[List[int]] = [[] for _ in range(total_blocks)]
    pos = 0
    for col in range(max(g1_d, g2_d)):
        for bi in range(total_blocks):
            blk_len = g1_d if bi < g1_b else g2_d
            if col < blk_len:
                blocks_data[bi].append(codewords[pos])
                pos += 1
    blocks_ecc: List[List[int]] = [[] for _ in range(total_blocks)]
    for _ in range(ec_per_blk):
        for bi in range(total_blocks):
            blocks_ecc[bi].append(codewords[pos])
            pos += 1

    corrected_errs = 0
    stream_bytes: List[int] = []
    for d_blk, e_blk in zip(blocks_data, blocks_ecc):
        fixed, errs = rs_correct(d_blk + e_blk, ec_per_blk, 8, _QR_GF_POLY, fcr=0)
        corrected_errs += errs
        stream_bytes.extend(fixed[: len(d_blk)])

    bit_stream: List[int] = []
    for b in stream_bytes:
        for s in range(7, -1, -1):
            bit_stream.append((b >> s) & 1)

    cci = _CCI_BITS[_version_tier(version)]
    out = bytearray()
    eci_found: Optional[int] = None
    fnc1_found = False
    p = 0

    def read(w: int) -> int:
        nonlocal p
        if p + w > len(bit_stream):
            raise ValueError("Truncated QR bitstream")
        v = bits_to_int(bit_stream[p : p + w])
        p += w
        return v

    while p + 4 <= len(bit_stream):
        mode = read(4)
        if mode == 0b0000:
            break
        elif mode == 0b0101:
            fnc1_found = True
        elif mode == 0b0111:
            b1 = read(8)
            if (b1 & 0x80) == 0:
                eci_found = b1
            elif (b1 & 0xC0) == 0x80:
                eci_found = ((b1 & 0x3F) << 8) | read(8)
            else:
                eci_found = ((b1 & 0x1F) << 16) | read(16)
        elif mode == 0b0001:
            cnt = read(cci[0])
            while cnt >= 3:
                out.extend(f"{read(10):03d}".encode("ascii"))
                cnt -= 3
            if cnt == 2:
                out.extend(f"{read(7):02d}".encode("ascii"))
            elif cnt == 1:
                out.extend(f"{read(4):01d}".encode("ascii"))
        elif mode == 0b0010:
            cnt = read(cci[1])
            while cnt >= 2:
                val = read(11)
                out.append(ord(_ALPHANUM_CHARS[val // 45]))
                out.append(ord(_ALPHANUM_CHARS[val % 45]))
                cnt -= 2
            if cnt == 1:
                out.append(ord(_ALPHANUM_CHARS[read(6)]))
        elif mode == 0b0100:
            cnt = read(cci[2])
            for _ in range(cnt):
                out.append(read(8))
        else:
            raise ValueError(f"Unsupported QR mode indicator: {mode:#06b}")

    return bytes(out), f"v{version}", ec_level, best_mask_id, eci_found, fnc1_found, corrected_errs

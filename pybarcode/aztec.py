"""ISO/IEC 24778 Aztec Code encoder and decoder."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Sequence, Tuple, Union

from .gf import rs_correct, rs_encode
from .io_utils import append_bits, bits_to_int, require_int

_MAX_INPUT_BYTES = 8192

_GF_POLY: Dict[int, int] = {
    4: 0x13,    # x^4 + x + 1
    6: 0x43,    # x^6 + x + 1
    8: 0x12D,   # x^8 + x^5 + x^3 + x^2 + 1
    10: 0x409,  # x^10 + x^3 + 1
    12: 0x1069, # x^12 + x^6 + x^5 + x^3 + 1
}

MODE_UPPER = 0
MODE_LOWER = 1
MODE_MIXED = 2
MODE_PUNCT = 3
MODE_DIGIT = 4

_MODE_BITS = {
    MODE_UPPER: 5,
    MODE_LOWER: 5,
    MODE_MIXED: 5,
    MODE_PUNCT: 5,
    MODE_DIGIT: 4,
}

_UPPER_CHARS = " " + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_UPPER_TABLE = {ord(c): i for i, c in enumerate(_UPPER_CHARS, start=1)}

_LOWER_CHARS = " " + "abcdefghijklmnopqrstuvwxyz"
_LOWER_TABLE = {ord(c): i for i, c in enumerate(_LOWER_CHARS, start=1)}

_MIXED_CHARS = (
    " \x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\x0c\r"
    "\x1b\x1c\x1d\x1e\x1f@\\^_`|~\x7f"
)
_MIXED_TABLE = {ord(c): i for i, c in enumerate(_MIXED_CHARS, start=1)}

_PUNCT_CHARS = "\r\r\r\r\r!\"#$%&'()*+,-./:;<=>?[]{}"
_PUNCT_TABLE: Dict[int, int] = {ord("\r"): 1}
for _i, _c in enumerate(_PUNCT_CHARS, start=1):
    if _i >= 6:
        _PUNCT_TABLE[ord(_c)] = _i

_PUNCT_SINGLE = {1: "\r"}
for _i, _c in enumerate("!\"#$%&'()*+,-./:;<=>?[]{}", start=6):
    _PUNCT_SINGLE[_i] = _c

_PUNCT_2CHAR: Dict[bytes, int] = {
    b"\r\n": 2,
    b". ": 3,
    b", ": 4,
    b": ": 5,
}
_PUNCT_2CHAR_REV = {v: k for k, v in _PUNCT_2CHAR.items()}

_DIGIT_CHARS = " 0123456789,."
_DIGIT_TABLE: Dict[int, int] = {ord(" "): 1, ord(","): 12, ord("."): 13}
for _i, _c in enumerate("0123456789", start=2):
    _DIGIT_TABLE[ord(_c)] = _i

_CHAR_TABLES = (
    _UPPER_TABLE,
    _LOWER_TABLE,
    _MIXED_TABLE,
    _PUNCT_TABLE,
    _DIGIT_TABLE,
)

_LATCH_TABLE: Dict[Tuple[int, int], List[Tuple[int, int]]] = {
    (MODE_UPPER, MODE_LOWER): [(28, 5)],
    (MODE_UPPER, MODE_MIXED): [(29, 5)],
    (MODE_UPPER, MODE_DIGIT): [(30, 5)],
    (MODE_UPPER, MODE_PUNCT): [(29, 5), (30, 5)],

    (MODE_LOWER, MODE_UPPER): [(30, 5), (14, 4)],
    (MODE_LOWER, MODE_MIXED): [(29, 5)],
    (MODE_LOWER, MODE_DIGIT): [(30, 5)],
    (MODE_LOWER, MODE_PUNCT): [(29, 5), (30, 5)],

    (MODE_MIXED, MODE_UPPER): [(29, 5)],
    (MODE_MIXED, MODE_LOWER): [(28, 5)],
    (MODE_MIXED, MODE_PUNCT): [(30, 5)],
    (MODE_MIXED, MODE_DIGIT): [(29, 5), (30, 5)],

    (MODE_PUNCT, MODE_UPPER): [(31, 5)],
    (MODE_PUNCT, MODE_LOWER): [(31, 5), (28, 5)],
    (MODE_PUNCT, MODE_MIXED): [(31, 5), (29, 5)],
    (MODE_PUNCT, MODE_DIGIT): [(31, 5), (30, 5)],

    (MODE_DIGIT, MODE_UPPER): [(14, 4)],
    (MODE_DIGIT, MODE_LOWER): [(14, 4), (28, 5)],
    (MODE_DIGIT, MODE_MIXED): [(14, 4), (29, 5)],
    (MODE_DIGIT, MODE_PUNCT): [(14, 4), (29, 5), (30, 5)],
}

_LATCH_EDGES: Tuple[Tuple[Tuple[int, int], ...], ...] = tuple(
    tuple(
        (m2, sum(w for _, w in _LATCH_TABLE[(m1, m2)]))
        for m2 in range(5)
        if m2 != m1
    )
    for m1 in range(5)
)

_SHIFT_TABLE: Dict[Tuple[int, int], Tuple[int, int]] = {
    (MODE_UPPER, MODE_PUNCT): (0, 5),
    (MODE_LOWER, MODE_PUNCT): (0, 5),
    (MODE_LOWER, MODE_UPPER): (28, 5),
    (MODE_MIXED, MODE_PUNCT): (0, 5),
    (MODE_DIGIT, MODE_PUNCT): (0, 4),
    (MODE_DIGIT, MODE_UPPER): (15, 4),
}

_SHIFTS_BY_MODE: Tuple[Tuple[Tuple[int, int, int], ...], ...] = tuple(
    tuple(
        (sm_to, scode, sw)
        for (sm_from, sm_to), (scode, sw) in _SHIFT_TABLE.items()
        if sm_from == m
    )
    for m in range(5)
)


def _append_fnc1(bits: List[int]) -> None:
    append_bits(bits, 0, 5)
    append_bits(bits, 0, 5)
    append_bits(bits, 0, 3)


def _append_eci(bits: List[int], eci: int) -> None:
    require_int("eci", eci, 0, 999999)
    digits = str(eci)
    append_bits(bits, 0, 5)
    append_bits(bits, 0, 5)
    append_bits(bits, len(digits), 3)
    for ch in digits:
        append_bits(bits, _DIGIT_TABLE[ord(ch)], 4)


def _encode_binary_run(bits: List[int], data: bytes) -> None:
    n = len(data)
    append_bits(bits, 31, 5)
    if n <= 31:
        append_bits(bits, n, 5)
    else:
        append_bits(bits, 0, 5)
        append_bits(bits, n - 31, 11)
    for b in data:
        append_bits(bits, b, 8)


def encode_data(
    data: bytes,
    eci: Optional[int] = None,
    fnc1: bool = False,
) -> List[int]:
    """Encode raw bytes into an optimal Aztec bitstream via dynamic programming."""
    n = len(data)
    if n > _MAX_INPUT_BYTES:
        raise ValueError(
            f"Input length {n} bytes exceeds maximum Aztec capacity ({_MAX_INPUT_BYTES} bytes)"
        )

    prefix_bits: List[int] = []
    if fnc1:
        _append_fnc1(prefix_bits)
    if eci is not None:
        _append_eci(prefix_bits, eci)
    if n == 0:
        return prefix_bits

    INF = 10**9
    dp: List[List[Tuple[int, int, int, tuple, int]]] = [
        [(INF, -1, -1, (), 0) for _ in range(8)] for _ in range(n + 1)
    ]
    dp[0][MODE_UPPER] = (0, -1, -1, (), 0)

    for i in range(n + 1):
        row_i = dp[i]

        for ret_m in (MODE_UPPER, MODE_LOWER, MODE_MIXED):
            b_state = 5 + ret_m
            b_cost = row_i[b_state][0]
            if b_cost < row_i[ret_m][0]:
                row_i[ret_m] = (b_cost, i, b_state, ("bin_end",), 0)

        base_costs = [row_i[m][0] for m in range(5)]
        for m1 in range(5):
            cost1 = base_costs[m1]
            if cost1 >= INF:
                continue
            for m2, latch_cost in _LATCH_EDGES[m1]:
                cand = cost1 + latch_cost
                if cand < row_i[m2][0]:
                    row_i[m2] = (cand, i, m1, ("latch", m1, m2), 0)

        if i == n:
            break

        b = data[i]
        pair = data[i : i + 2] if i + 1 < n else b""
        row_next = dp[i + 1]
        row_next2 = dp[i + 2] if i + 2 <= n else None

        for m in range(5):
            cost = row_i[m][0]
            if cost >= INF:
                continue

            code = _CHAR_TABLES[m].get(b)
            if code is not None:
                w = 4 if m == MODE_DIGIT else 5
                cand = cost + w
                if cand < row_next[m][0]:
                    row_next[m] = (cand, i, m, ("char", code, w), 0)

            if m == MODE_PUNCT and row_next2 is not None:
                code2 = _PUNCT_2CHAR.get(pair)
                if code2 is not None and cost + 5 < row_next2[m][0]:
                    row_next2[m] = (cost + 5, i, m, ("char", code2, 5), 0)

            for sm_to, scode, sw in _SHIFTS_BY_MODE[m]:
                tcode = _CHAR_TABLES[sm_to].get(b)
                if tcode is not None:
                    tw = _MODE_BITS[sm_to]
                    cand = cost + sw + tw
                    if cand < row_next[m][0]:
                        row_next[m] = (cand, i, m, ("shift", scode, sw, tcode, tw), 0)
                if sm_to == MODE_PUNCT and row_next2 is not None:
                    tcode2 = _PUNCT_2CHAR.get(pair)
                    if tcode2 is not None and cost + sw + 5 < row_next2[m][0]:
                        row_next2[m] = (cost + sw + 5, i, m, ("shift", scode, sw, tcode2, 5), 0)

            if m <= MODE_MIXED:
                b_state = 5 + m
                new_cost = cost + 18
                if new_cost < row_next[b_state][0]:
                    row_next[b_state] = (new_cost, i, m, ("bin_byte",), 1)

        for ret_m in (MODE_UPPER, MODE_LOWER, MODE_MIXED):
            b_state = 5 + ret_m
            cost, _, _, _, run_len = row_i[b_state]
            if cost >= INF:
                continue
            if run_len == 2078:
                extra_header, next_len = 10, 1
            elif run_len == 31:
                extra_header, next_len = 11, 32
            else:
                extra_header, next_len = 0, run_len + 1
            new_cost = cost + extra_header + 8
            if new_cost < row_next[b_state][0]:
                row_next[b_state] = (new_cost, i, b_state, ("bin_byte",), next_len)

    best_s = min(range(5), key=lambda s: dp[n][s][0])

    actions: List[tuple] = []
    cur_i, cur_s = n, best_s
    while cur_i > 0 or cur_s != MODE_UPPER:
        _, prev_i, prev_s, act, _ = dp[cur_i][cur_s]
        actions.append(act)
        cur_i, cur_s = prev_i, prev_s
    actions.reverse()

    bits: List[int] = list(prefix_bits)
    cur_mode = MODE_UPPER
    idx = 0
    k = 0
    num_actions = len(actions)
    while k < num_actions:
        act = actions[k]
        kind = act[0]
        if kind == "latch":
            _, m1, m2 = act
            for code, w in _LATCH_TABLE[(m1, m2)]:
                append_bits(bits, code, w)
            cur_mode = m2
            k += 1
        elif kind == "char":
            _, code, w = act
            append_bits(bits, code, w)
            idx += 2 if (cur_mode == MODE_PUNCT and code in (2, 3, 4, 5)) else 1
            k += 1
        elif kind == "shift":
            _, scode, sw, tcode, tw = act
            append_bits(bits, scode, sw)
            append_bits(bits, tcode, tw)
            idx += 2 if (tw == 5 and tcode in (2, 3, 4, 5)) else 1
            k += 1
        elif kind == "bin_byte":
            run_len = 0
            while k < num_actions and actions[k][0] == "bin_byte":
                run_len += 1
                k += 1
            offset = 0
            while offset < run_len:
                chunk = min(2078, run_len - offset)
                _encode_binary_run(bits, data[idx + offset : idx + offset + chunk])
                offset += chunk
            idx += run_len
        elif kind == "bin_end":
            k += 1
        else:
            raise RuntimeError(f"Unknown action: {act}")

    return bits


def _word_size(layers: int) -> int:
    if layers <= 2:
        return 6
    if layers <= 8:
        return 8
    if layers <= 22:
        return 10
    return 12


def _total_bits(layers: int, compact: bool) -> int:
    return ((88 if compact else 112) + 16 * layers) * layers


def _stuff_bits(bits: List[int], word_size: int) -> List[int]:
    n = len(bits)
    words: List[int] = []
    mask = (1 << word_size) - 1
    top_mask = (1 << (word_size - 1)) - 1
    i = 0
    while i < n:
        word = 0
        for _ in range(word_size - 1):
            bit = bits[i] if i < n else 1
            word = (word << 1) | bit
            i += 1
        if word == 0:
            words.append(1)
        elif word == top_mask:
            words.append(mask - 1)
        else:
            bit = bits[i] if i < n else 1
            i += 1
            words.append((word << 1) | bit)
    return words


def _choose_symbol(
    bits: List[int],
    ec_percent: int = 23,
    compact: Optional[bool] = None,
    layers: Optional[int] = None,
) -> Tuple[bool, int, int, List[int]]:
    require_int("ec_percent", ec_percent, 0, 99)
    if compact is not None and not isinstance(compact, bool):
        raise ValueError(f"compact must be bool or None, got {compact!r}")

    if layers is not None:
        max_layers = 4 if compact is True else 32
        require_int("layers", layers, 1, max_layers)

    candidates: List[Tuple[bool, int]] = []
    if compact is None or compact is True:
        layer_range = [layers] if (layers is not None and layers <= 4) else range(1, 5)
        for l in layer_range:
            if layers is None or l == layers:
                candidates.append((True, l))
    if compact is None or compact is False:
        layer_range = [layers] if layers is not None else range(1, 33)
        for l in layer_range:
            candidates.append((False, l))

    candidates.sort(key=lambda cl: _total_bits(cl[1], cl[0]))

    stuffed_cache: Dict[int, List[int]] = {}
    for is_compact, l in candidates:
        ws = _word_size(l)
        stuffed = stuffed_cache.get(ws)
        if stuffed is None:
            stuffed = _stuff_bits(bits, ws)
            stuffed_cache[ws] = stuffed

        max_data_words = 64 if is_compact else 2048
        if len(stuffed) > max_data_words:
            continue

        total_words = _total_bits(l, is_compact) // ws
        min_ecc = max(3, math.ceil(total_words * ec_percent / 100))
        if len(stuffed) + min_ecc <= total_words:
            return is_compact, l, ws, stuffed

    raise ValueError("Data too large to fit in the requested Aztec symbol configuration")


@dataclass(frozen=True)
class AztecSymbol:
    """Generated Aztec barcode matrix and encoding metadata."""

    matrix: List[List[int]]
    size: int
    compact: bool
    layers: int
    word_size: int
    data_codewords: int
    total_codewords: int
    ec_percent_actual: float


def _build_mode_message(compact: bool, layers: int, data_words: int) -> List[int]:
    if data_words < 1:
        raise ValueError("data_words must be >= 1")
    bits: List[int] = []
    if compact:
        if not (1 <= layers <= 4 and 1 <= data_words <= 64):
            raise ValueError(f"Invalid compact mode params: layers={layers}, data_words={data_words}")
        append_bits(bits, layers - 1, 2)
        append_bits(bits, data_words - 1, 6)
        nibbles = [
            (bits[0] << 3) | (bits[1] << 2) | (bits[2] << 1) | bits[3],
            (bits[4] << 3) | (bits[5] << 2) | (bits[6] << 1) | bits[7],
        ]
        ecc = rs_encode(nibbles, 5, 4, _GF_POLY[4], fcr=1)
        out: List[int] = []
        for nib in nibbles + ecc:
            append_bits(out, nib, 4)
        return out
    else:
        if not (1 <= layers <= 32 and 1 <= data_words <= 2048):
            raise ValueError(f"Invalid full mode params: layers={layers}, data_words={data_words}")
        append_bits(bits, layers - 1, 5)
        append_bits(bits, data_words - 1, 11)
        nibbles = [
            (bits[i] << 3) | (bits[i + 1] << 2) | (bits[i + 2] << 1) | bits[i + 3]
            for i in range(0, 16, 4)
        ]
        ecc = rs_encode(nibbles, 6, 4, _GF_POLY[4], fcr=1)
        out = []
        for nib in nibbles + ecc:
            append_bits(out, nib, 4)
        return out


def _draw_bullseye_and_mode(
    grid: List[List[int]], center: int, compact: bool, mode_bits: List[int]
) -> None:
    core_radius = 5 if compact else 7

    for r in range(core_radius):
        color = 1 if (r % 2 == 0) else 0
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if abs(dy) == r or abs(dx) == r:
                    grid[center + dy][center + dx] = color

    grid[center - core_radius][center - core_radius] = 1
    grid[center - core_radius][center - core_radius + 1] = 1
    grid[center - core_radius + 1][center - core_radius] = 1

    grid[center - core_radius][center + core_radius] = 1
    grid[center - core_radius + 1][center + core_radius] = 1

    grid[center + core_radius - 1][center + core_radius] = 1

    if compact:
        for i in range(7):
            offset = -3 + i
            grid[center - 5][center + offset] = mode_bits[i]
            grid[center + offset][center + 5] = mode_bits[7 + i]
            grid[center + 5][center - offset] = mode_bits[14 + i]
            grid[center - offset][center - 5] = mode_bits[21 + i]
    else:
        for i in range(10):
            offset = -5 + i + (1 if i >= 5 else 0)
            grid[center - 7][center + offset] = mode_bits[i]
            grid[center + offset][center + 7] = mode_bits[10 + i]
            grid[center + 7][center - offset] = mode_bits[20 + i]
            grid[center - offset][center - 7] = mode_bits[30 + i]


def encode_aztec(
    data: Union[str, bytes],
    ec_percent: int = 23,
    compact: Optional[bool] = None,
    layers: Optional[int] = None,
    eci: Optional[int] = None,
    fnc1: bool = False,
) -> AztecSymbol:
    """Encode `data` into an Aztec barcode and return an `AztecSymbol`."""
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

    bits = encode_data(raw, eci=eci_to_use, fnc1=fnc1)
    is_compact, chosen_layers, ws, data_words = _choose_symbol(
        bits, ec_percent=ec_percent, compact=compact, layers=layers
    )

    total_bits = _total_bits(chosen_layers, is_compact)
    total_words = total_bits // ws
    ecc_count = total_words - len(data_words)
    ecc_words = rs_encode(data_words, ecc_count, ws, _GF_POLY[ws], fcr=1)
    all_words = data_words + ecc_words

    msg_bits: List[int] = []
    for w in all_words:
        append_bits(msg_bits, w, ws)

    pad_bits = total_bits - len(msg_bits)
    if pad_bits > 0:
        msg_bits = [0] * pad_bits + msg_bits

    if is_compact:
        base_size = 11 + 4 * chosen_layers
        size = base_size
        alignment_map = list(range(size))
    else:
        half_non_ref = 7 + 2 * chosen_layers
        ref_per_side = (half_non_ref - 1) // 15
        size = 1 + 2 * (half_non_ref + ref_per_side)
        center = size // 2
        alignment_map = [x for x in range(size) if abs(x - center) % 16 != 0]
        base_size = len(alignment_map)

    grid = [[0] * size for _ in range(size)]
    center = size // 2

    if not is_compact:
        for i in range(size):
            if abs(i - center) % 16 == 0:
                for j in range(size):
                    val = 1 if ((j - center) % 2 == 0) else 0
                    grid[i][j] = val
                    grid[j][i] = val

    mode_bits = _build_mode_message(is_compact, chosen_layers, len(data_words))
    _draw_bullseye_and_mode(grid, center, is_compact, mode_bits)

    row_offset = 0
    for i in range(chosen_layers):
        row_size = (chosen_layers - i) * 4 + (9 if is_compact else 12)
        for j in range(row_size):
            column_offset = j * 2
            for k in range(2):
                grid[alignment_map[i * 2 + j]][alignment_map[i * 2 + k]] = msg_bits[
                    row_offset + column_offset + k
                ]
                grid[alignment_map[base_size - 1 - i * 2 - k]][
                    alignment_map[i * 2 + j]
                ] = msg_bits[row_offset + 2 * row_size + column_offset + k]
                grid[alignment_map[base_size - 1 - i * 2 - j]][
                    alignment_map[base_size - 1 - i * 2 - k]
                ] = msg_bits[row_offset + 4 * row_size + column_offset + k]
                grid[alignment_map[i * 2 + k]][
                    alignment_map[base_size - 1 - i * 2 - j]
                ] = msg_bits[row_offset + 6 * row_size + column_offset + k]
        row_offset += row_size * 8

    return AztecSymbol(
        matrix=grid,
        size=size,
        compact=is_compact,
        layers=chosen_layers,
        word_size=ws,
        data_codewords=len(data_words),
        total_codewords=total_words,
        ec_percent_actual=round(100.0 * ecc_count / total_words, 2),
    )


def generate_aztec_matrix(
    data: Union[str, bytes],
    ec_percent: int = 23,
    compact: Optional[bool] = None,
    layers: Optional[int] = None,
    eci: Optional[int] = None,
    fnc1: bool = False,
) -> List[List[int]]:
    """Generate an Aztec barcode as a 2D matrix of 0 (light) and 1 (dark)."""
    return encode_aztec(
        data, ec_percent=ec_percent, compact=compact, layers=layers, eci=eci, fnc1=fnc1
    ).matrix


# ---------------------------------------------------------------------------
# Detection & Decoding
# ---------------------------------------------------------------------------

def detect_aztec(mat: List[List[int]]) -> Optional[bool]:
    """Return True (compact), False (full), or None if `mat` is not an Aztec symbol."""
    n = len(mat)
    if n < 15 or n % 2 == 0:
        return None
    c = n // 2
    for r in range(5):
        exp = 1 if (r % 2 == 0) else 0
        for d in range(-r, r + 1):
            if (
                mat[c - r][c + d] != exp
                or mat[c + r][c + d] != exp
                or mat[c + d][c - r] != exp
                or mat[c + d][c + r] != exp
            ):
                return None

    if n >= 19 and all(
        mat[c - 6][c + d] == 1
        and mat[c + 6][c + d] == 1
        and mat[c + d][c - 6] == 1
        and mat[c + d][c + 6] == 1
        and mat[c - 5][c + d] == 0
        and mat[c + 5][c + d] == 0
        for d in range(-5, 6)
    ):
        return False
    return True


def _rotate_cw(mat: List[List[int]]) -> List[List[int]]:
    n = len(mat)
    return [[mat[n - 1 - c][r] for c in range(n)] for r in range(n)]


def _orientation_score(mat: List[List[int]], core_r: int) -> int:
    c = len(mat) // 2
    score = 0
    score += mat[c - core_r][c - core_r] + mat[c - core_r][c - core_r + 1] + mat[c - core_r + 1][c - core_r]
    score += mat[c - core_r][c + core_r] + mat[c - core_r + 1][c + core_r]
    score += mat[c + core_r - 1][c + core_r]
    score += (1 - mat[c + core_r][c + core_r]) + (1 - mat[c + core_r][c - core_r])
    return score


def decode_aztec_matrix(
    mat: Sequence[Sequence[int]], is_compact: Optional[bool] = None
) -> Tuple[bytes, str, str, Optional[int], bool, int]:
    """
    Decode an Aztec matrix (with 90-degree orientation detection & RS recovery).
    Returns `(data, version, ec_level, eci, fnc1, corrected_errors)`.
    """
    grid = [list(r) for r in mat]
    if is_compact is None:
        is_compact = detect_aztec(grid)
        if is_compact is None:
            raise ValueError("Not a valid Aztec matrix")

    core_r = 5 if is_compact else 7
    best_mat = grid
    best_score = -1
    cur = grid
    for _ in range(4):
        sc = _orientation_score(cur, core_r)
        if sc > best_score:
            best_score = sc
            best_mat = cur
        cur = _rotate_cw(cur)
    grid = best_mat

    size = len(grid)
    center = size // 2

    mode_bits: List[int] = []
    if is_compact:
        for i in range(7):
            mode_bits.append(grid[center - 5][center - 3 + i])
        for i in range(7):
            mode_bits.append(grid[center - 3 + i][center + 5])
        for i in range(7):
            mode_bits.append(grid[center + 5][center + 3 - i])
        for i in range(7):
            mode_bits.append(grid[center + 3 - i][center - 5])
        nibbles = [bits_to_int(mode_bits[i * 4 : (i + 1) * 4]) for i in range(7)]
        fixed_nib, mode_errs = rs_correct(nibbles, 5, 4, _GF_POLY[4], fcr=1)
        m_bits = [(n >> s) & 1 for n in fixed_nib[:2] for s in range(3, -1, -1)]
        layers = bits_to_int(m_bits[0:2]) + 1
        data_cw_count = bits_to_int(m_bits[2:8]) + 1
    else:
        offsets = [-5, -4, -3, -2, -1, 1, 2, 3, 4, 5]
        for off in offsets:
            mode_bits.append(grid[center - 7][center + off])
        for off in offsets:
            mode_bits.append(grid[center + off][center + 7])
        for off in offsets:
            mode_bits.append(grid[center + 7][center - off])
        for off in offsets:
            mode_bits.append(grid[center - off][center - 7])
        nibbles = [bits_to_int(mode_bits[i * 4 : (i + 1) * 4]) for i in range(10)]
        fixed_nib, mode_errs = rs_correct(nibbles, 6, 4, _GF_POLY[4], fcr=1)
        m_bits = [(n >> s) & 1 for n in fixed_nib[:4] for s in range(3, -1, -1)]
        layers = bits_to_int(m_bits[0:5]) + 1
        data_cw_count = bits_to_int(m_bits[5:16]) + 1

    if is_compact:
        alignment_map = list(range(size))
    else:
        alignment_map = [x for x in range(size) if abs(x - center) % 16 != 0]
    base_size = len(alignment_map)

    total_bits = _total_bits(layers, is_compact)
    msg_bits = [0] * total_bits
    row_offset = 0
    for i in range(layers):
        row_size = (layers - i) * 4 + (9 if is_compact else 12)
        for j in range(row_size):
            col_off = j * 2
            for k in range(2):
                msg_bits[row_offset + col_off + k] = grid[alignment_map[i * 2 + j]][
                    alignment_map[i * 2 + k]
                ]
                msg_bits[row_offset + 2 * row_size + col_off + k] = grid[
                    alignment_map[base_size - 1 - i * 2 - k]
                ][alignment_map[i * 2 + j]]
                msg_bits[row_offset + 4 * row_size + col_off + k] = grid[
                    alignment_map[base_size - 1 - i * 2 - j]
                ][alignment_map[base_size - 1 - i * 2 - k]]
                msg_bits[row_offset + 6 * row_size + col_off + k] = grid[
                    alignment_map[i * 2 + k]
                ][alignment_map[base_size - 1 - i * 2 - j]]
        row_offset += row_size * 8

    ws = _word_size(layers)
    total_words = total_bits // ws
    pad_bits = total_bits - total_words * ws
    all_words = [
        bits_to_int(msg_bits[pad_bits + i * ws : pad_bits + (i + 1) * ws])
        for i in range(total_words)
    ]
    fixed_words, data_errs = rs_correct(
        all_words, total_words - data_cw_count, ws, _GF_POLY[ws], fcr=1
    )

    data_words = fixed_words[:data_cw_count]
    mask = (1 << ws) - 1
    unstuffed: List[int] = []
    for w in data_words:
        if w == 0 or w == mask:
            continue
        top = w >> 1
        if top == 0 or top == (mask >> 1):
            for shift in range(ws - 1, 0, -1):
                unstuffed.append((w >> shift) & 1)
        else:
            for shift in range(ws - 1, -1, -1):
                unstuffed.append((w >> shift) & 1)

    out = bytearray()
    eci_found: Optional[int] = None
    fnc1_found = False
    mode = "U"
    shift_back: Optional[str] = None
    pos = 0

    def read_int(width: int) -> int:
        nonlocal pos
        v = bits_to_int(unstuffed[pos : pos + width])
        pos += width
        return v

    def read_binary_run() -> bool:
        nonlocal mode, shift_back
        if pos + 5 > len(unstuffed):
            return False
        n = read_int(5)
        if n == 0:
            if pos + 11 > len(unstuffed):
                return False
            n = read_int(11) + 31
        if pos + n * 8 > len(unstuffed):
            return False
        for _ in range(n):
            out.append(read_int(8))
        mode = shift_back or mode
        shift_back = None
        return True

    while pos < len(unstuffed):
        w = 4 if mode == "D" else 5
        if pos + w > len(unstuffed):
            break
        code = read_int(w)
        if mode == "U":
            if code == 0:
                shift_back, mode = mode, "P"
            elif 1 <= code <= 27:
                out.append(ord(_UPPER_CHARS[code - 1]))
                mode = shift_back or mode
                shift_back = None
            elif code == 28:
                mode = "L"
                shift_back = None
            elif code == 29:
                mode = "M"
                shift_back = None
            elif code == 30:
                mode = "D"
                shift_back = None
            elif code == 31:
                if not read_binary_run():
                    break
        elif mode == "L":
            if code == 0:
                shift_back, mode = mode, "P"
            elif 1 <= code <= 27:
                out.append(ord(_LOWER_CHARS[code - 1]))
                mode = shift_back or mode
                shift_back = None
            elif code == 28:
                shift_back, mode = mode, "U"
            elif code == 29:
                mode = "M"
                shift_back = None
            elif code == 30:
                mode = "D"
                shift_back = None
            elif code == 31:
                if not read_binary_run():
                    break
        elif mode == "M":
            if code == 0:
                shift_back, mode = mode, "P"
            elif 1 <= code <= 27:
                out.append(ord(_MIXED_CHARS[code - 1]))
                mode = shift_back or mode
                shift_back = None
            elif code == 28:
                mode = "L"
                shift_back = None
            elif code == 29:
                mode = "U"
                shift_back = None
            elif code == 30:
                mode = "P"
                shift_back = None
            elif code == 31:
                if not read_binary_run():
                    break
        elif mode == "P":
            if code == 0:
                if pos + 3 > len(unstuffed):
                    break
                flg_n = read_int(3)
                if flg_n == 0:
                    fnc1_found = True
                elif 1 <= flg_n <= 6:
                    if pos + flg_n * 4 > len(unstuffed):
                        break
                    digits = "".join(_DIGIT_CHARS[read_int(4) - 1] for _ in range(flg_n))
                    eci_found = int(digits)
                mode = shift_back or mode
                shift_back = None
            elif code in _PUNCT_SINGLE:
                out.extend(_PUNCT_SINGLE[code].encode("ascii"))
                mode = shift_back or mode
                shift_back = None
            elif code in _PUNCT_2CHAR_REV:
                out.extend(_PUNCT_2CHAR_REV[code])
                mode = shift_back or mode
                shift_back = None
            elif code == 31:
                mode = "U"
                shift_back = None
            else:
                raise ValueError(f"Unexpected Aztec PUNCT code {code}")
        elif mode == "D":
            if code == 0:
                shift_back, mode = mode, "P"
            elif 1 <= code <= 13:
                out.append(ord(_DIGIT_CHARS[code - 1]))
                mode = shift_back or mode
                shift_back = None
            elif code == 14:
                mode = "U"
                shift_back = None
            elif code == 15:
                shift_back, mode = mode, "U"

    ecc_pct = round(100.0 * (total_words - data_cw_count) / total_words, 1)
    family = "compact" if is_compact else "full"
    return (
        bytes(out),
        f"{family}-{layers}",
        f"{ecc_pct}%",
        eci_found,
        fnc1_found,
        mode_errs + data_errs,
    )

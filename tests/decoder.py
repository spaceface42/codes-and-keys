"""Independent pure-Python ISO/IEC 24778 Aztec matrix decoder for test verification."""

from __future__ import annotations

import os
import sys
from typing import List, Optional, Tuple

_NEW_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _NEW_DIR not in sys.path:
    sys.path.insert(0, _NEW_DIR)

import aztec  # noqa: E402
from pybarcode.aztec import _GF_POLY, _total_bits, _word_size  # noqa: E402
from pybarcode.gf import get_gf  # noqa: E402

_UPPER = " " + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LOWER = " " + "abcdefghijklmnopqrstuvwxyz"
_MIXED = (
    " \x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\x0c\r"
    "\x1b\x1c\x1d\x1e\x1f@\\^_`|~\x7f"
)
_PUNCT_SINGLE = {1: "\r"}
for _idx, _ch in enumerate("!\"#$%&'()*+,-./:;<=>?[]{}", start=6):
    _PUNCT_SINGLE[_idx] = _ch
_PUNCT_2 = {2: "\r\n", 3: ". ", 4: ", ", 5: ": "}
_DIGIT = " 0123456789,."


def bits_to_int(bits: List[int]) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v


def verify_rs_syndrome(codewords: List[int], num_ecc: int, bits: int) -> None:
    gf = get_gf(bits, _GF_POLY[bits])
    for root_pow in range(1, num_ecc + 1):
        x = gf.exp[root_pow]
        val = 0
        for c in codewords:
            val = gf.mul(val, x) ^ c
        if val != 0:
            raise AssertionError(
                f"RS syndrome non-zero for GF(2^{bits}) root alpha^{root_pow}: {val}"
            )


def decode_aztec_matrix(matrix: List[List[int]]) -> Tuple[bytes, Optional[int], bool]:
    """Verify finder/orientation/grid/RS and decode payload, optional ECI, and FNC1 flag."""
    size = len(matrix)
    assert size % 2 == 1 and all(len(row) == size for row in matrix)
    center = size // 2

    is_full_bullseye = size >= 19 and all(
        matrix[center - 6][center + d] == 1
        and matrix[center + 6][center + d] == 1
        and matrix[center - 5][center + d] == 0
        and matrix[center + 5][center + d] == 0
        for d in range(-5, 6)
    )
    is_compact = not is_full_bullseye
    core_r = 5 if is_compact else 7

    # 1. Concentric bullseye rings
    for r in range(core_r):
        expected = 1 if (r % 2 == 0) else 0
        for d in range(-r, r + 1):
            assert matrix[center - r][center + d] == expected
            assert matrix[center + r][center + d] == expected
            assert matrix[center + d][center - r] == expected
            assert matrix[center + d][center + r] == expected

    # 2. Orientation marks (TL=3, TR=2, BR=1, BL=0)
    assert matrix[center - core_r][center - core_r] == 1
    assert matrix[center - core_r][center - core_r + 1] == 1
    assert matrix[center - core_r + 1][center - core_r] == 1
    assert matrix[center - core_r][center + core_r] == 1
    assert matrix[center - core_r + 1][center + core_r] == 1
    assert matrix[center + core_r - 1][center + core_r] == 1
    assert matrix[center + core_r][center + core_r] == 0
    assert matrix[center + core_r][center - core_r] == 0
    assert matrix[center + core_r][center - core_r + 1] == 0
    assert matrix[center + core_r - 1][center - core_r] == 0

    # 3. Reference grid lines for full-range symbols
    if not is_compact:
        for i in range(size):
            if abs(i - center) % 16 == 0:
                for j in range(size):
                    if abs(i - center) <= core_r and abs(j - center) <= core_r:
                        continue
                    exp_val = 1 if ((j - center) % 2 == 0) else 0
                    assert matrix[i][j] == exp_val
                    assert matrix[j][i] == exp_val

    # 4. Mode message extraction and RS check
    mode_bits: List[int] = []
    if is_compact:
        for i in range(7):
            mode_bits.append(matrix[center - 5][center - 3 + i])
        for i in range(7):
            mode_bits.append(matrix[center - 3 + i][center + 5])
        for i in range(7):
            mode_bits.append(matrix[center + 5][center + 3 - i])
        for i in range(7):
            mode_bits.append(matrix[center + 3 - i][center - 5])
        nibbles = [bits_to_int(mode_bits[i * 4 : (i + 1) * 4]) for i in range(7)]
        verify_rs_syndrome(nibbles, 5, 4)
        layers = bits_to_int(mode_bits[0:2]) + 1
        data_cw_count = bits_to_int(mode_bits[2:8]) + 1
    else:
        offsets = [-5, -4, -3, -2, -1, 1, 2, 3, 4, 5]
        for off in offsets:
            mode_bits.append(matrix[center - 7][center + off])
        for off in offsets:
            mode_bits.append(matrix[center + off][center + 7])
        for off in offsets:
            mode_bits.append(matrix[center + 7][center - off])
        for off in offsets:
            mode_bits.append(matrix[center - off][center - 7])
        nibbles = [bits_to_int(mode_bits[i * 4 : (i + 1) * 4]) for i in range(10)]
        verify_rs_syndrome(nibbles, 6, 4)
        layers = bits_to_int(mode_bits[0:5]) + 1
        data_cw_count = bits_to_int(mode_bits[5:16]) + 1

    # 5. Counter-clockwise spiral data extraction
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
                msg_bits[row_offset + col_off + k] = matrix[alignment_map[i * 2 + j]][
                    alignment_map[i * 2 + k]
                ]
                msg_bits[row_offset + 2 * row_size + col_off + k] = matrix[
                    alignment_map[base_size - 1 - i * 2 - k]
                ][alignment_map[i * 2 + j]]
                msg_bits[row_offset + 4 * row_size + col_off + k] = matrix[
                    alignment_map[base_size - 1 - i * 2 - j]
                ][alignment_map[base_size - 1 - i * 2 - k]]
                msg_bits[row_offset + 6 * row_size + col_off + k] = matrix[
                    alignment_map[i * 2 + k]
                ][alignment_map[base_size - 1 - i * 2 - j]]
        row_offset += row_size * 8

    # 6. Data RS syndrome check
    ws = _word_size(layers)
    total_words = total_bits // ws
    pad_bits = total_bits - total_words * ws
    assert all(b == 0 for b in msg_bits[:pad_bits])

    all_words = [
        bits_to_int(msg_bits[pad_bits + i * ws : pad_bits + (i + 1) * ws])
        for i in range(total_words)
    ]
    verify_rs_syndrome(all_words, total_words - data_cw_count, ws)

    # 7. Unstuff codewords (ensure no all-0 or all-1 codewords)
    data_words = all_words[:data_cw_count]
    mask = (1 << ws) - 1
    unstuffed: List[int] = []
    for w in data_words:
        assert w != 0 and w != mask, f"Invalid stuffed codeword {w} for ws={ws}"
        top = w >> 1
        if top == 0 or top == (mask >> 1):
            for shift in range(ws - 1, 0, -1):
                unstuffed.append((w >> shift) & 1)
        else:
            for shift in range(ws - 1, -1, -1):
                unstuffed.append((w >> shift) & 1)

    # 8. Bitstream decode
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
                out.append(ord(_UPPER[code - 1]))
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
                out.append(ord(_LOWER[code - 1]))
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
                out.append(ord(_MIXED[code - 1]))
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
                flg_n = read_int(3)
                if flg_n == 0:
                    fnc1_found = True
                elif 1 <= flg_n <= 6:
                    digits = "".join(_DIGIT[read_int(4) - 1] for _ in range(flg_n))
                    eci_found = int(digits)
                mode = shift_back or mode
                shift_back = None
            elif code in _PUNCT_SINGLE:
                out.extend(_PUNCT_SINGLE[code].encode("ascii"))
                mode = shift_back or mode
                shift_back = None
            elif code in _PUNCT_2:
                out.extend(_PUNCT_2[code].encode("ascii"))
                mode = shift_back or mode
                shift_back = None
            elif code == 31:
                mode = "U"
                shift_back = None
            else:
                raise AssertionError(f"Unexpected PUNCT code {code}")
        elif mode == "D":
            if code == 0:
                shift_back, mode = mode, "P"
            elif 1 <= code <= 13:
                out.append(ord(_DIGIT[code - 1]))
                mode = shift_back or mode
                shift_back = None
            elif code == 14:
                mode = "U"
                shift_back = None
            elif code == 15:
                shift_back, mode = mode, "U"

    return bytes(out), eci_found, fnc1_found

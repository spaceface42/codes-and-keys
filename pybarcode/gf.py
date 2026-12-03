"""Shared Galois Field GF(2^m) and Reed-Solomon encoder/decoder."""

from __future__ import annotations

from functools import lru_cache
from typing import Dict, List, Sequence, Tuple


class GaloisField:
    """GF(2^bits) arithmetic for Aztec, QR, and Micro QR Reed-Solomon."""

    def __init__(self, bits: int, poly: int) -> None:
        self.bits = bits
        self.poly = poly
        self.size = 1 << bits
        self.order = self.size - 1
        self.exp = [0] * (self.size * 2)
        self.log = [0] * self.size

        x = 1
        for i in range(self.order):
            self.exp[i] = x
            self.exp[i + self.order] = x
            self.log[x] = i
            x <<= 1
            if x & self.size:
                x ^= poly

    def mul(self, a: int, b: int) -> int:
        if a == 0 or b == 0:
            return 0
        return self.exp[self.log[a] + self.log[b]]

    def div(self, a: int, b: int) -> int:
        if b == 0:
            raise ZeroDivisionError("GF division by zero")
        if a == 0:
            return 0
        return self.exp[(self.log[a] - self.log[b]) % self.order]

    def poly_eval(self, poly: Sequence[int], x: int) -> int:
        """Evaluate poly[0] + poly[1]*x + ... + poly[k]*x^k."""
        y = 0
        for coef in reversed(poly):
            y = self.mul(y, x) ^ coef
        return y


_GF_CACHE: Dict[Tuple[int, int], GaloisField] = {}


def get_gf(bits: int, poly: int) -> GaloisField:
    """Return a cached GF(2^bits) instance for primitive polynomial `poly`."""
    gf = _GF_CACHE.get((bits, poly))
    if gf is None:
        gf = GaloisField(bits, poly)
        _GF_CACHE[(bits, poly)] = gf
    return gf


@lru_cache(maxsize=512)
def _rs_generator(bits: int, poly: int, num_ecc: int, fcr: int) -> Tuple[int, ...]:
    gf = get_gf(bits, poly)
    exp = gf.exp
    log = gf.log
    order = gf.order
    gen = [1]
    for i in range(num_ecc):
        root_log = (fcr + i) % order
        new_gen = [0] * (len(gen) + 1)
        for j, coef in enumerate(gen):
            new_gen[j] ^= coef
            if coef != 0:
                new_gen[j + 1] ^= exp[log[coef] + root_log]
        gen = new_gen
    return tuple(gen)


def rs_encode(
    data: Sequence[int],
    num_ecc: int,
    bits: int,
    poly: int,
    fcr: int = 0,
) -> List[int]:
    """Compute `num_ecc` Reed-Solomon check symbols over GF(2^bits)."""
    if num_ecc == 0:
        return []
    gf = get_gf(bits, poly)
    exp = gf.exp
    log = gf.log
    gen = _rs_generator(bits, poly, num_ecc, fcr)
    gen_len = len(gen)

    rem = list(data) + [0] * num_ecc
    for i in range(len(data)):
        lead = rem[i]
        if lead != 0:
            log_lead = log[lead]
            for j in range(1, gen_len):
                g = gen[j]
                if g != 0:
                    rem[i + j] ^= exp[log[g] + log_lead]
    return rem[len(data):]


def rs_correct(
    codewords: Sequence[int],
    num_ecc: int,
    bits: int,
    poly: int,
    fcr: int = 0,
) -> Tuple[List[int], int]:
    """
    Verify and correct `codewords` over GF(2^bits) using Berlekamp-Massey,
    Chien search, and Forney's algorithm.
    Returns `(corrected_codewords, num_corrected_symbols)`.
    """
    cw = list(codewords)
    if num_ecc == 0:
        return cw, 0

    gf = get_gf(bits, poly)
    n = len(cw)

    synd = [0] * num_ecc
    has_err = False
    for i in range(num_ecc):
        x = gf.exp[(fcr + i) % gf.order]
        val = 0
        for c in cw:
            val = gf.mul(val, x) ^ c
        synd[i] = val
        if val != 0:
            has_err = True

    if not has_err:
        return cw, 0

    C = [1]
    B = [1]
    L = 0
    m = 1
    b = 1
    for i in range(num_ecc):
        d = synd[i]
        for j in range(1, L + 1):
            d ^= gf.mul(C[j], synd[i - j])
        if d == 0:
            m += 1
        elif 2 * L <= i:
            T = list(C)
            coef = gf.div(d, b)
            if len(C) < len(B) + m:
                C.extend([0] * (len(B) + m - len(C)))
            for j, bj in enumerate(B):
                C[j + m] ^= gf.mul(coef, bj)
            L = i + 1 - L
            B = T
            b = d
            m = 1
        else:
            coef = gf.div(d, b)
            if len(C) < len(B) + m:
                C.extend([0] * (len(B) + m - len(C)))
            for j, bj in enumerate(B):
                C[j + m] ^= gf.mul(coef, bj)
            m += 1

    err_pos: List[int] = []
    for pos in range(n):
        x_inv = gf.exp[(gf.order - pos) % gf.order]
        if gf.poly_eval(C, x_inv) == 0:
            err_pos.append(pos)

    if len(err_pos) != L or L == 0:
        raise ValueError("Reed-Solomon uncorrectable errors")

    omega = [0] * num_ecc
    for i in range(num_ecc):
        acc = 0
        for j in range(min(i + 1, len(C))):
            acc ^= gf.mul(synd[i - j], C[j])
        omega[i] = acc

    lambda_prime = [C[j] if (j % 2 == 1) else 0 for j in range(1, len(C))]

    for pos in err_pos:
        x_inv = gf.exp[(gf.order - pos) % gf.order]
        denom = gf.poly_eval(lambda_prime, x_inv)
        if denom == 0:
            raise ValueError("Reed-Solomon Forney zero denominator")
        num = gf.poly_eval(omega, x_inv)
        if fcr != 1:
            num = gf.mul(num, gf.exp[((1 - fcr) * pos) % gf.order])
        cw[n - 1 - pos] ^= gf.div(num, denom)

    for i in range(num_ecc):
        x = gf.exp[(fcr + i) % gf.order]
        val = 0
        for c in cw:
            val = gf.mul(val, x) ^ c
        if val != 0:
            raise ValueError("Reed-Solomon correction verification failed")

    return cw, L

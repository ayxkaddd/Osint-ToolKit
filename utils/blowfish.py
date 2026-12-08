"""Blowfish in ECB mode, in plain Python (Pandora's app API encrypts its requests with it).

Blowfish's starting tables are the hex digits of pi, so they are computed (once, a few
milliseconds) instead of written out: 18 + 4 * 256 words, 8336 hex digits.
"""

from functools import lru_cache

MASK = 0xFFFFFFFF


@lru_cache(maxsize=1)
def _pi_words() -> tuple[int, ...]:
    """The first 1042 32-bit words of pi's fractional part (Machin's formula, fixed point)."""
    digits = 18 + 4 * 256
    bits = digits * 32 + 64                     # a little more than needed against rounding

    def atan_inv(n: int) -> int:                # atan(1/n), scaled by 2**bits
        total = term = (1 << bits) // n
        k, square, sign = 1, n * n, -1
        while term:
            term //= square
            total += sign * (term // (2 * k + 1))
            k, sign = k + 1, -sign
        return total

    pi = 16 * atan_inv(5) - 4 * atan_inv(239)
    fraction = (pi - (3 << bits)) >> 64         # pi's fractional part, digits * 32 bits
    return tuple((fraction >> (32 * (digits - 1 - i))) & MASK for i in range(digits))


class Blowfish:
    def __init__(self, key: bytes):
        words = _pi_words()
        self.p = list(words[:18])
        self.s = [list(words[18 + 256 * i: 18 + 256 * (i + 1)]) for i in range(4)]
        for i in range(18):
            chunk = 0
            for j in range(4):
                chunk = (chunk << 8) | key[(4 * i + j) % len(key)]
            self.p[i] ^= chunk
        left = right = 0
        for i in range(0, 18, 2):
            left, right = self._encrypt(left, right)
            self.p[i], self.p[i + 1] = left, right
        for box in self.s:
            for i in range(0, 256, 2):
                left, right = self._encrypt(left, right)
                box[i], box[i + 1] = left, right

    def _f(self, x: int) -> int:
        s = self.s
        return (((s[0][x >> 24] + s[1][(x >> 16) & 0xFF]) & MASK) ^ s[2][(x >> 8) & 0xFF]) + s[3][x & 0xFF] & MASK

    def _encrypt(self, left: int, right: int, order: list[int] | None = None) -> tuple[int, int]:
        p = order or self.p
        for i in range(16):
            left ^= p[i]
            right ^= self._f(left)
            left, right = right, left
        left, right = right, left
        return left ^ p[17], right ^ p[16]

    def _blocks(self, data: bytes, order: list[int]) -> bytes:
        if len(data) % 8:
            raise ValueError("Blowfish works on 8-byte blocks")
        out = bytearray()
        for i in range(0, len(data), 8):
            left, right = self._encrypt(int.from_bytes(data[i:i + 4], "big"),
                                        int.from_bytes(data[i + 4:i + 8], "big"), order)
            out += left.to_bytes(4, "big") + right.to_bytes(4, "big")
        return bytes(out)

    def encrypt(self, data: bytes) -> bytes:
        return self._blocks(data, self.p)

    def decrypt(self, data: bytes) -> bytes:
        return self._blocks(data, self.p[::-1])

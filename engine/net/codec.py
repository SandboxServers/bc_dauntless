# Written from OpenBC (GPL-3.0-or-later): its message buffer code
"""Reading and writing the values game messages are made of. Little-endian."""

import math
import struct


class CodecError(ValueError):
    """A message is shorter or other than its layout says."""


class Writer:
    def __init__(self):
        self.data = bytearray()
        self._bit_at = 0
        self._bits = 0

    def _pack(self, fmt, value):
        self.data += struct.pack(fmt, value)
        return self

    def u8(self, v):
        return self._pack("<B", v)

    def u16(self, v):
        return self._pack("<H", v)

    def u32(self, v):
        return self._pack("<I", v)

    def i32(self, v):
        return self._pack("<i", v)

    def f32(self, v):
        return self._pack("<f", v)

    def raw(self, v):
        self.data += v
        return self

    def bit(self, v):
        """A packed boolean. Up to five share the byte the first of them took,
        even with other values written in between."""
        if self._bits in (0, 5):
            self._bit_at = len(self.data)
            self.data.append(0)
            self._bits = 0
        byte = self.data[self._bit_at] & 0x1F
        if v:
            byte |= 1 << self._bits
        self._bits += 1
        self.data[self._bit_at] = byte | (self._bits << 5)
        return self

    def cf16(self, v):
        return self.u16(cf16_encode(v))

    def cv3(self, x, y, z):
        mag = math.sqrt(x * x + y * y + z * z)
        if mag < 1e-6:
            return self.raw(b"\0\0\0")
        return self.raw(struct.pack("<bbb", *(int(c / mag * 127.0) for c in (x, y, z))))

    def cv4(self, x, y, z):
        mag = math.sqrt(x * x + y * y + z * z)
        if mag < 1e-6:
            return self.raw(b"\0\0\0\0\0")
        return self.cv3(x, y, z).cf16(mag)

    def bytes(self) -> bytes:
        return bytes(self.data)


class Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self._bit_at = 0
        self._bits_left = 0

    def left(self) -> int:
        return len(self.data) - self.pos

    def raw(self, n) -> bytes:
        if n < 0 or n > self.left():
            raise CodecError("message too short")
        out = self.data[self.pos:self.pos + n]
        self.pos += n
        return out

    def _unpack(self, fmt, n):
        return struct.unpack(fmt, self.raw(n))[0]

    def u8(self):
        return self._unpack("<B", 1)

    def u16(self):
        return self._unpack("<H", 2)

    def u32(self):
        return self._unpack("<I", 4)

    def i32(self):
        return self._unpack("<i", 4)

    def f32(self):
        return self._unpack("<f", 4)

    def bit(self) -> bool:
        if self._bits_left == 0:
            self._bit_at = self.pos
            self._bits_left = self.u8() >> 5
            if self._bits_left == 0:
                raise CodecError("empty bit byte")
        byte = self.data[self._bit_at]
        index = (byte >> 5) - self._bits_left
        self._bits_left -= 1
        return bool((byte >> index) & 1)

    def cf16(self):
        return cf16_decode(self.u16())

    def cv3(self):
        return tuple(c / 127.0 for c in struct.unpack("<bbb", self.raw(3)))

    def cv4(self):
        x, y, z = self.cv3()
        mag = self.cf16()
        return (x * mag, y * mag, z * mag)


def _f32(x: float) -> float:
    """x as the 32-bit float the protocol's other end computes with."""
    return struct.unpack("<f", struct.pack("<f", x))[0]


def cf16_encode(value: float) -> int:
    """1 sign bit, 3 bits of decade, 12 bits of mantissa; decade 0 ends at 0.001."""
    sign = 0
    value = _f32(value)
    if value < 0:
        sign, value = 8, -value
    low, high, decade = 0.0, _f32(0.001), 0
    while decade < 8 and value >= high:
        low, high, decade = high, _f32(high * 10.0), decade + 1
    if decade >= 8:
        return ((sign | 7) << 12) | 0xFFF
    fraction = _f32(_f32(value - low) / _f32(high - low))
    mantissa = min(0xFFF, max(0, int(_f32(fraction * 4095.0))))
    return ((sign | decade) << 12) | mantissa


def cf16_decode(encoded: int) -> float:
    decade = (encoded >> 12) & 7
    low, high = 0.0, 0.001
    for _ in range(decade):
        low, high = high, high * 10.0
    out = low + (encoded & 0xFFF) / 4095.0 * (high - low)
    return -out if encoded & 0x8000 else out

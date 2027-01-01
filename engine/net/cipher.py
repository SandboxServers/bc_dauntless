# Written from OpenBC (GPL-3.0-or-later): its cipher and protocol docs
"""The stream cipher every game packet is under, all bytes but the first.

It starts afresh in each packet, and the plain byte feeds back into the key.
"""

_KEY = b"AlbyRules!"
_M = 0xFFFFFFFF


def _run(data: bytes, decrypt: bool) -> bytes:
    out = bytearray(data[:1])
    key = bytearray(_KEY)
    kw = [0, 0, 0, 0, 0]
    total = prev = 0
    for byte in data[1:]:
        acc = 0
        for r in range(5):
            word = (key[2 * r] << 8) | key[2 * r + 1]
            if r:
                word ^= kw[r - 1]
            cross = (word * 0x15A) & _M
            total = (prev + (total + r) * 0x4E35 + cross) & _M
            prev = cross
            word = (word * 0x4E35 + 1) & _M
            kw[r] = word
            acc ^= total ^ word
        other = (byte ^ acc ^ (acc >> 8)) & 0xFF
        plain = other if decrypt else byte
        out.append(other)
        for j in range(10):
            key[j] ^= plain
    return bytes(out)


def encrypt(packet: bytes) -> bytes:
    return _run(packet, False)


def decrypt(packet: bytes) -> bytes:
    return _run(packet, True)

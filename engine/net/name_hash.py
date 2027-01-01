# Written from OpenBC (GPL-3.0-or-later): its hash code
"""The protocol's name hash, with the tables of the player's own program file.

The hash is four bytes, each from its own substitution table of 256 bytes, so a
server and a player only agree with the same four tables. They are not part of
Dauntless: they are read from the player's stbc.exe. The place is found by its
shape (four runs of 256 bytes, one after the other, each holding every value
once) and proven by one known value, so no address is written down here.
"""

import json
from pathlib import Path

PROGRAM = "stbc.exe"
#: The hash of "60", which every 1.1 host and player exchange.
CHECK_TEXT, CHECK_VALUE = "60", 0x7E0CE243
SIZE, COUNT = 256, 4


class TablesNotFound(Exception):
    pass


def string_hash(text: str, tables) -> int:
    t0, t1, t2, t3 = tables
    h0 = h1 = h2 = h3 = 0
    for c in text.encode("latin-1"):
        h0, h1, h2, h3 = t0[c ^ h0], t1[c ^ h1], t2[c ^ h2], t3[c ^ h3]
    return (h0 << 24) | (h1 << 16) | (h2 << 8) | h3


def _permutations(data: bytes):
    """The offsets where 256 bytes hold every value once."""
    last = [-1] * SIZE
    start = 0                       # the run without a repeat starts here
    for i, value in enumerate(data):
        if last[value] >= start:
            start = last[value] + 1
        last[value] = i
        if i - start + 1 >= SIZE:
            yield i - SIZE + 1


def _at(data: bytes, offset: int):
    return tuple(data[offset + i * SIZE:offset + (i + 1) * SIZE]
                 for i in range(COUNT))


def _fit(data: bytes, offset: int) -> bool:
    tables = _at(data, offset)
    return (all(len(set(t)) == SIZE for t in tables)
            and string_hash(CHECK_TEXT, tables) == CHECK_VALUE)


def find(data: bytes) -> int:
    """Where the tables start in a program file's bytes."""
    for offset in _permutations(data):
        if _fit(data, offset):
            return offset
    raise TablesNotFound("its name tables are not in it")


def load(game_root, cache: Path = None):
    """The four tables of the program in `game_root`. `cache`: a file that
    remembers the place for a program of this size and date."""
    program = Path(game_root) / PROGRAM
    try:
        data = program.read_bytes()
        seen = program.stat()
    except OSError as error:
        raise TablesNotFound("%s cannot be read: %s" % (program, error))
    key = {"file": str(program), "size": seen.st_size, "date": seen.st_mtime_ns}
    try:
        kept = json.loads(cache.read_text())
        offset = kept.pop("place")
        if kept == key and _fit(data, offset):
            return _at(data, offset)
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        pass                        # no memory of it: look again
    try:
        offset = find(data)
    except TablesNotFound as error:
        raise TablesNotFound("%s: %s" % (program, error))
    if cache is not None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(dict(key, place=offset)))
        except OSError:
            pass
    return _at(data, offset)

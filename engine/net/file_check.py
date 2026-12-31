# Written from OpenBC (GPL-3.0-or-later): its hash and checksum code
"""Answers to a server's file check, from the files in the player's game folder.

A server asks for hashes of five sets of compiled scripts before it lets a
player in. Every hash here is read from a file on disk under the folder given;
nothing is recorded, stored or made up. A folder that cannot be read raises.
"""

from fnmatch import fnmatchcase
from pathlib import Path

from engine.net.codec import CodecError, Reader, Writer
from engine.net.name_hash import CHECK_VALUE as VERSION_1_1, string_hash

FINAL_ROUND = 0xFF


def file_hash(data: bytes) -> int:
    """Rotate and XOR by words, leaving out word 1 (a .pyc's compile time).
    A tail of n bytes counts its first byte, sign-extended, n times."""
    words = len(data) // 4
    out = 0
    for i in range(words):
        if i == 1:
            continue
        out ^= int.from_bytes(data[4 * i:4 * i + 4], "little")
        out = ((out << 1) | (out >> 31)) & 0xFFFFFFFF
    tail = len(data) % 4
    if tail:
        value = data[4 * words]
        if value & 0x80:
            value |= 0xFFFFFF00
        for _ in range(tail):
            out ^= value
            out = ((out << 1) | (out >> 31)) & 0xFFFFFFFF
    return out


def parse_request(message: bytes):
    """(round, folder, filter, recursive) of a [20]... message."""
    r = Reader(message)
    if r.u8() != 0x20:
        raise CodecError("not a file check request")
    round_ = r.u8()
    folder = r.raw(r.u16()).decode("latin-1")
    pattern = r.raw(r.u16()).decode("latin-1")
    return round_, folder, pattern, r.bit()


def _child(parent: Path, name: str):
    """The entry of that name, whatever its case (the original ran on Windows)."""
    exact = parent / name
    if exact.exists():
        return exact
    lowered = name.lower()
    for entry in parent.iterdir():
        if entry.name.lower() == lowered:
            return entry
    return None


def _folder(root: Path, relative: str) -> Path:
    here = root
    for part in relative.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise CodecError("folder outside the game folder")
        here = _child(here, part)
        if here is None:
            raise FileNotFoundError(f"no folder {relative!r} under {root}")
    return here


def _scan(folder: Path, pattern: str, recursive: bool, tables):
    """(files, [(name, tree)]); folders with nothing that matches are left out."""
    files, folders = [], []
    # The order Windows lists a folder in, which the original answers in: names
    # compared in capitals, so "_" comes after the letters.
    for p in sorted(folder.iterdir(), key=lambda p: p.name.upper()):
        if p.is_file():
            if fnmatchcase(p.name.lower(), pattern.lower()):
                files.append((string_hash(p.name, tables), file_hash(p.read_bytes())))
        elif recursive and p.is_dir() and not p.name.startswith("."):
            inside = _scan(p, pattern, True, tables)
            if inside[0] or inside[1]:
                folders.append((p.name, inside))
    return files, folders


def _write(w: Writer, tree, tables):
    files, folders = tree
    w.u16(len(files))
    for name_hash, content_hash in files:
        w.u32(name_hash).u32(content_hash)
    w.u8(len(folders))
    for name, _ in folders:
        w.u32(string_hash(name, tables))
    for _, inside in folders:
        _write(w, inside, tables)


def answer(message: bytes, game_root: Path, tables) -> bytes:
    """The [21]... answer to one request. tables: name_hash.load()."""
    round_, relative, pattern, recursive = parse_request(message)
    folder = _folder(Path(game_root), relative)
    # The last round is a tree whatever its recursive bit says.
    recursive = recursive or round_ == FINAL_ROUND
    w = Writer().u8(0x21).u8(round_)
    if round_ == 0:
        w.u32(VERSION_1_1)
    # The hash of the folder as asked for, without its trailing separator.
    w.u32(string_hash(relative.rstrip("/\\"), tables))
    _write(w, _scan(folder, pattern, recursive, tables), tables)
    return w.bytes()

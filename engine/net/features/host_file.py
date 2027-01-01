# Written from OpenBC (GPL-3.0-or-later): its server's offer of a players' file
"""The file a host sends its players.

A host with the single-player systems sends every player one script of its own
and lets in only those whose game keeps it. It asks with a file check of
scripts/Multiplayer, sends [25][len u16][path][content], waits for [27] and
asks again.

We keep the file, outside the game folder, and report it when asked. We never
run it: what it adds to the original, this client does itself (features/warp).
Only the one path the host is known to send is taken.
"""

from engine import paths
from engine.net.codec import CodecError, Reader, Writer
from engine.net.file_check import file_hash, parse_request
from engine.net.name_hash import string_hash

CHECK, FILE, FILE_KEPT = 0x20, 0x25, 0x27
ROUND = 4
FOLDER = "scripts/Multiplayer"
NAME = "OpenBCTorpedoFix.py"
MAX_BYTES = 16000


def kept_path():
    return paths.cache_dir() / "net-files" / NAME


def _asked(client, m: bytes):
    try:
        round_, folder, pattern, _ = parse_request(m)
    except CodecError:
        return False
    if round_ != ROUND or folder.lower() != FOLDER.lower() or pattern:
        return False                    # the game folder's own check
    path = kept_path()
    w = Writer().u8(0x21).u8(round_).u32(string_hash(folder, client.tables))
    if path.is_file():
        w.u16(1).u32(string_hash(NAME, client.tables))
        w.u32(file_hash(path.read_bytes()))
    else:
        w.u16(0)
    client.session.send(w.u8(0).bytes())


def _sent(client, m: bytes):
    r = Reader(m[1:])
    path = r.raw(min(r.u16(), r.left())).decode("latin-1")
    content = r.raw(r.left())
    if path.replace("\\", "/").lower() != ("scripts/multiplayer/" + NAME).lower():
        return
    if len(content) <= MAX_BYTES:
        try:
            kept_path().parent.mkdir(parents=True, exist_ok=True)
            kept_path().write_bytes(content)
        except OSError:
            pass                        # asked again, we say we have it not
    client.session.send(bytes([FILE_KEPT]))


MESSAGES = {CHECK: _asked, FILE: _sent}

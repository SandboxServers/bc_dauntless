# Written from OpenBC (GPL-3.0-or-later): its server's offer of a players' file
"""Script files a host sends its players. This client takes none.

A host sends [25][len u16][path][content] and holds the player until [27] says
the game has the file or could not write it. Nothing of the content is kept,
looked at or run.

Our server asks first, with a file check of scripts/Multiplayer (round 4), and
asks again after [27]. We say we hold nothing, so [27] then means "could not
write it": a host that only offers its file lets us in without, and one that
cannot do without it disconnects us. No such way is known with any other host
(the original takes [27] for yes and does not look again), so there we leave.
"""

from engine.net.codec import CodecError, Reader, Writer
from engine.net.file_check import parse_request
from engine.net.name_hash import string_hash

CHECK, FILE, FILE_DECLINED = 0x20, 0x25, 0x27
ROUND = 4
FOLDER = "scripts/Multiplayer"
# The one file our server offers, and the one offer we can turn down.
OURS = "scripts/multiplayer/openbctorpedofix.py"
REFUSAL = "this server sends script files, which this game does not accept"


def _asked(client, m: bytes):
    try:
        round_, folder, pattern, _ = parse_request(m)
    except CodecError:
        return False
    if round_ != ROUND or folder.lower() != FOLDER.lower() or pattern:
        return False                    # the game folder's own check
    w = Writer().u8(0x21).u8(round_).u32(string_hash(folder, client.tables))
    client.session.send(w.u16(0).u8(0).bytes())


def _sent(client, m: bytes):
    if client.state == "in game":
        return                          # nobody waits for an answer
    r = Reader(m[1:])
    try:
        path = r.raw(min(r.u16(), r.left())).decode("latin-1")
    except CodecError:
        path = ""
    if path.replace("\\", "/").lower() == OURS:
        client.declined_file = True
        client.session.send(bytes([FILE_DECLINED]))
        return
    client.reason = REFUSAL
    client.leave()


MESSAGES = {CHECK: _asked, FILE: _sent}

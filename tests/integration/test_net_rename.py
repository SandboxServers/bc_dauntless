# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A host that gives a joiner another name: the joiner says who it is again.
Original clients do, and an original host only passes that on, so without it
the other players keep seeing the name that was already taken."""

from engine.net import messages as msg
from engine.net.client import Client
from engine.net.codec import Writer
from engine.net.session import T_IDENTITY, Session


def _settings(new_name=""):
    out = Writer().u8(msg.SETTINGS).f32(5.0).bit(True).bit(False).u8(1) \
        .u16(6).raw(b"Multi1").bit(bool(new_name))
    if new_name:
        out.i32(len(new_name)).raw(new_name.encode("utf-16-le"))
    return out.bytes()


def _joined(name):
    session = Session("127.0.0.1", 1, name)
    session.state, session.player = "connected", 3
    session._local_ip = bytes(4)
    return Client(session, "."), session


def _names_said(session):
    return [m[10:].decode("utf-16-le").rstrip("\0")
            for m, _, _ in session._pending.values() if m[0] == T_IDENTITY]


def test_a_renamed_player_says_the_new_name():
    client, session = _joined("rook")
    client._handle(_settings("rook1"))
    assert session.name == "rook1"
    assert _names_said(session) == ["rook1"]


def test_a_name_that_is_kept_is_not_said_again():
    client, session = _joined("rook")
    client._handle(_settings())
    client._handle(_settings("rook"))
    assert _names_said(session) == []

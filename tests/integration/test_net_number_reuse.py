# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A player number that was left and is given out again is not gone."""

from engine.net import session


def _identity(player, name):
    body = bytes([player, 127, 0, 0, 1]) + name.encode("utf-16-le") + b"\0\0"
    return bytes([session.T_IDENTITY, len(body) + 5, 0xC0, 1, 0]) + body


def test_a_newcomer_on_an_old_number_is_here():
    line = session.Session("127.0.0.1", 24152, "Alpha")
    line._receive(_identity(3, "Beta"), [])
    line._receive(bytes([session.T_BOOT, 7, 0, 1, 0, 1, 3]), [])
    assert line.gone == {3}
    line._receive(_identity(3, "Carl"), [])
    assert (line.names[3], line.gone) == ("Carl", set())

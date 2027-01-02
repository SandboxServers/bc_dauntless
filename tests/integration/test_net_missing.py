# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The host names a ship we do not have, and we ask for it, as the original
does. The request is the one an original client sent in a recorded game."""
import pytest

from engine.net import messages as msg
from engine.net.client import Client
from engine.net.codec import Writer

ASKED = bytes.fromhex("1effff0340")         # for ship 0x4003FFFF


class _Session:
    state, player, names = "connected", 2, {}

    def __init__(self, told):
        self.told, self.sent = told, []

    def update(self):
        out, self.told = self.told, []
        return out

    def send(self, payload, reliable=True):
        self.sent.append(payload)


def _verify(object_id):
    return Writer().u8(0x1D).i32(object_id).bytes()


def _client(*messages, state="in game"):
    client = Client(_Session(list(messages)), ".")
    client.state = state
    client.settings = msg.Settings(0.0, True, 0, "Multiplayer.Episode.Mission1.Mission1")
    return client


def test_a_ship_we_lack_is_asked_for():
    client = _client(_verify(0x4003FFFF), _verify(0x4003FFFF))
    client.update()
    assert client.session.sent == [ASKED, ASKED]


@pytest.mark.parametrize("object_id, state", [
    (0x3FFFFFFF, "in game"),        # our first ship
    (0x3FFFFFFF + 0x80, "in game"),     # and our next
    (0x4003FFFF, "joining"),        # a joiner is sent them all
])
def test_nothing_is_asked_for_that_is_ours_or_on_its_way(object_id, state):
    client = _client(_verify(object_id), state=state)
    client.update()
    assert client.session.sent == []


def test_nor_a_ship_we_have():
    client = _client(_verify(0x4003FFFF))
    client.ships[0x4003FFFF] = None
    client.update()
    assert client.session.sent == []

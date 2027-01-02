# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Our ship never takes a number something told to us already has. In the
starbase mission the starbase has the first number of the first player's range,
and the server drops a ship made under it: the first player had none."""
import pytest

import App
import loadspacehelper

from engine.net import messages as msg, world
from engine.net.client import Client

FIRST = msg.first_ship_id(0)


def _made(object_id):
    """A ship the server itself owns, as its create message has it."""
    whole = msg.create_ship(msg.ShipCreate(
        object_id, world.STARBASE, (0.0, 900.0, 0.0), (1.0, 0.0, 0.0, 0.0),
        0.0, "Starbase", "Numbers", seat=0, player=0))
    return bytes([msg.CREATE, 0]) + whole[3:]


class _Line:
    def __init__(self):
        self.names, self.sent, self.come = {}, [], []
        self.state, self.name, self.player = "connected", "Alpha", 2

    def send(self, payload, reliable=True):
        self.sent.append(payload)

    def update(self):
        out, self.come = self.come, []
        return out


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Numbers")
    line = _Line()
    client = Client(line, ".", "unused")
    client.state = "in game"
    client.settings = type("Settings", (), {"seat": 0, "game_time": 0.0})()

    def ours():
        return loadspacehelper.CreateShip("Sovereign", region, "Player", "")

    yield line, world.World(client, region, ours(), 5)
    App.g_kSetManager.DeleteSet("Numbers")


def _ours(line):
    """The numbers of the ships we told the host of."""
    made = [msg.parse_create(m) for m in line.sent if m[0] == msg.CREATE_PLAYER]
    return [ship.object_id for ship in made]


def test_our_first_ship_and_the_next_are_numbered_past_the_starbase(match):
    line, game = match
    line.come = [_made(FIRST)]
    game.tick(1.0)
    assert _ours(line) == [FIRST + world.NUMBER_STEP]
    # A new round's starbase has a new number; our next ship goes past it.
    line.come = [_made(FIRST + 0x1000)]
    game.tick(2.0)
    game.new_ship = lambda: game.player_ship
    game._come_back()
    assert _ours(line)[-1] == FIRST + 0x1000 + world.NUMBER_STEP


def test_a_starbase_heard_of_late_keeps_its_number(match):
    line, game = match
    game.tick(1.0)
    assert _ours(line) == [FIRST]
    line.come = [_made(FIRST)]
    game.tick(2.0)
    assert _ours(line) == [FIRST, FIRST + world.NUMBER_STEP]
    assert FIRST in game.ships


def test_where_nothing_has_our_numbers_the_first_is_the_seats_own(match):
    line, game = match
    game.client.settings.seat = 1
    line.come = [_made(FIRST)]
    game.tick(1.0)
    assert _ours(line) == [msg.first_ship_id(1)]

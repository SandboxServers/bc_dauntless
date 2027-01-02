# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What one who joins a match already going is shown: the damage ships have."""
import pytest

import App
import loadspacehelper

from engine.net import features, messages as msg, ship_state, world
from engine.net.client import Client
from tests.helpers.fresh_world import _fresh_world

OTHER = 0x4003FFFF


class _Wire:
    name = "Ours"

    def send(self, message, reliable=True):
        pass


class _Joined(Client):
    """A client that has read what the host sent while it got in."""

    def __init__(self, *messages):
        super().__init__(_Wire(), None)
        self.state, self.system_index = "in game", 1
        self.settings = msg.Settings(0.0, True, 0, "")
        for message in messages:
            self._handle(message)

    @property
    def player(self):
        return 2

    def update(self):
        out, self.events = self.events, []
        return out


@pytest.fixture
def region():
    _fresh_world()
    yield world.load_region("Multi1")
    features.call("stopped")


def _create(species, block=b"", system="Multi1"):
    return msg.create_ship(msg.ShipCreate(
        OTHER, species, (10.0, 20.0, 30.0), (1.0, 0.0, 0.0, 0.0), 0.0,
        "Bravo", system, player=3, systems=block))


def _join(region, *messages):
    ship = loadspacehelper.CreateShip("Galaxy", region, "Alpha", "")
    return world.World(_Joined(*messages), region, ship, 3)


def test_a_damaged_ship_is_damaged_for_one_who_joins(region):
    whole = loadspacehelper.CreateShip("Sovereign", region, "Whole", "")
    block = bytearray(ship_state.fresh_systems(whole))
    # Hull; shield generator: condition, slider, front face; sensors; then
    # the warp core: condition and the two batteries.
    block[0], block[1], block[3], block[12] = 199, 218, 51, 102

    match = _join(region, _create(5, bytes(block)))

    ship = match.ships[OTHER]
    shields = ship.GetShields()
    assert ship.GetHull().GetConditionPercentage() == pytest.approx(199 / 255)
    assert shields.GetConditionPercentage() == pytest.approx(218 / 255)
    assert shields.GetCurShields(0) == pytest.approx(
        0.2 * shields.GetMaxShields(0))
    assert shields.GetCurShields(1) == pytest.approx(shields.GetMaxShields(1))
    core = ship.GetPowerSubsystem()
    assert core.GetMainBatteryPower() == pytest.approx(
        0.4 * core.GetMainBatteryLimit())

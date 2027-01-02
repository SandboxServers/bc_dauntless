# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A new ship in a match has its phasers on medium, as the host takes it to."""
import pytest

import App
import loadspacehelper

from engine.appc import weapon_config
from engine.net import weapons

OWN = 0x4003FFFF


class _Session:
    def __init__(self):
        self.sent = []

    def send(self, payload, reliable=True):
        self.sent.append(payload)


@pytest.fixture
def region():
    made = App.SetClass_Create()
    App.g_kSetManager.AddSet(made, "Phasers")
    yield made
    App.g_kSetManager.DeleteSet("Phasers")


def test_a_new_ship_starts_on_medium_and_says_nothing(region):
    world = type("World", (), {})()
    world.player_ship = loadspacehelper.CreateShip("Sovereign", region,
                                                   "Beta", "")
    world.client = type("Client", (), {})()
    world.client.session, world.own_id, world.ships = _Session(), OWN, {}

    mine = weapons.Weapons(world)
    phasers = world.player_ship.GetPhaserSystem()
    assert phasers.GetPowerLevel() == App.PhaserSystem.PP_MEDIUM
    mine.tell()
    assert world.client.session.sent == []

    weapon_config.toggle_phaser_intensity(world.player_ship)
    mine.tell()
    (told,) = [m for m in world.client.session.sent if m[0] == 0x12]
    assert told[-1] == App.PhaserSystem.PP_LOW

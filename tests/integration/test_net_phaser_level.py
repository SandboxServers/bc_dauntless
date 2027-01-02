# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A new ship in a match has its phasers on medium, as the host takes it to."""
import pytest

import App
import loadspacehelper

from engine.appc import weapon_config
from engine.net import messages as msg, mission, weapons, world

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


def test_the_panel_names_the_level_a_match_ship_is_made_on(region,
                                                          monkeypatch):
    ship = loadspacehelper.CreateShip("Sovereign", region, "Gamma", "")
    phasers = ship.GetPhaserSystem()
    phasers.SetPowerLevel(App.PhaserSystem.PP_MEDIUM)
    assert weapon_config.read_weapon_config(ship)["phaser_intensity"] == "Full"
    monkeypatch.setattr(mission, "_world", object())

    def shown():
        return weapon_config.read_weapon_config(ship)["phaser_intensity"]

    assert shown() == "Medium"
    weapon_config.toggle_phaser_intensity(ship)
    assert (shown(), phasers.GetPowerLevel()) == ("Light",
                                                  App.PhaserSystem.PP_LOW)
    weapon_config.toggle_phaser_intensity(ship)
    assert (shown(), phasers.GetPowerLevel()) == ("Full",
                                                  App.PhaserSystem.PP_HIGH)


def test_another_players_new_ship_is_on_medium(region):
    own = loadspacehelper.CreateShip("Sovereign", region, "Delta", "")
    told = type("Told", (), {"ships": {}, "events": []})()
    match = world.World(told, region, own, 5)
    match._make(msg.ShipCreate(OWN, 5, (10.0, 20.0, 30.0),
                               (1.0, 0.0, 0.0, 0.0), 0.0, "Kirk", "Phasers"))
    phasers = match.ships[OWN].GetPhaserSystem()
    assert phasers.GetPowerLevel() == App.PhaserSystem.PP_MEDIUM

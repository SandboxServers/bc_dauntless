# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What was set on a ship before we saw it comes with its create message:
the phaser level, the torpedo type and the systems switched off."""
import pytest

import App
import loadspacehelper

from engine.net import features, messages as msg, ship_state, weapons, world
from engine.net.codec import Writer

OWN, THEIRS = 0x3FFFFFFF, 0x4003FFFF
SOVEREIGN = 5


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Joined")
    own = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
    client = type("Client", (), {"ships": {}, "events": []})()
    features.call("stopped")
    yield world.World(client, region, own, SOVEREIGN)
    features.call("stopped")
    App.g_kSetManager.DeleteSet("Joined")


def _block(ship, off=(), level=1, slot=0):
    """A create message's systems block with these set, as a host writes it."""
    w = Writer()
    for kind, name, children in ship_state.shape(ship):
        for _ in range(1 + len(children)):
            w.u8(0xFF)
        if kind == "power":
            w.u8(0xFF).u8(0xFF)
        elif kind != "hull":
            w.u8((-100 if name in off or kind == "cloak" else 100) & 0xFF)
        if kind == "shield":
            w.raw(b"\xff" * 6)
        elif kind == "torpedo":
            w.bit(False).u8(slot)
        elif kind == "phaser":
            w.bit(False).u8(level)
        elif kind == "tractor":
            w.bit(False).u8(1)
        elif kind in ("pulse", "cloak"):
            w.bit(False)
    return w.bytes()


def _create(match, **settings):
    """The create message as it comes: read by the client's parts, then shown."""
    block = _block(match.player_ship, **settings)
    message = msg.create_ship(msg.ShipCreate(
        THEIRS, SOVEREIGN, (0.0, 50.0, 0.0), (1.0, 0.0, 0.0, 0.0), 0.0,
        "Kirk", "Joined", seat=1, player=3, systems=block))
    features.message(match.client, message)
    match._make(msg.parse_create(message))
    features.call("watch", type("Watch", (), {"ships": match.ships,
                                              "own_id": 0,
                                              "client": match.client})(), 0.0)
    return match.ships[THEIRS]


def test_the_create_messages_settings_are_on_the_ship(match):
    ship = _create(match, off=("Shield Generator",), level=2, slot=1)

    assert ship.GetPhaserSystem().GetPowerLevel() == 2
    assert ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber() == 1
    assert not ship.GetShields().IsOn()


def test_lowered_shields_stay_lowered_through_the_first_shot(match):
    ship = _create(match, off=("Shield Generator",))
    weapons_of_the_match = weapons.Weapons(match)
    ship.SetAlertLevel(App.ShipClass.GREEN_ALERT)
    phasers = weapons.part_numbers(ship)[ship.GetPhaserSystem().GetName()]

    weapons_of_the_match.heard(msg.Fire(msg.START_FIRING, THEIRS + phasers))

    assert ship.GetAlertLevel() == App.ShipClass.RED_ALERT
    assert not ship.GetShields().IsOn()


def test_a_ship_made_again_takes_the_new_create(match):
    _create(match, off=("Shield Generator",), level=2, slot=1)

    ship = _create(match, level=0)

    assert ship.GetPhaserSystem().GetPowerLevel() == 0
    assert ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber() == 0
    ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    assert ship.GetShields().IsOn()

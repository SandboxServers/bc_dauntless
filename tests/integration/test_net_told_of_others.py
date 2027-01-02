# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What the host passes on of another player's ship is put on that ship."""
import pytest

import App
import loadspacehelper

from engine.net import features, messages as msg, weapons, world
from engine.net.client import Client
from engine.net.features import switches

OTHER = 0x4003FFFF
OWN = 0x3FFFFFFF


class _Session:
    state, reason, player = "connected", "", 2

    def __init__(self):
        self.arrived, self.sent = [], []

    def update(self):
        out, self.arrived = self.arrived, []
        return out

    def send(self, payload, reliable=True):
        self.sent.append(payload)


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Others")
    mine = world.World.__new__(world.World)
    mine.set = region
    mine.player_ship = loadspacehelper.CreateShip("Sovereign", region,
                                                  "Alpha", "")
    mine.player_ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    other = loadspacehelper.CreateShip("Sovereign", region, "Beta", "")
    mine.client = Client(_Session(), None)
    mine.own_id, mine.ships, mine._back_at = OWN, {OTHER: other}, None
    mine._shapes = {}
    features.call("stopped")
    yield mine
    features.call("stopped")
    App.g_kSetManager.DeleteSet("Others")


def _hear(mine, *messages):
    mine.client.session.arrived.extend(messages)
    for event in mine.client.update():
        features.event(mine, event)
    features.call("watch", mine, 0.0)


def _id(ship, object_id, system):
    return object_id + weapons.part_numbers(ship)[system.GetName()]


def test_their_torpedo_type_is_taken(match):
    other = match.ships[OTHER]
    tubes = other.GetTorpedoSystem()
    assert tubes.GetCurrentAmmoTypeNumber() == 0
    _hear(match, msg.torpedo_type(_id(other, OTHER, tubes), 1))
    assert tubes.GetCurrentAmmoTypeNumber() == 1
    assert match.player_ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber() == 0
    tube = tubes.GetChildSubsystem(0)
    assert tube.GetNumReady() == tube.GetMaxReady()


def _create(object_id):
    return msg.create_ship(msg.ShipCreate(
        object_id, 5, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), 0.0, "Beta",
        "Multi1", player=3))


def _shields_off(match):
    other = match.ships[OTHER]
    return switches.switch(_id(other, OTHER, other.GetShields()), False)


def test_their_switches_are_put_on_their_ship(match):
    other = match.ships[OTHER]
    assert other.GetShields().IsOn()
    _hear(match, _shields_off(match))
    assert not other.GetShields().IsOn()
    assert match.player_ship.GetShields().IsOn()
    _hear(match, switches.switch(_id(other, OTHER, other.GetShields()), True))
    assert other.GetShields().IsOn()


def test_a_shot_does_not_raise_what_they_have_lowered(match):
    other = match.ships[OTHER]
    _hear(match, _shields_off(match))
    phasers = _id(other, OTHER, other.GetPhaserSystem())
    weapons.Weapons(match).heard(msg.Fire(msg.START_FIRING, phasers, OWN))
    assert other.GetAlertLevel() == App.ShipClass.RED_ALERT
    assert not other.GetShields().IsOn()


def test_a_switch_heard_before_the_ship_is_shown_is_put_on_it(match):
    other = match.ships.pop(OTHER)
    match.ships[OTHER] = other
    off = _shields_off(match)
    del match.ships[OTHER]
    _hear(match, off)
    match.ships[OTHER] = other
    features.call("watch", match, 0.0)
    assert not other.GetShields().IsOn()


def test_a_ship_made_anew_has_everything_on(match):
    _hear(match, _shields_off(match))
    _hear(match, _create(OTHER))
    assert match.client.switched == {}


def test_a_switch_the_host_makes_on_our_ship_is_taken_and_not_told_back(match):
    ship = match.player_ship
    features.call("watch", match, 0.0)
    match.client.session.sent.clear()
    _hear(match, switches.switch(_id(ship, OWN, ship.GetShields()), False))
    assert not ship.GetShields().IsOn()
    assert match.client.session.sent == []


def test_the_host_changing_collision_damage_is_taken(match):
    match.client.settings = msg.Settings(0.0, True, 0, "")
    _hear(match, bytes.fromhex("1620"))
    assert match.client.settings.collision_damage is False
    _hear(match, bytes.fromhex("1621"))
    assert match.client.settings.collision_damage is True


def test_their_phaser_level_is_taken(match):
    other = match.ships[OTHER]
    phasers = other.GetPhaserSystem()
    assert phasers.GetPowerLevel() != 0
    _hear(match, msg.phaser_level(_id(other, OTHER, phasers), 0))
    assert phasers.GetPowerLevel() == 0


def test_our_phaser_level_names_no_source_object(match):
    told = msg.phaser_level(OWN + 3, 0)
    assert told[9:13] == bytes(4)
    assert told[13:17] == (OWN + 3).to_bytes(4, "little")

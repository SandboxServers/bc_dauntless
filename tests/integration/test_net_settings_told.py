# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What the host is told of our settings: power sliders, phaser level and
torpedo type, each when it moves."""
import pytest

import App
import loadspacehelper

from engine.appc import weapon_config
from engine.net import health, messages as msg, ship_state, weapons, world


class _Session:
    def __init__(self):
        self.sent = []

    def send(self, payload, reliable=True):
        self.sent.append(payload)


class _Client:
    player = 1

    def __init__(self):
        self.session = _Session()


@pytest.fixture
def ours():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Settings")
    ship = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
    mine = world.World.__new__(world.World)
    mine.player_ship, mine.client = ship, _Client()
    mine.own_id, mine.ships = 0x3FFFFFFF, {}
    mine._sliders_of, mine._sliders = None, {}
    yield mine
    App.g_kSetManager.DeleteSet("Settings")


def _all_moved(mine):
    out = {}
    while True:
        moved = mine._moved_sliders()
        if not moved:
            return out
        assert len(moved) <= 3
        out.update(moved)


def test_a_new_ship_tells_all_its_sliders_and_then_only_moves(ours):
    ship = ours.player_ship
    first = _all_moved(ours)
    shape = ship_state.shape(ship)
    assert first and set(first.values()) == {204}           # 100% of 125%
    assert all(shape[place][0] not in ("hull", "power") for place in first)

    sensors = ship.GetSensorSubsystem()
    sensors.SetPowerPercentageWanted(1.25)
    place = [name for _, name, _ in shape].index(sensors.GetName())
    assert _all_moved(ours) == {place: 255}
    assert health.subsystems(ship)[shape[place][1]] is not None


def test_the_pairs_are_written_last_under_their_flag():
    plain = msg.state(9, 1.0, (0, 1, 0), (0, 0, 1), 0.0, position=(0, 0, 0))
    told = msg.state(9, 1.0, (0, 1, 0), (0, 0, 1), 0.0, position=(0, 0, 0),
                     power=[(2, 204), (3, 255)])
    assert told.endswith(bytes([2, 204, 3, 255]))
    assert len(told) == len(plain) + 4
    assert told[9] == plain[9] | 0x80


def test_phaser_level_and_torpedo_type_are_told_when_they_change(ours):
    ship, sent = ours.player_ship, ours.client.session.sent
    ears = weapons.Weapons(ours)
    ears.tell()
    assert sent == []

    phasers = ship.GetPhaserSystem()
    level = 0 if phasers.GetPowerLevel() else 2
    phasers.SetPowerLevel(level)
    weapon_config.cycle_torpedo_type(ship)
    ears.tell()
    ears.tell()

    assert [m[0] for m in sent] == [0x12, 0x1B]
    assert len(sent[0]) == len(sent[1]) == 18
    assert sent[0][-1] == level
    assert sent[1][-1] == ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber()


def test_an_alert_level_moves_no_slider(ours):
    """The original's sliders stay where they are when the shields and weapons
    go down and come back; only a player's own move is told."""
    ship = ours.player_ship
    ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    _all_moved(ours)
    for level in (App.ShipClass.GREEN_ALERT, App.ShipClass.YELLOW_ALERT,
                  App.ShipClass.RED_ALERT):
        ship.SetAlertLevel(level)
        assert _all_moved(ours) == {}

    shields = ship.GetShields()
    shields.SetPowerPercentageWanted(0.0)
    shields.TurnOff()
    assert list(_all_moved(ours).values()) == [0]


def test_a_new_ship_at_green_alert_tells_no_slider_at_nothing(ours):
    ours.player_ship.SetAlertLevel(App.ShipClass.GREEN_ALERT)
    first = _all_moved(ours)
    assert first and set(first.values()) == {204}

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The host is told which of our systems are switched off and on again."""
import pytest

import App
import loadspacehelper

from engine.net import features, weapons, world

OWN = 0x4003FFFF


class _Session:
    def __init__(self):
        self.sent = []

    def send(self, payload, reliable=True):
        self.sent.append(payload)


class _Client:
    def __init__(self):
        self.session = _Session()


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Switches")
    mine = world.World.__new__(world.World)
    mine.player_ship = loadspacehelper.CreateShip("Sovereign", region,
                                                  "Beta", "")
    mine.client, mine.own_id, mine._back_at = _Client(), OWN, None
    mine.player_ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    features.call("stopped")
    yield mine
    features.call("stopped")
    App.g_kSetManager.DeleteSet("Switches")


def _told(match):
    features.call("watch", match, 0.0)
    out, match.client.session.sent = match.client.session.sent, []
    return out


def _switches(match, on, *names):
    numbers = weapons.part_numbers(match.player_ship)
    return [bytes.fromhex("0a04010000dd00800000000000")
            + (OWN + numbers[name]).to_bytes(4, "little") + bytes([on])
            for name in names]


def test_the_shields_and_beams_of_an_alert_level_are_told(match):
    assert _told(match) == []               # the host takes everything for on

    match.player_ship.SetAlertLevel(App.ShipClass.GREEN_ALERT)
    assert _told(match) == _switches(match, 0, "Shield Generator", "Phasers")
    assert _told(match) == []

    match.player_ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    assert _told(match) == _switches(match, 1, "Shield Generator", "Phasers")


def test_a_next_ship_at_green_alert_is_told_afresh(match):
    match.player_ship.SetAlertLevel(App.ShipClass.GREEN_ALERT)
    _told(match)
    match.own_id += 0x80
    assert [m[-1] for m in _told(match)] == [0, 0]

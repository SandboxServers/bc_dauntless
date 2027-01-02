# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The host is told each time we change target, by the target before."""
import pytest

import App
import loadspacehelper

from engine.net import weapons, world

OWN = 0x3FFFFFFF
OTHER = 0x4003FFFF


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
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Targets")
    mine = world.World.__new__(world.World)
    mine.set = region
    mine.player_ship = loadspacehelper.CreateShip("Sovereign", region,
                                                  "Alpha", "")
    mine.client, mine.own_id = _Client(), OWN
    mine.ships = {
        OTHER: loadspacehelper.CreateShip("Sovereign", region, "Beta", ""),
        OTHER + 0x40000: loadspacehelper.CreateShip("Sovereign", region,
                                                    "Gamma", "")}
    yield mine
    App.g_kSetManager.DeleteSet("Targets")


def _told(match, ears):
    ears.tell()
    out, match.client.session.sent = match.client.session.sent, []
    return [m for m in out if m[0] == 0x0D]


def _message(previous):
    return bytes.fromhex("0d0c0100005800800000000000ffffff3f") \
        + previous.to_bytes(4, "little")


def test_each_change_of_target_is_told_by_the_one_before(match):
    ship, ears = match.player_ship, weapons.Weapons(match)
    assert _told(match, ears) == []
    ship.SetTarget("Beta")
    assert _told(match, ears) == [_message(0)]
    assert _told(match, ears) == []
    ship.SetTarget("Gamma")
    assert _told(match, ears) == [_message(OTHER)]
    ship.SetTarget(None)
    assert _told(match, ears) == [_message(OTHER + 0x40000)]


def test_a_target_gone_from_the_match_is_not_told_of(match):
    ship, ears = match.player_ship, weapons.Weapons(match)
    ship.SetTarget("Beta")
    _told(match, ears)
    del match.ships[OTHER]
    ship.SetTarget(None)
    assert _told(match, ears) == []
    ship.SetTarget("Gamma")
    assert _told(match, ears) == [_message(0)]


def _burn(match, host_id):
    """As a loss is heard: out of the ships, still counted while it burns."""
    match.client.wrecks = {host_id: None}
    return match.ships.pop(host_id)


def test_a_burning_wreck_is_still_named_as_the_target_before(match):
    ship, ears = match.player_ship, weapons.Weapons(match)
    ship.SetTarget("Beta")
    _told(match, ears)
    _burn(match, OTHER)
    ship.SetTarget("Gamma")
    assert _told(match, ears) == [_message(OTHER)]
    ship.SetTarget("Beta")              # and taken up again while it burns
    assert _told(match, ears) == [_message(OTHER + 0x40000)]
    ship.SetTarget(None)
    assert _told(match, ears) == [_message(OTHER)]


def test_a_wreck_taken_away_is_not_told_of(match):
    ship, ears = match.player_ship, weapons.Weapons(match)
    ship.SetTarget("Beta")
    _told(match, ears)
    wreck = _burn(match, OTHER)
    match.set.DeleteObjectFromSet(wreck.GetName())
    ship.SetTarget(None)
    assert _told(match, ears) == []

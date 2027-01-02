# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What one who joins a match already going is shown: the damage ships have,
the score list the others have, nobody in a region they are not in, and a
starbase with the shields everybody sees."""
import pytest

import App
import loadspacehelper

from engine.net import features, messages as msg, ship_state, world
from engine.net.client import Client
from engine.net.codec import Writer
from engine.net.features import match_flow, warp as net_warp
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


def _score(player, kills, deaths, score):
    return Writer().u8(match_flow.SCORE).i32(player).i32(kills).i32(deaths) \
        .i32(score).bytes()


def _names(client):
    return [r["player"] for r in match_flow.rows(client)]


def test_the_score_list_has_who_is_there_as_one_who_joins_sees_it():
    stayed, joined = _Joined(), _Joined()
    stayed.players, joined.players = {3: "Bravo", 4: "Charlie"}, {3: "Bravo"}
    for client in (stayed, joined):
        client._handle(_score(3, 1, 0, 500))
    stayed._handle(_score(4, 0, 1, 0))
    stayed.session.gone = {4}

    assert _names(stayed) == _names(joined) == [3, 2]


def test_who_leaves_after_the_end_stays_on_the_results():
    client = _Joined()
    client.players = {3: "Bravo"}
    client._handle(_score(3, 1, 0, 500))
    client._handle(Writer().u8(match_flow.END_GAME).i32(1).bytes())
    client.session.gone = {3}

    assert _names(client) == [3, 2]
    client._handle(bytes([match_flow.RESTART]))
    assert _names(client) == [2]


def test_one_joining_as_a_ship_warps_out_does_not_see_it_here(region):
    match = _join(region, _create(5, system="Geble3"),
                  net_warp.start_warp(OTHER, "Systems.Multi1.Multi1",
                                      (0.0, 0.0, 0.0), 5.0))

    assert match.ships[OTHER].GetContainingSet().GetName() != "Multi1"


def test_a_ship_elsewhere_is_made_where_it_is(region):
    world.load_region("Geble3")

    match = _join(region, _create(5, system="Geble3"))

    assert match.ships[OTHER].GetContainingSet().GetName() == "Geble3"


def test_a_region_not_loaded_yet_is_not_loaded_to_make_a_ship(region):
    match = _join(region, _create(5, system="Vesuvi5"))

    assert App.g_kSetManager.GetSet("Vesuvi5") is None
    assert match.ships[OTHER].GetContainingSet().GetName() == net_warp.ELSEWHERE


def test_a_starbase_has_no_shields_as_at_the_host(region):
    match = _join(region, _create(30))

    shields = match.ships[OTHER].GetShields()
    assert [shields.GetMaxShields(f) for f in range(6)] == [0.0] * 6

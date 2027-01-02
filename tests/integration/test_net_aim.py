# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What the host is told of our aim: the locked part, with phasers and with
torpedoes. The four bytes for a Bird of Prey's sensor array are those the
original sent in a recorded game."""
import pytest

import App
import loadspacehelper

from engine import host_loop
from engine.appc import projectiles
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import health, messages as msg, weapons

DT = 1.0 / 60.0
SENSOR_ARRAY = bytes.fromhex("00733429")
MIDDLE = bytes(4)
# Parts the original does not aim at where they are, as it sent them.
WARP_CORE, PORT_WARP = bytes.fromhex("007f0031"), bytes.fromhex("a7a70023")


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
    made, episode, pMission = Game(), Episode(), Mission()
    episode.SetCurrentMission(pMission)
    made.SetCurrentEpisode(episode)
    _set_current_game(made)
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Aim")
    ship = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
    other = loadspacehelper.CreateShip("BirdOfPrey", region, "Beta", "")
    other.SetTranslateXYZ(0.0, 30.0, 0.0)
    other.UpdateNodeOnly()
    ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    ship.SetTarget("Beta")
    world = type("World", (), {})()
    world.player_ship, world.client = ship, _Client()
    world.own_id, world.ships = 0x3FFFFFFF, {0x4003FFFF: other}
    weapons.active = weapons.Weapons(world)
    weapons.listen(pMission)
    yield ship, other, world.client.session.sent
    weapons.active = None
    for torpedo in list(projectiles._active):
        projectiles.expire(torpedo)
    App.g_kSetManager.DeleteSet("Aim")
    _set_current_game(None)


def _lock(ship, other, name):
    ship.SetTargetSubsystem(health.subsystems(other)[name])


def _aims(sent, opcode):
    return [m[-4:] for m in sent if m[0] == opcode]


def test_phasers_are_told_with_the_part_aimed_at(match):
    ship, other, sent = match
    _lock(ship, other, "Sensor Array")
    ship.GetPhaserSystem().StartFiring(other, ship.GetTargetOffsetTG())
    weapons.active.tell()
    weapons.active.tell()
    assert _aims(sent, msg.START_FIRING) == [SENSOR_ARRAY]

    _lock(ship, other, "Warp Core")             # another part, still held
    weapons.active.tell()
    weapons.active.tell()
    first, second = _aims(sent, msg.START_FIRING)
    assert second != first and second != MIDDLE


def test_a_torpedo_is_told_with_the_part_aimed_at(match):
    ship, other, sent = match
    _lock(ship, other, "Sensor Array")
    ship.GetTorpedoSystem().StartFiring(other, ship.GetTargetOffsetTG())
    for _ in range(30):
        App.g_kTimerManager._time += DT
        host_loop._advance_weapons([ship, other], DT)
        host_loop._advance_combat([ship, other], DT, push_render_data=False)
        host_loop._combat_tick_boundary()

    assert set(_aims(sent, msg.TORPEDO)) == {SENSOR_ARRAY}


@pytest.mark.parametrize("name, sent_by_the_original",
                         [("Warp Core", WARP_CORE), ("Port Warp", PORT_WARP)])
def test_a_part_hit_elsewhere_than_it_stands_is_aimed_at_as_the_original(
        match, name, sent_by_the_original):
    ship, other, sent = match
    _lock(ship, other, name)
    ship.GetPhaserSystem().StartFiring(other, ship.GetTargetOffsetTG())
    weapons.active.tell()
    weapons.active.tell()
    assert _aims(sent, msg.START_FIRING) == [sent_by_the_original]


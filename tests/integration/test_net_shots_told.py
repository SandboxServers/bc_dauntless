# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What the host is told of our torpedoes and bolts: each once, and nothing
when a tube is only reloaded with another type."""
import pytest

import App
import loadspacehelper

from engine import host_loop
from engine.appc import projectiles, weapon_config
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import messages as msg, weapons

DT = 1.0 / 60.0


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
    App.g_kSetManager.AddSet(region, "Shots")

    def start(script):
        ship = loadspacehelper.CreateShip(script, region, "Alpha", "")
        other = loadspacehelper.CreateShip("Galaxy", region, "Beta", "")
        other.SetTranslateXYZ(0.0, 30.0, 0.0)
        other.UpdateNodeOnly()
        ship.SetAlertLevel(App.ShipClass.RED_ALERT)
        ship.SetTarget("Beta")
        world = type("World", (), {})()
        world.player_ship, world.client = ship, _Client()
        world.own_id, world.ships = 0x3FFFFFFF, {0x4003FFFF: other}
        weapons.active = weapons.Weapons(world)
        weapons.listen(pMission)
        return ship, other, world.client.session.sent

    yield start
    weapons.active = None
    for torpedo in list(projectiles._active):
        projectiles.expire(torpedo)
    App.g_kSetManager.DeleteSet("Shots")
    _set_current_game(None)


def _run(ships, seconds):
    for _ in range(int(seconds / DT)):
        App.g_kTimerManager._time += DT
        host_loop._advance_weapons(ships, DT)
        host_loop._advance_combat(ships, DT, push_render_data=False)
        host_loop._combat_tick_boundary()


@pytest.mark.parametrize("script,system,opcode", [
    ("Sovereign", "GetTorpedoSystem", msg.TORPEDO),
    ("BirdOfPrey", "GetPulseWeaponSystem", msg.PULSE),
])
def test_each_shot_is_told_once(match, script, system, opcode):
    ship, other, sent = match(script)
    launched = set()
    getattr(ship, system)().StartFiring(other)
    for _ in range(30):
        _run([ship, other], DT)
        launched |= {id(t) for t in projectiles._active}
    getattr(ship, system)().StopFiring()

    assert launched
    assert len([m for m in sent if m[0] == opcode]) == len(launched)


def test_another_torpedo_type_tells_the_host_of_no_shot(match):
    ship, other, sent = match("Sovereign")
    _run([ship, other], 0.5)
    before = ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber()

    weapon_config.cycle_torpedo_type(ship)
    _run([ship, other], 0.5)

    assert ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber() != before
    assert not [m for m in sent if m[0] == msg.TORPEDO]

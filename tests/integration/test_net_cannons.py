# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Held cannons in a match: straight ahead with no target, and quiet after the
target is changed."""
import pytest

import App
import loadspacehelper
import TacticalInterfaceHandlers

from engine import host_loop
from engine.appc import projectiles
from engine.appc.weapon_subsystems import PulseWeaponSystem
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import features, messages as msg, weapons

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
    from engine.net.features import cannons
    assert cannons in features.MODULES
    made, episode, pMission = Game(), Episode(), Mission()
    episode.SetCurrentMission(pMission)
    made.SetCurrentEpisode(episode)
    _set_current_game(made)
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Cannons")
    ship = loadspacehelper.CreateShip("Vorcha", region, "Alpha", "")
    ships = [ship]
    for x, name in ((0.0, "Beta"), (10.0, "Gamma")):
        other = loadspacehelper.CreateShip("Galaxy", region, name, "")
        other.SetTranslateXYZ(x, 30.0, 0.0)
        other.UpdateNodeOnly()
        ships.append(other)
    ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    world = type("World", (), {})()
    world.player_ship, world.client = ship, _Client()
    world.own_id = 0x3FFFFFFF
    world.ships = {0x4003FFFF: ships[1], 0x4007FFFF: ships[2]}
    weapons.active = weapons.Weapons(world)
    weapons.listen(pMission)
    cannons.started(world, pMission)

    def run(seconds):
        """The bolts told to the host in the next so many seconds."""
        before = len(world.client.session.sent)
        for _ in range(int(seconds / DT)):
            cannons.tick(world, 0.0, 0.0)
            App.g_kTimerManager._time += DT
            host_loop._advance_weapons(ships, DT)
            host_loop._advance_combat(ships, DT, push_render_data=False)
            host_loop._combat_tick_boundary()
        return [m for m in world.client.session.sent[before:]
                if m[0] == msg.PULSE]

    def button(down):
        TacticalInterfaceHandlers.FireWeapons(
            ship, down, App.ShipClass.WG_TERTIARY)

    run(1.0)
    yield ship, button, run
    cannons.stopped()
    weapons.active = None
    for torpedo in list(projectiles._active):
        projectiles.expire(torpedo)
    App.g_kSetManager.DeleteSet("Cannons")
    _set_current_game(None)


def test_with_no_target_they_fire_ahead_while_held(match):
    ship, button, run = match
    button(1)
    bolts = run(4.0)
    button(0)

    assert len(bolts) >= 6                      # the original: 8
    assert all(m[-1] == 0x01 for m in bolts)    # no target follows
    assert run(3.0) == []


def test_a_change_of_target_stops_them_until_the_next_press(match):
    ship, button, run = match
    ship.SetTarget("Beta")
    button(1)
    assert run(1.5)

    ship.SetTarget("Gamma")
    run(DT)                                     # the volley of that moment
    assert run(3.0) == []
    ship.SetTarget("Beta")
    assert run(3.0) == []

    button(0)
    run(3.0)
    button(1)
    assert run(1.5)


def test_the_cannons_are_the_engines_own_again_after_a_match(match):
    from engine.net.features import cannons
    assert "StartFiring" in PulseWeaponSystem.__dict__
    cannons.stopped()
    assert "StartFiring" not in PulseWeaponSystem.__dict__
    assert "StopFiring" not in PulseWeaponSystem.__dict__

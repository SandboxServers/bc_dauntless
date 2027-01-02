# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Where our ship starts: as the game's own menu script picks a place, up to
100 units either side of the middle and never inside something."""
import math
import random

import App
import loadspacehelper

from engine.net import world
from engine.net.features import maps


def _xyz(ship):
    at = ship.GetWorldLocation()
    return (at.x, at.y, at.z)


def _region(name):
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, name)
    return region


def test_a_start_is_never_inside_another_ship_or_a_planet():
    region = _region("Starts")
    try:
        ours = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
        planet = App.Planet_Create(90.0, "data/models/environment/IcePlanet.nif")
        region.AddObjectToSet(planet, "Big")
        random.seed(1)
        places = [maps.free_place(region, 5.0, ours) for _ in range(200)]
        assert all(math.dist(p, _xyz(planet)) > 95.0 for p in places)
        assert max(abs(c) for p in places for c in p) > 60.0
    finally:
        App.g_kSetManager.DeleteSet("Starts")


def test_where_nothing_is_free_within_100_the_ship_goes_on_outwards():
    region = _region("Full")
    try:
        ours = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
        planet = App.Planet_Create(250.0, "data/models/environment/IcePlanet.nif")
        region.AddObjectToSet(planet, "Huge")
        random.seed(2)
        assert math.hypot(*maps.free_place(region, 5.0, ours)) > 255.0
    finally:
        App.g_kSetManager.DeleteSet("Full")


class _Told:
    state, settings, ships, player = "in game", None, {}, 2

    def __init__(self):
        self.sent = []
        self.events = []
        self.session = self
        self.name = "Alpha"

    def send(self, payload, reliable=True):
        self.sent.append(payload)

    def update(self):
        return []


def test_the_match_starts_our_ship_there():
    region = _region("Start")
    try:
        ours = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
        client = _Told()
        client.settings = type("Settings", (), {"seat": 1, "game_time": 0.0})()
        random.seed(3)
        match = world.World(client, region, ours, 5)
        seen = []
        for _ in range(40):
            match._spawn()
            seen.append(max(map(abs, _xyz(ours))))
        assert max(seen) > 60.0
    finally:
        App.g_kSetManager.DeleteSet("Start")

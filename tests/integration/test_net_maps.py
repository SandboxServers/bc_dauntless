# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A match's planets, suns and asteroids stand where everyone else has them.

The places and sizes are those our server's map data has, which the recorded
listings of the original host agree with.
"""

import json
import math
import os
import sys
from pathlib import Path

import pytest

import App

from engine.appc.sets import SetClass
from engine.net import mission, world
from engine.net.features import maps
from engine.systems import region_hooks
from tests.helpers.fresh_world import _fresh_world

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")

# system number: {body: (place, size as the script gives it)}
BODIES = {
    1: {"Asteroid 1": ((25, -56, -19), None), "Asteroid 54": (None, None)},
    2: {"Planet 1": ((-91, -303, -778), 221), "Planet 2": ((488, 316, -680), 224),
        "Planet 3": ((255, 908, -772), 290)},
    4: {"Star 1": ((-600, 869, -944), None), "Star 2": ((715, -818, 597), None),
        "Star 3": ((-370, -933, 269), None)},
    6: {"Asteroid 1": ((75, -56, -19), None), "Asteroid 2": ((34, 44, -66), None)},
    7: {"Planet 1": ((1750, 0, 0), 150), "Planet 2": ((2250, 0, 1500), 106),
        "Planet 9": ((5750, 0, 0), 112)},
    8: {"Albirea 3": ((200.491, 400.287, -100.749), 150),
        "Sun": ((-70000, 0, 0), 1500)},
    9: {"Poseidon 2": ((542.907, -1340.806, 0), 180),
        "Sun": ((-70000, 0, 0), 2000)},
}


@pytest.mark.parametrize("system", sorted(BODIES))
def test_a_match_region_is_as_its_script_has_it(system):
    _fresh_world()
    before = (App.g_kSystemWrapper, App.Planet_Create, App.Sun_Create,
              App.DamageableObject_Create, SetClass.IsLocationEmptyTG)
    pSet = world.load_region(world.region_name(system))
    for name, (place, size) in BODIES[system].items():
        body = pSet.GetObject(name)
        assert body is not None, name
        if place is not None:
            at = body.GetWorldLocation()
            assert (at.x, at.y, at.z) == pytest.approx(place, abs=0.01), name
        if size is not None:
            assert body.GetRadius() == pytest.approx(size), name
    assert pSet.GetObject("Lyra Station") is None
    assert region_hooks.check_realized(pSet)
    assert before == (App.g_kSystemWrapper, App.Planet_Create, App.Sun_Create,
                      App.DamageableObject_Create, SetClass.IsLocationEmptyTG)


def test_single_player_keeps_the_system_map():
    _fresh_world()
    world.load_region("Multi2")
    _fresh_world()
    import Systems.Albirea.Albirea3 as albirea
    albirea.Initialize()
    pSet = App.g_kSetManager.GetSet("Albirea3")
    assert region_hooks.is_mapped(pSet)
    assert pSet.GetObject("Albirea 3").GetRadius() == pytest.approx(3000)


@pytest.fixture
def match(monkeypatch):
    """A match as far as its regions go, with the course menu's own loading."""
    from engine.net import messages as msg
    from engine.net.features import warp as net_warp

    _fresh_world()
    # A course menu to hang them on; put back as it was afterwards.
    monkeypatch.delitem(sys.modules, "Bridge.HelmMenuHandlers", raising=False)
    import Bridge.HelmMenuHandlers as helm
    helm.CreateMenus()
    maps.started(None, None)
    net_warp._courses(msg.SINGLE_SYSTEMS, net_warp.SINGLE)
    with net_warp._without_their_own_ships():
        net_warp._courses(msg.STATION_SYSTEMS, net_warp.WITH_STATIONS)
    yield net_warp
    maps.stopped()


def _warp_to(name):
    """The region's set, made as a warp there makes it."""
    from engine.appc import warp

    whole = name.startswith("Multi") or name == "Starbase12"
    folder = name if whole else name.rstrip("0123456789")
    warp.ChangeRenderedSetAction("Systems.%s.%s" % (folder, name))._swap()
    return App.g_kSetManager.GetSet(name)


def test_a_systems_region_is_as_its_script_has_it(caplog, match):
    net_warp = match
    assert not [r.getMessage() for r in caplog.records
                if r.name == net_warp.__name__]
    for name, body, place, size in (
            ("Alioth1", "Alioth 1", (0, 1000, 0), 90),
            ("Starbase12", "New Holland", (439.698, 995.849, -50), 400)):
        pSet = _warp_to(name)
        assert not region_hooks.is_mapped(pSet) \
            and region_hooks.check_realized(pSet), name
        planet = pSet.GetObject(body)
        at = planet.GetWorldLocation()
        assert (at.x, at.y, at.z) == pytest.approx(place, abs=0.01), name
        assert planet.GetRadius() == pytest.approx(size), name
    # A ship the host has at a planet's surface is at this one's surface.
    pSet = _warp_to("Starbase12")
    ship = mission.new_ship(pSet, "Galaxy")
    ship.SetTranslateXYZ(439.698 + 400, 995.849, -50)
    planet = pSet.GetObject("New Holland")
    here, there = ship.GetWorldLocation(), planet.GetWorldLocation()
    assert math.dist((here.x, here.y, here.z),
                     (there.x, there.y, there.z)) == pytest.approx(400, abs=0.1)
    # Outside the match again: the engine's own system.
    maps.stopped()
    _fresh_world()
    import Systems.Alioth.Alioth1 as alioth
    alioth.Initialize()
    pSet = App.g_kSetManager.GetSet("Alioth1")
    assert region_hooks.is_mapped(pSet)
    assert pSet.GetObject("Alioth 1").GetRadius() > 90


def _server_regions():
    folder = Path(SERVER_DIR) / "data" / "vanilla-1.1" / "maps"
    return [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_every_body_stands_where_our_server_has_it(match):
    """The server's world, read from its checkout: every planet, sun and
    asteroid of every region, and no planet or sun it has not."""
    from engine.appc.planet import Planet, Sun
    from engine.net.features.maps import ASTEROID_BOUND

    told = _server_regions()
    assert any(r["name"] == "Starbase12" for r in told), \
        "a server without the station systems"
    wrong, bodies = [], 0
    for region in told:
        name = region["name"]
        pSet = _warp_to(name)
        for body in region["bodies"]:
            bodies += 1
            here = pSet.GetObject(body["name"])
            if here is None:
                wrong.append((name, body["name"], "is not there"))
                continue
            at = here.GetWorldLocation()
            if math.dist((at.x, at.y, at.z), body["position"]) > 0.01:
                wrong.append((name, body["name"], "at", (at.x, at.y, at.z)))
            size = here.GetRadius()
            if body["kind"] == "asteroid":
                size = here.GetScale() * ASTEROID_BOUND       # the server's "extent"
            want = body["extent" if body["kind"] == "asteroid" else "radius"]
            if size != pytest.approx(want, abs=0.001):
                wrong.append((name, body["name"], "size", size))
            if body["kind"] == "sun" and here.GetAtmosphereRadius() \
                    not in (0.0, pytest.approx(body["atmosphere"])):
                wrong.append((name, body["name"], "atmosphere",
                              here.GetAtmosphereRadius()))
        known = {b["name"] for b in region["bodies"]}
        wrong += [(name, n, "the server has not")
                  for n, o in pSet._objects.items()
                  if isinstance(o, (Planet, Sun)) and n not in known]
    assert not wrong, "%d wrong: %s" % (len(wrong), wrong[:20])
    print("%d regions, %d bodies" % (len(told), bodies))

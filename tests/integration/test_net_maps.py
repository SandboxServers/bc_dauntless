# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A match's planets, suns and asteroids stand where everyone else has them.

The places and sizes are those our server's map data has, which the recorded
listings of the original host agree with.
"""

import sys

import pytest

import App

from engine.appc.sets import SetClass
from engine.net import world
from engine.systems import region_hooks
from tests.helpers.fresh_world import _fresh_world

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


def test_a_station_system_is_left_as_the_engine_makes_it(caplog, monkeypatch):
    from engine.net import messages as msg
    from engine.net.features import warp as net_warp

    _fresh_world()
    # A course menu to hang them on; put back as it was afterwards.
    monkeypatch.delitem(sys.modules, "Bridge.HelmMenuHandlers", raising=False)
    import Bridge.HelmMenuHandlers as helm
    helm.CreateMenus()
    with net_warp._without_their_own_ships():
        net_warp._courses(msg.STATION_SYSTEMS, net_warp.WITH_STATIONS)
    assert not [r.getMessage() for r in caplog.records
                if r.name == net_warp.__name__]
    for name in ("Vesuvi5", "Vesuvi6"):
        assert region_hooks.is_mapped(App.g_kSetManager.GetSet(name)), name

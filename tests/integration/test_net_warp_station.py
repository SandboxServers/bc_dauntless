# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A warp line through a station, ship or nebula, in a match.

The original: its helm looks 4000 units along the line and turns away from any
ship's sphere (a starbase is one) before it warps. A sphere it is already
inside counts only if the line meets the model.
"""

import math

import pytest

import App

from engine.appc import warp_gates
from engine.net.features import warp as net_warp
from tests.integration.test_net_warp import _Told, _match, game  # noqa: F401

STARBASE, GALAXY = 181.0623, 4.3665     # the sizes of the drawn models
AHEAD = (0.0, 1.0, 0.0)


@pytest.fixture(autouse=True)
def _no_model_test():
    before = warp_gates._ray_collide_hook
    warp_gates.configure_gate_hooks(None)
    yield
    warp_gates.configure_gate_hooks(before)


def _beside(game, y, radius=STARBASE, kind="FedStarbase"):
    """Our ship at the start, and another y units ahead of it."""
    match = _match(game, _Told())
    me = match.player_ship
    me.SetRadius(GALAXY)
    me.SetTranslateXYZ(0.0, 0.0, 0.0)
    me.UpdateNodeOnly()
    import loadspacehelper
    other = loadspacehelper.CreateShip(
        kind, me.GetContainingSet(), "Starbase 12", "")
    other.SetRadius(radius)
    other.SetTranslateXYZ(0.0, y, 0.0)
    other.UpdateNodeOnly()
    return me, other


def _angle_off(way, y):
    """How far the line passes from a point y ahead."""
    return math.dist((0.0, y, 0.0), [w * max(0.0, y * way[1]) for w in way])


def test_a_warp_comes_out_clear_of_the_stations_own_size(game):
    # As the engine sizes the drawn model, no place about it would be empty.
    me, station = _beside(game, 144.0, 296.0)
    assert station.GetScript() == "ships.FedStarbase"
    for _ in range(40):
        net_warp._draw_exit(me.GetContainingSet(), "Player Start", me)
        mark = me.GetContainingSet().GetObject("Player Start").GetWorldLocation()
        off = math.dist((mark.x, mark.y, mark.z), (0.0, 144.0, 0.0))
        assert off > STARBASE + GALAXY


def test_a_station_in_the_line_is_turned_away_from(game):
    me, _ = _beside(game, 500.0)
    way = net_warp.clear_heading(me, AHEAD)
    assert way != AHEAD
    assert _angle_off(way, 500.0) >= STARBASE + GALAXY


def test_a_ship_in_the_line_is_turned_away_from(game):
    me, _ = _beside(game, 60.0, GALAXY, "Galaxy")
    assert net_warp.clear_heading(me, AHEAD) != AHEAD


def test_inside_its_sphere_only_the_model_counts(game):
    me, station = _beside(game, 144.0)
    asked = []

    def hits(ship, start, end):             # a hub of 20 units, hit either way
        asked.append(ship)
        a, b = (start, end) if math.hypot(*start) < 1.0 else (end, start)
        n = math.dist(a, b)
        return _angle_off([(q - p) / n for p, q in zip(a, b)], 144.0) < 20.0

    warp_gates.configure_gate_hooks(hits)
    way = net_warp.clear_heading(me, AHEAD)
    assert way != AHEAD and _angle_off(way, 144.0) >= 20.0
    assert station in asked
    side = (1.0, 0.0, 0.0)                  # inside the sphere, missing the model
    assert net_warp.clear_heading(me, side) == side


def test_inside_its_sphere_and_not_drawn_it_does_not_hold_us(game):
    me, _ = _beside(game, 144.0)
    assert net_warp.clear_heading(me, AHEAD) == AHEAD


def test_a_nebula_in_the_line_is_turned_away_from(game):
    match = _match(game, _Told())
    me = match.player_ship
    me.SetTranslateXYZ(0.0, 0.0, 0.0)
    me.UpdateNodeOnly()
    nebula = App.MetaNebula_Create(0.1, 0.1, 0.1, 100.0, 10.0, "", "")
    nebula.AddNebulaSphere(0.0, 500.0, 0.0, 100.0)
    me.GetContainingSet().AddObjectToSet(nebula, "Cloud")
    assert net_warp.clear_heading(me, AHEAD) != AHEAD

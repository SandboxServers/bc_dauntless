# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Another's ship that warps is seen to fly off before it is out of sight."""

from engine.net import messages as msg
from engine.net.features import warp as net_warp
from tests.integration.test_net_warp import (OTHER, _Told, _match, _other,
                                             _set_of, game)

__all__ = ["game"]          # the fixture


def _warping(game, seconds):
    told = _Told()
    match = _match(game, told)
    told.ships[OTHER] = _other()
    told.events = [("ship", told.ships[OTHER])]
    match.tick(1.0)
    told.said = [net_warp.start_warp(OTHER, "Systems.Albirea.Albirea1",
                                     (1.0, 2.0, 3.0), seconds)]
    match.tick(2.0)
    return told, match, match.ships[OTHER]


def test_it_is_watched_flying_off_and_then_is_gone(game):
    told, match, ship = _warping(game, 5.0)
    assert _set_of(ship) == "Albirea3"
    told.said = [msg.state(OTHER, 10.0, (0.0, 1.0, 0.0), (0.0, 0.0, 1.0),
                           700.0, position=(25.0, 530.0, 0.0))]
    match.tick(4.0)
    assert _set_of(ship) == "Albirea3"
    assert ship.GetWorldLocation().y > 400.0
    match.tick(5.4)
    assert _set_of(ship) == "Albirea3"
    match.tick(2.0 + net_warp.DEPART_S)
    assert _set_of(ship) == net_warp.ELSEWHERE


def test_it_goes_while_our_own_ship_is_lost(game):
    told, match, ship = _warping(game, 5.0)
    match._back_at = float("inf")
    match.tick(2.0 + net_warp.DEPART_S)
    assert _set_of(ship) == net_warp.ELSEWHERE


def test_a_change_of_region_without_a_warp_is_at_once(game):
    told, match, ship = _warping(game, 0.0)
    assert _set_of(ship) == net_warp.ELSEWHERE

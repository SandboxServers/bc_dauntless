# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A warp line through a sun, in a match (Multi7, its sun at x 750).

The original: its helm turns away from a line through a sun before it warps,
and from inside the sun's glow (833 out) it does not warp at all.
"""

import math

from engine.appc import warp, warp_button
from engine.net import features
from engine.net.features import warp as net_warp
from tests.integration.test_net_warp import _Told, _match, _press, _run, game  # noqa: F401

SUN = (750.0, 0.0, 0.0)
DRAWN = 700.0               # touching this destroys a ship
TO = "Systems.Starbase12.Starbase12"


def _misses(here, way, reach):
    off = [b - a for a, b in zip(here, SUN)]
    along = max(0.0, min(4000.0, sum(a * b for a, b in zip(off, way))))
    return math.dist(off, [w * along for w in way]) >= reach


def _on_multi7(game, at):
    client = _Told()
    client.system_index = 7
    match = _match(game, client)
    match.tick(1.0)                     # enters the match, at a place of its choosing
    match.player_ship.SetTranslateXYZ(*at)
    match.player_ship.UpdateNodeOnly()
    ways = []
    warp.configure_warp_vfx(
        enabled=lambda: True, start=lambda way, *a, **k: ways.append(way),
        stop=lambda: None, vantage_of=lambda key: (1.0, 0.4, 0.1))
    return match, ways


def test_a_line_through_the_sun_is_turned_aside(game):
    at = (-400.0, 0.0, 0.0)
    # Where the warp would head of itself: through the sun.
    assert not _misses(at, warp._warp_heading((1.0, 0.4, 0.1), (3.0, 1.2, 0.3)), DRAWN)
    match, ways = _on_multi7(game, at)
    warp.configure_warp_vfx(
        enabled=lambda: True, start=lambda way, *a, **k: ways.append(way),
        stop=lambda: None,
        vantage_of=lambda key: (3.0, 1.2, 0.3) if isinstance(key, str) else (1.0, 0.4, 0.1))
    _press(TO)
    assert _run(match, 10.0, lambda: bool(ways))
    assert _misses(at, ways[0], 833.0 + match.player_ship.GetRadius())


def test_a_clear_line_is_left_as_it_is(game):
    match, _ = _on_multi7(game, (-400.0, 0.0, 0.0))
    assert net_warp.clear_heading(match.player_ship, (0.0, 1.0, 0.0)) == (0.0, 1.0, 0.0)


def test_no_warp_from_inside_the_glow(game):
    match, ways = _on_multi7(game, (0.0, 0.0, 0.0))     # 750 out: outside the ball
    _press(TO)
    _run(match, 2.0)
    assert not ways
    assert match.player_ship.GetWarpEngineSubsystem().GetWarpSequence() is None


def test_a_warp_comes_out_clear_of_the_glow(game):
    match, _ = _on_multi7(game, (-400.0, 0.0, 0.0))
    pSet = match.player_ship.GetContainingSet()
    for _ in range(20):
        net_warp._draw_exit(pSet, "Player Start", match.player_ship)
        at = pSet.GetObject("Player Start").GetWorldLocation()
        assert math.dist((at.x, at.y, at.z), SUN) > 833.0 + match.player_ship.GetRadius()


def test_leaving_the_match_puts_our_own_warp_back(game):
    own = warp._warp_heading, warp_button.engage
    _on_multi7(game, (0.0, 0.0, 0.0))
    assert warp._warp_heading is not own[0]
    features.call("stopped")
    assert (warp._warp_heading, warp_button.engage) == own

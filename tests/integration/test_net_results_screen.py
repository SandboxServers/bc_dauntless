# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""While a round's results are up nobody has a ship, ours included: it leaves
the world and the keys do nothing, until the next round. See test_net_match.py
for what these need."""

from types import SimpleNamespace

import pytest

import App
from engine.appc import ship_death
from engine.appc.top_window import TopWindow_GetTopWindow
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import features, mission, weapons, world
from engine.net.features import match_flow


class _Told:
    """A client that has been told what the test says."""
    state, player = "in game", 2
    settings = SimpleNamespace(seat=1, game_time=0.0, collision_damage=False)

    def __init__(self):
        self.ships, self.events, self.sent = {}, [], []
        self.session = SimpleNamespace(
            name="Ours", send=lambda m, reliable=True: self.sent.append(m))

    def update(self):
        out, self.events = self.events, []
        return out


@pytest.fixture
def region():
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        yield world.load_region("Multi1")
    finally:
        features.call("stopped")
        weapons.active = None
        ship_death.reset()
        TopWindow_GetTopWindow().AllowKeyboardInput(1)
        App.g_kSetManager.ClearRenderedSet()
        _set_current_game(None)


def test_our_ship_goes_with_the_round(region):
    told = _Told()
    new_ship = lambda: mission.new_ship(region, "Galaxy")
    match = world.World(told, region, new_ship(), 3, new_ship)
    match.tick(1.0)
    top = TopWindow_GetTopWindow()
    game = App.Game_GetCurrentGame()

    def tell(now, *events):
        told.events = list(events)
        match.tick(now)

    def in_world():
        return not App.IsNull(region.GetObject("Player"))

    assert in_world()
    tell(2.0, ("match over", 1))
    assert not in_world()
    assert game.GetPlayer().GetContainingSet() is None
    assert not top.IsKeyboardInputAllowed()
    assert App.g_kSetManager.get_explicit_rendered_set() is region
    told.sent.clear()
    tell(60.0, ("match over", 1))
    assert not told.sent

    tell(61.0, ("restart",))
    assert in_world()
    assert match.player_ship.GetContainingSet() is region
    assert game.GetPlayer().GetObjID() == match.player_ship.GetObjID()
    assert top.IsKeyboardInputAllowed()

    # Leaving the match during the results gives the keys back as well.
    tell(70.0, ("match over", 1))
    features.call("stopped")
    assert top.IsKeyboardInputAllowed()


def test_a_burning_ship_goes_too(region):
    told = _Told()
    new_ship = lambda: mission.new_ship(region, "Galaxy")
    match = world.World(told, region, new_ship(), 3, new_ship)
    match.tick(1.0)
    told.events = [("exploding", match.own_id, 9.0)]
    match.tick(2.0)
    told.events = [("match over", 1)]
    match.tick(3.0)
    assert App.IsNull(region.GetObject("Player"))
    told.events = [("restart",)]
    match.tick(4.0)
    assert not App.IsNull(region.GetObject("Player"))
    assert not match.player_ship.IsDying()

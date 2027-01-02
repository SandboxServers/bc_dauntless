# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A player's new ship in a match is at red alert, shields up and weapons on:
the original's multiplayer scripts leave the alert a ship is made with. (The
single-player function that makes ours ends at green.)"""
import App

from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import mission, world


def _state(ship):
    return (ship.GetAlertLevel(), bool(ship.GetShields().IsOn()),
            bool(ship.GetPhaserSystem().IsOn()),
            bool(ship.GetTorpedoSystem().IsOn()))


def test_a_new_ship_and_the_next_one_are_at_red_alert():
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        region = world.load_region("Multi1")
        up = (App.ShipClass.RED_ALERT, True, True, True)
        first = mission.new_ship(region, "Sovereign")
        assert _state(first) == up
        first.SetAlertLevel(App.ShipClass.GREEN_ALERT)
        assert _state(mission.new_ship(region, "Sovereign")) == up
    finally:
        _set_current_game(None)

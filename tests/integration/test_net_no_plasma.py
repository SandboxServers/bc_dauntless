# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A player's ship in a match carries no phased plasma: the game's multiplayer
scripts take it out of every new ship."""
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import mission, world


def _types(ship):
    tubes = ship.GetTorpedoSystem()
    return [tubes.GetAmmoType(i).GetAmmoName()
            for i in range(tubes.GetNumAmmoTypes())]


def test_a_new_sovereign_has_photons_and_quantums_only():
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        ship = mission.new_ship(world.load_region("Multi1"), "Sovereign")
        assert _types(ship) == ["Photon", "Quantum"]
    finally:
        _set_current_game(None)

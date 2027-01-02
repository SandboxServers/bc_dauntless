# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""In the starbase mission each player's game says that the starbase is gone,
once it has burnt out. The message is the one original clients sent."""
import pytest

from engine.net.features import match_flow

GONE = bytes.fromhex("3804000000")
STARBASE = 0x3FFFFFFF


class _Told:
    state, player = "in game", 2
    settings = type("Settings", (), {"seat": 1, "game_time": 0.0})()

    def __init__(self, species, mission):
        self.events, self.sent, self.ships = [], [], {}
        self.session = type("Session", (), {
            "name": "Ours",
            "send": lambda _, m, reliable=True: self.sent.append(m)})()
        self.wrecks = {STARBASE: type("Told", (), {"species": species})()}
        match_flow.state(self).starbase = mission == "Mission5"

    def update(self):
        out, self.events = self.events, []
        return out


@pytest.mark.parametrize("species, mission, said", [
    (30, "Mission5", [GONE]),
    (30, "Mission1", []),
    (5, "Mission5", []),
])
def test_the_starbase_is_told_as_gone_once_it_has_burnt_out(species, mission,
                                                            said):
    told = _Told(species, mission)
    flying = type("World", (), {"client": told})()
    match_flow.EVENTS["exploding"](flying, ("exploding", STARBASE, 5.0))
    for now in (10.0, 14.9):
        match_flow.watch(flying, now)
    assert told.sent == []
    for now in (15.1, 16.0):
        match_flow.watch(flying, now)
    assert [m for m in told.sent if m[0] == 0x38] == said

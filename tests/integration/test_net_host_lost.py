# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The host goes away during a match: out of the round, and told why."""
from engine.net import mission
from engine.net.features import screens


class _Panel:
    error = None

    def open(self, error=""):
        self.error = error


class _Pause:
    is_open = False

    def toggle(self):
        self.is_open = not self.is_open


class _Client:
    state, reason = "closed", "the host closed the connection"
    left = False

    def leave(self):
        self.left = True


class _World:
    def __init__(self):
        self.client, self.ships, self.removed = _Client(), {5: "them"}, []

    def tick(self, now):
        pass

    def _remove(self, object_id):
        self.removed.append(self.ships.pop(object_id))


def test_a_lost_host_leaves_the_round_and_says_why(monkeypatch):
    panel, pause, world = _Panel(), _Pause(), _World()
    monkeypatch.setattr(screens, "_menu", (panel, pause))
    monkeypatch.setattr(mission, "_world", world)

    mission.tick()

    assert mission._world is None
    assert world.removed == ["them"] and world.client.left
    assert pause.is_open
    assert panel.error == ("Lost the connection to the server. "
                           "The server closed the connection.")
    panel.error = None
    mission.tick()                      # once, not every tick
    assert panel.error is None

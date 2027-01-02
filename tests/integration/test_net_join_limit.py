# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""How long a client waits at a host's door: as long as the original's, about
45.6 seconds."""

from engine.net import mission
from engine.ui.join_server_panel import JoinServerPanel


class _Waiting:
    state, reason, left = "connecting", "", False

    def update(self):
        return []

    def leave(self):
        self.left = True


def test_the_join_screen_waits_as_long_as_the_original():
    now, client = [0.0], _Waiting()
    panel = JoinServerPanel(
        connect=lambda *_: client, on_joined=lambda *_: None,
        ships=lambda: [("Galaxy", "Galaxy")], clock=lambda: now[0],
        initial=lambda: {"address": "127.0.0.1:22101", "name": "Player",
                         "ship": "Galaxy", "password": ""})
    panel.open()
    panel.dispatch_event("join")
    now[0] = 45.4
    panel.render_payload()
    assert panel.connecting and not client.left
    now[0] = 45.8
    panel.render_payload()
    assert not panel.connecting and client.left
    assert mission.JOIN_LIMIT_S == 45.6

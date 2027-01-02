# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Ending the program in a match says goodbye to the server, whichever way it
ends: Exit Program, the window closed, or an exception out of the loop."""

from types import SimpleNamespace

import pytest

from engine import host_loop, renderer
from engine.net import mission
from tests.helpers import bc_assets

MISSION = "Custom.Tutorial.Episode.M1Basic.M1Basic"


class Connection:
    state = "in game"

    def leave(self):
        self.state = "closed"


@pytest.mark.parametrize("way", ["menu", "window", "exception"])
def test_ending_the_program_leaves_the_server(way, monkeypatch):
    if not (bc_assets.GAME_ROOT / "data").is_dir():
        pytest.skip("BC assets not available")
    monkeypatch.setenv("OPEN_STBC_HOST_HEADLESS", "1")
    connection = Connection()
    real_frame, real_close = renderer.frame, renderer.should_close
    ending, joining = [], []

    def frame():
        real_frame()
        if ending:
            ending.append("after")
            return
        ending.append(way)
        # A match is on, and the join screen is still making a connection
        # (nothing listens on that port).
        monkeypatch.setattr(mission, "_world", SimpleNamespace(
            client=connection, tick=lambda now: None))
        joining.append(mission.connect("127.0.0.1:24164", "Kirk"))
        if way == "exception":
            raise ZeroDivisionError
        if way == "menu":
            for name in ("is_open", "quit_requested"):
                monkeypatch.setattr(host_loop._PauseMenuController, name,
                                    property(lambda self: True))

    monkeypatch.setattr(renderer, "frame", frame)
    monkeypatch.setattr(renderer, "should_close",
                        lambda: ending[:1] == ["window"] or real_close())
    if way == "exception":
        with pytest.raises(ZeroDivisionError):
            host_loop.run(MISSION, max_ticks=600)
    else:
        assert host_loop.run(MISSION, max_ticks=600) == 0
    assert len(ending) < 5                      # it did end that way
    assert connection.state == "closed"
    assert joining[0].state == "closed"
    assert not mission.running()

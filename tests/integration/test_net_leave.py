# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Leaving a match from the Esc menu, as the original's Disconnect button does:
the server gets a goodbye and the player is back where they were.

The server test needs DAUNTLESS_TEST_SERVER_DIR (an openbc-server checkout);
DAUNTLESS_TEST_SERVER_BIN names another binary than its build's.
"""

import json
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import App
from engine.appc import ship_death
from engine.net import mission
from engine.net.features import match_flow, screens
from engine.ui.pause_menu import default_pause_menu

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24180


def _menu():
    menu = default_pause_menu(on_exit=lambda: None,
                              on_configuration=lambda: None,
                              on_resume=lambda: None,
                              on_join_server=lambda: None)
    screens.add_to_menu(menu)
    return menu


def _shown(menu):
    menu.invalidate()
    script = menu.render_payload()
    return json.loads(script[len("setPauseMenu("):-len(");")])


def test_a_match_has_a_way_out_and_no_pause_in_its_title(monkeypatch):
    swapped = []
    monkeypatch.setattr(screens, "_controller",
                        SimpleNamespace(swap_mission=swapped.append))
    monkeypatch.setattr(screens, "_before", "Some.Mission")
    menu = _menu()

    alone = _shown(menu)
    assert alone["title"] == "Game Paused"
    assert "disconnect" not in [row["action"] for row in alone["items"]]
    assert not menu.dispatch_event("disconnect") and not swapped

    monkeypatch.setattr(mission, "_world", object())
    in_match = _shown(menu)
    actions = [row["action"] for row in in_match["items"]]
    assert in_match["title"] == "Multiplayer"
    assert actions.index("disconnect") == actions.index("join-server-open") + 1
    assert menu.dispatch_event("disconnect")
    assert swapped == ["Some.Mission"]


@pytest.fixture
def server(tmp_path):
    if not SERVER_DIR:
        pytest.skip("DAUNTLESS_TEST_SERVER_DIR is not set")
    root = Path(SERVER_DIR)
    binary = os.environ.get("DAUNTLESS_TEST_SERVER_BIN") or str(next(
        root.glob("build*/openbc-server.exe" if os.name == "nt"
                  else "build*/openbc-server")))
    log = tmp_path / "s.log"
    proc = subprocess.Popen(
        [binary, "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(log),
         "-m", "Multiplayer.Episode.Mission1.Mission1"],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    assert proc.poll() is None, "server did not start"
    yield log
    proc.kill()
    proc.wait()


def test_disconnect_says_goodbye_and_goes_back(server, monkeypatch):
    pytest.importorskip("_dauntless_host")
    from tests.host.test_quickbattle_boot import _fresh_quickbattle_loader

    _hl, controller = _fresh_quickbattle_loader(monkeypatch)
    controller.session = controller.loader.load_quickbattle()
    panels = []
    join, choice = screens.register(
        SimpleNamespace(register=panels.append), controller,
        SimpleNamespace(close=lambda: None))
    menu = _menu()
    try:
        # What the join screen does once it is in.
        join._on_joined(mission.join("127.0.0.1:%d" % PORT, "Leaver"),
                        "Galaxy")
        controller._drain_pending_swap()
        assert mission.running()
        assert controller.session.mission_name == mission.MODULE

        assert menu.dispatch_event("disconnect")
        controller._drain_pending_swap()

        assert not mission.running()
        assert controller.session.mission_name == "QuickBattle"
        assert controller.session.player is not None
        end = time.monotonic() + 5
        while "graceful disconnect" not in server.read_text(errors="replace"):
            assert time.monotonic() < end, "the server heard no goodbye"
            time.sleep(0.1)

        # A second match in the same run of the game: die, be scored, fly again.
        join._on_joined(mission.join("127.0.0.1:%d" % PORT, "Leaver"),
                        "Galaxy")
        controller._drain_pending_swap()
        match = mission._world
        client = match.client

        def until(done, seconds=60):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "timed out"
                mission.tick()
                ship_death.advance(0.01)
                time.sleep(0.01)

        until(lambda: match.own_id)
        first = match.own_id
        settle = time.monotonic() + 1.0
        until(lambda: time.monotonic() > settle)
        key = App.TGEvent_Create()
        key.SetEventType(App.ET_INPUT_SELF_DESTRUCT)
        key.SetDestination(
            App.TacticalControlWindow_GetTacticalControlWindow())
        App.g_kEventManager.AddEvent(key)
        scores = match_flow.state(client).scores
        until(lambda: client.player in scores
              and scores[client.player].deaths == 1)
        until(choice.is_open)
        choice.dispatch_event("ship:Galaxy")
        until(lambda: match.own_id != first)
        assert match.player_ship is not None and mission.running()
    finally:
        mission.shutdown()

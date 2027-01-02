# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The Esc menu does not stop a match: the world runs on and we go on
speaking, or the host drops us after 45 s. Alone it still pauses.

The server test needs DAUNTLESS_TEST_SERVER_DIR (an openbc-server checkout);
DAUNTLESS_TEST_SERVER_BIN names another binary than its build's. It takes a
minute, as the host's patience does.
"""

import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import App
import loadspacehelper

from engine import host_loop, paths
from engine.core.loop import GameLoop
from engine.net import features, messages as msg, mission, ship_state, world
from engine.net.client import Client
from engine.net.session import Session
from tests.helpers import host_frame_fight as frames

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24151


@pytest.fixture
def region():
    return world.load_region("Multi1")


def _frames(monkeypatch, region):
    ship = loadspacehelper.CreateShip("Galaxy", region, "Player", "")
    ctx = frames.headless_context(monkeypatch, SimpleNamespace(player=ship),
                                  GameLoop())
    return ship, ctx


def test_the_menu_pauses_alone_and_not_in_a_match(monkeypatch):
    pause = host_loop._PauseMenuController()
    pause.toggle()
    assert pause.sim_frozen
    monkeypatch.setattr(mission, "_world", object())
    assert pause.is_open and not pause.sim_frozen
    pause.set_external_freeze(True)
    assert pause.sim_frozen


def test_a_match_goes_on_under_the_menu(monkeypatch, region):
    ship, ctx = _frames(monkeypatch, region)
    ticks, released = [], []
    match = SimpleNamespace(tick=ticks.append,
                            client=SimpleNamespace(state="in game"))
    monkeypatch.setattr(mission, "_world", match)
    monkeypatch.setattr(App.g_kInputManager, "OnKeyUp", released.append)
    ctx.player_control.impulse_level = 9
    frames.drive(ctx, (1,), 30)
    ctx.pause.toggle()
    before, at = len(ticks), ship.GetWorldLocation().y
    frames.drive(ctx, (1,), 60)
    assert len(ticks) == before + 60            # the line is still served
    assert ship.GetWorldLocation().y > at       # and the ship flies on
    # The triggers are let go, once: their release would not be seen.
    assert released.count(App.WC_F) == released.count(App.WC_LBUTTON) == 1


def test_the_menu_still_pauses_a_game_of_our_own(monkeypatch, region):
    ship, ctx = _frames(monkeypatch, region)
    ctx.player_control.impulse_level = 9
    frames.drive(ctx, (1,), 30)
    ctx.pause.toggle()
    at = ship.GetWorldLocation().y
    assert all(r[6] == 0 for r in frames.drive(ctx, (1,), 30))  # no ticks
    assert ship.GetWorldLocation().y == at


@pytest.fixture
def server(tmp_path):
    root = Path(SERVER_DIR)
    binary = os.environ.get("DAUNTLESS_TEST_SERVER_BIN") or str(next(
        root.glob("build*/openbc-server.exe" if os.name == "nt"
                  else "build*/openbc-server")))
    proc = subprocess.Popen(
        [binary, "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log")],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield PORT
    proc.kill()
    proc.wait()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_the_host_keeps_a_player_who_is_in_the_menu(server, monkeypatch,
                                                    region):
    def client(name):
        c = Client(Session("127.0.0.1", server, name), paths.game_root())
        c.open()
        return c

    ours, theirs = client("Ours"), client("Theirs")
    end = time.monotonic() + 30
    while not ours.state == theirs.state == "in game":
        assert time.monotonic() < end, "did not get in"
        ours.events = ours.update()
        theirs.update()
        time.sleep(0.01)
    ship, ctx = _frames(monkeypatch, region)
    match = world.World(ours, region, ship, 3)
    monkeypatch.setattr(mission, "_world", match)
    # Only a player with a ship is sent where the others are.
    seat = theirs.settings.seat
    theirs.session.send(msg.create_ship(msg.ShipCreate(
        msg.first_ship_id(seat), 3, (200.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0),
        0.0, "Theirs", "Multi1", seat=seat, player=theirs.player,
        systems=ship_state.fresh_systems(
            loadspacehelper.CreateShip("Galaxy", region, "Theirs", "")))))
    moved = []

    def run(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            frames.drive(ctx, (1,), 1)
            moved.extend((time.monotonic(), e[1].position)
                         for e in theirs.update() if e[0] == "moved")
            time.sleep(1.0 / 60.0)

    try:
        ctx.player_control.impulse_level = 2
        run(2)
        ctx.pause.toggle()
        opened = time.monotonic()
        run(55)                                 # the host's limit is 45 s
        assert mission.running() and ours.state == "in game", ours.reason
        assert ours.player not in theirs.session.gone
        late = [p for when, p in moved if when > opened + 50]
        assert late and late[-1] != late[0]     # the other still sees us fly
    finally:
        mission.shutdown()
        features.call("stopped")
        theirs.leave()

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Self-destruct in a match: the game's key ends our ship at the host, and we
fly again as soon as it has burnt out. See test_net_match.py for what these
need."""

import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import App
from engine import paths
from engine.appc import ship_death
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import features, mission, weapons, world
from engine.net.client import Client
from engine.net.features import self_destruct
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
SERVER_BIN = os.environ.get("DAUNTLESS_TEST_SERVER_BIN", "")
PORT = 24155
ASK = bytes([0x13])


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
    current = Mission()
    episode.SetCurrentMission(current)
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        yield world.load_region("Multi1"), current
    finally:
        features.call("stopped")
        weapons.active = None
        ship_death.reset()
        _set_current_game(None)


def _press():
    """The key, as the game's keyboard binding delivers it."""
    event = App.TGEvent_Create()
    event.SetEventType(App.ET_INPUT_SELF_DESTRUCT)
    event.SetDestination(App.TacticalControlWindow_GetTacticalControlWindow())
    App.g_kEventManager.AddEvent(event)


def _match(client, pSet, current):
    new_ship = lambda: mission.new_ship(pSet, "Galaxy")
    match = world.World(client, pSet, new_ship(), 3, new_ship)
    return match


def test_the_key_asks_the_host(region):
    pSet, current = region
    told = _Told()
    match = _match(told, pSet, current)
    assert self_destruct in features.MODULES
    self_destruct.started(match, current)
    _press()
    assert ASK not in told.sent             # no ship of ours yet
    match.tick(1.0)
    _press()
    assert told.sent.count(ASK) == 1

    # The host ends it: nothing more to ask, and back when it has burnt out.
    first = match.own_id
    told.events = [("exploding", first, 6.0)]
    match.tick(2.0)
    _press()
    assert told.sent.count(ASK) == 1
    match.tick(2.0 + 5.9)
    assert match.own_id == first
    match.tick(2.0 + 6.2)
    assert match.own_id == first + world.NUMBER_STEP

    features.call("stopped")
    _press()
    assert told.sent.count(ASK) == 1


@pytest.fixture
def server(tmp_path):
    root = Path(SERVER_DIR)
    binary = SERVER_BIN or str(next(root.glob(
        "build*/openbc-server.exe" if os.name == "nt"
        else "build*/openbc-server")))
    proc = subprocess.Popen(
        [binary, "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log"),
         "-m", "Multiplayer.Episode.Mission1.Mission1"],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield PORT
    proc.kill()
    proc.wait()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_a_self_destruct_through_a_server(server, region):
    pSet, current = region
    ours = Client(Session("127.0.0.1", server, "Ours"), paths.game_root())
    ours.open()

    def until(done, *pump, limit=30):
        end = time.monotonic() + limit
        while not done():
            assert time.monotonic() < end, "timed out"
            for one in pump:
                one()
            ship_death.advance(0.01)
            time.sleep(0.01)

    until(lambda: ours.state == "in game", ours.update)
    match = _match(ours, pSet, current)
    features.call("started", match, current)
    tick = lambda: match.tick(time.monotonic())
    until(lambda: match.own_id, tick)
    first = match.own_id
    settle = time.monotonic() + 1.0
    until(lambda: time.monotonic() > settle, tick)
    _press()
    until(lambda: match._back_at is not None, tick)
    # Killed by the host, and counted as one death with no kill.
    from engine.net.features import match_flow
    scores = match_flow.state(ours).scores
    until(lambda: ours.player in scores and scores[ours.player].deaths == 1, tick)
    assert scores[ours.player].kills == 0
    until(lambda: match.own_id != first, tick, limit=40)
    assert match._back_at is None
    ours.leave()

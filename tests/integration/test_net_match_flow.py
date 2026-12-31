"""Rounds in the engine, and against a real server: see test_net_match.py for
what these need. The server one waits out a one-minute round."""

import math
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import paths
from engine.net import messages as msg, weapons, world
from engine.net.client import Client
from engine.net.features import match_flow
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24160


class _Told:
    """A client that has been told what the test says."""
    state, player = "in game", 2
    settings = SimpleNamespace(seat=1, game_time=0.0)

    def __init__(self):
        self.ships, self.events, self.sent = {}, [], []
        self.session = SimpleNamespace(
            name="Ours", send=lambda m, reliable=True: self.sent.append(m))

    def update(self):
        out, self.events = self.events, []
        return out


def test_a_round_ends_and_the_next_brings_a_fresh_ship():
    from engine.appc import ship_death
    from engine.core.game import Episode, Game, Mission, _set_current_game
    from engine.net import mission

    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    region = world.load_region("Multi1")

    def new_ship():
        return mission.new_ship(region, "Galaxy")

    try:
        told = _Told()
        match = world.World(told, region, new_ship(), 3, new_ship)
        match.tick(1.0)
        other = msg.ShipCreate(0x4003FFFF, 3, (0.0, 20.0, 0.0),
                               (1.0, 0.0, 0.0, 0.0), 0.0, "Kirk", "Multi1",
                               player=3)
        told.events = [("ship", other)]
        match.tick(1.1)
        first, ship = match.own_id, match.player_ship

        told.events = [("match over", 1)]
        match.tick(2.0)
        told.sent.clear()
        match.tick(100.0)
        assert not match.ships and not told.sent and weapons.active is None

        told.events = [("restart",)]
        match.tick(101.0)
        assert match.own_id == first + world.NUMBER_STEP
        assert match.player_ship.GetObjID() != ship.GetObjID()
        assert not match.player_ship.IsDying()
        assert weapons.active is match.weapons
        assert msg.parse_create(told.sent[0]).object_id == match.own_id
        match.tick(101.2)
        assert told.sent[-1][0] == msg.STATE_UPDATE
    finally:
        weapons.active = None
        ship_death.reset()
        _set_current_game(None)


@pytest.fixture
def server(tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log"),
         "-m", "Multiplayer.Episode.Mission2.Mission2",
         "--time-limit", "1", "--restart-after", "5"],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield PORT
    proc.kill()
    proc.wait()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_a_team_round_through_a_server(server, monkeypatch):
    from engine.appc import ship_death
    from engine.core.game import Episode, Game, Mission, _set_current_game
    from engine.net import mission

    monkeypatch.delenv("DAUNTLESS_TEAM", raising=False)

    def client(name):
        c = Client(Session("127.0.0.1", server, name), paths.game_root())
        c.open()
        return c

    def until(done, *pumps, limit=30):
        end = time.monotonic() + limit
        while not done():
            assert time.monotonic() < end, "timed out"
            for pump in pumps:
                pump()
            time.sleep(0.01)

    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    region = world.load_region("Multi1")

    def new_ship():
        return mission.new_ship(region, "Galaxy")

    try:
        ours, theirs = client("Ours"), client("Theirs")
        until(lambda: ours.state == theirs.state == "in game",
              ours.update, theirs.update)
        match = world.World(ours, region, new_ship(), 3, new_ship)
        match_flow.started(match, None)
        mine, other = match_flow.state(ours), match_flow.state(theirs)
        assert mine.team_mode and mine.minutes == 1 and mine.team is not None

        def tick():
            match.tick(time.monotonic())

        until(lambda: other.teams.get(ours.player) == mine.team
              and match.own_id in theirs.ships, tick, theirs.update)
        assert ours.players[theirs.player] == "Theirs"
        first = match.own_id

        ours.session.send(bytes([0x13]))            # self-destruct
        until(lambda: other.scores.get(ours.player) is not None
              and other.scores[ours.player].deaths == 1, tick, theirs.update)
        assert any("was destroyed" in n for n in other.notices())

        until(lambda: mine.over == 1, tick, theirs.update, limit=90)
        until(lambda: mine.rounds == 1, tick, theirs.update)
        until(lambda: match.own_id > first and match.own_id in theirs.ships
              and other.teams.get(ours.player) == mine.team,
              tick, theirs.update)
        assert not match.player_ship.IsDying()
        assert mine.over is None and mine.time_left() > 40

        theirs.leave()
        until(lambda: theirs.player in ours.session.gone, tick)
        ours.leave()
    finally:
        weapons.active = None
        ship_death.reset()
        _set_current_game(None)

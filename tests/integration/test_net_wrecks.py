# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Dead hulls in a match: gone when the host's burning time is over, gone with
the round, and never in the way of the captain's next ship. See
test_net_match.py for what these need; the server one waits out a one-minute
round."""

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
from engine.net import features, messages as msg, mission, ship_state, weapons, world
from engine.net.client import Client
from engine.net.features import match_flow
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24150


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


@pytest.fixture
def region():
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        yield world.load_region("Multi1")
    finally:
        features.call("stopped")
        weapons.active = None
        ship_death.reset()
        _set_current_game(None)


def _kirk(object_id):
    return msg.ShipCreate(object_id, 3, (0.0, 200.0, 0.0), (1.0, 0.0, 0.0, 0.0),
                          0.0, "Kirk", "Multi1", player=3)


def _there(region, name):
    return not App.IsNull(region.GetObject(name))


def test_wrecks_go(region):
    told = _Told()
    new_ship = lambda: mission.new_ship(region, "Galaxy")
    match = world.World(told, region, new_ship(), 3, new_ship)
    match.tick(1.0)

    def tell(now, *events):
        told.events = list(events)
        match.tick(now)

    # Gone when the host's time for the burning is over, not before.
    tell(1.1, ("ship", _kirk(0x4007FFFF)))
    assert match.ships[0x4007FFFF].GetName() == "Kirk"
    tell(2.0, ("exploding", 0x4007FFFF, 9.5))
    tell(11.0)
    assert _there(region, "Kirk")
    tell(11.6)
    assert not _there(region, "Kirk")

    # The next ship has the name, even if it comes while the last still burns.
    tell(12.0, ("ship", _kirk(0x4008007F)))
    tell(13.0, ("exploding", 0x4008007F, 9.5))
    tell(14.0, ("ship", _kirk(0x400800FF)))
    assert match.ships[0x400800FF].GetName() == "Kirk"
    assert not _there(region, "Kirk 2")
    tell(30.0)                          # the old time running out takes nothing
    assert _there(region, "Kirk")

    # A round's end and the restart leave no hull, burnt out or still burning.
    tell(31.0, ("exploding", 0x400800FF, 9.5))
    ship_death.advance(20.0)
    tell(32.0, ("match over", 1))
    assert not _there(region, "Kirk")
    tell(33.0, ("restart",))
    tell(34.0, ("ship", _kirk(0x4008017F)))
    tell(35.0, ("exploding", 0x4008017F, 9.5))
    tell(36.0, ("restart",))
    assert not _there(region, "Kirk")


@pytest.fixture
def server(tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log"),
         "-m", "Multiplayer.Episode.Mission1.Mission1",
         "--time-limit", "1", "--restart-after", "5"],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield PORT
    proc.kill()
    proc.wait()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_wrecks_go_through_a_server(server, region):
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
            ship_death.advance(0.01)
            time.sleep(0.01)

    new_ship = lambda: mission.new_ship(region, "Galaxy")
    ours, theirs = client("Ours"), client("Theirs")
    until(lambda: ours.state == theirs.state == "in game",
          ours.update, theirs.update)
    match = world.World(ours, region, new_ship(), 3, new_ship)
    match_flow.started(match, None)

    def tick():
        match.tick(time.monotonic())

    def spawn(ship_id):
        theirs.session.send(msg.create_ship(msg.ShipCreate(
            ship_id, 3, (0.0, 200.0, 0.0), (1.0, 0.0, 0.0, 0.0), 0.0,
            "Theirs", "Multi1", seat=theirs.settings.seat, player=theirs.player,
            systems=ship_state.fresh_systems(match.player_ship))))
        until(lambda: ship_id in match.ships, tick, theirs.update)

    first = msg.first_ship_id(theirs.settings.seat)
    spawn(first)
    theirs.session.send(bytes([0x13]))              # self-destruct
    until(lambda: first not in match.ships, tick, theirs.update)
    assert _there(region, "Theirs")
    until(lambda: not _there(region, "Theirs"), tick, theirs.update)

    second = first + world.NUMBER_STEP
    spawn(second)
    assert match.ships[second].GetName() == "Theirs"
    theirs.session.send(bytes([0x13]))
    until(lambda: second not in match.ships, tick, theirs.update)
    assert _there(region, "Theirs")

    mine = match_flow.state(ours)
    until(lambda: mine.rounds == 1, tick, theirs.update, limit=90)
    assert not _there(region, "Theirs")
    spawn(second + world.NUMBER_STEP)
    assert match.ships[second + world.NUMBER_STEP].GetName() == "Theirs"
    theirs.leave()
    ours.leave()

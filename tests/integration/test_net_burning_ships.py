# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A destroyed ship goes on moving while it burns: a watched one turns as its
captain says, and our own is still told to the host. See test_net_match.py for
what these need."""

import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import paths
from engine.appc import ship_death
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import features, messages as msg, mission, ship_state, weapons, world
from engine.net.client import Client
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
SERVER_BIN = os.environ.get("DAUNTLESS_TEST_SERVER_BIN", "")
PORT = 24156
THEIRS = 0x4007FFFF


class _Session:
    """The host's messages, as the test hands them over."""
    state, player, name, reason = "connected", 2, "Ours", ""

    def __init__(self):
        self.queued, self.sent, self.names, self.gone = [], [], {}, set()

    def update(self):
        out, self.queued = self.queued, []
        return out

    def send(self, message, reliable=True):
        self.sent.append(message)


@pytest.fixture
def match():
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        region = world.load_region("Multi1")
        session = _Session()
        client = Client(session, None)
        client.state = "in game"
        client.settings = SimpleNamespace(seat=1, game_time=0.0,
                                          collision_damage=False)
        new_ship = lambda: mission.new_ship(region, "Galaxy")
        yield world.World(client, region, new_ship(), 3, new_ship), session
    finally:
        features.call("stopped")
        weapons.active = None
        ship_death.reset()
        _set_current_game(None)


def _exploding(object_id, seconds):
    from engine.net.codec import Writer
    told = Writer().u8(msg.PYTHON_EVENT).i32(0x8129).i32(0x0080004E) \
        .i32(0).i32(object_id).i32(0).f32(seconds).bytes()
    assert msg.parse_exploding(told) == (object_id, seconds)
    return told


def test_a_watched_wreck_turns_on(match):
    match, session = match
    match.tick(1.0)
    theirs = msg.ShipCreate(THEIRS, 3, (0.0, 200.0, 0.0), (1.0, 0.0, 0.0, 0.0),
                            7.0, "Kirk", "Multi1", player=3)
    match.client.ships[THEIRS] = theirs
    match._make(theirs)
    pShip = match.ships[THEIRS]
    session.queued = [_exploding(THEIRS, 9.0)]
    match.tick(2.0)
    assert THEIRS not in match.ships

    session.queued = [msg.state(THEIRS, 3.0, (1.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                                7.0, position=(5.0, 210.0, 0.0))]
    match.tick(2.5)
    assert pShip.GetWorldForwardTG().x == pytest.approx(1.0, abs=0.02)
    assert pShip.GetWorldLocation().y == pytest.approx(210.0, abs=0.1)
    assert pShip.GetVelocityTG().x == pytest.approx(7.0, abs=0.2)


def test_our_burning_ship_is_still_told(match):
    match, session = match
    match.tick(1.0)
    session.queued = [_exploding(match.own_id, 6.0)]
    match.tick(2.0)
    first, ours = match.own_id, match.player_ship

    def told():
        return [msg.parse_state(m).object_id for m in session.sent
                if m[0] == msg.STATE_UPDATE]

    session.sent.clear()
    for step in range(1, 11):
        match.tick(2.0 + step * 0.2)
    assert told() == [first] * 10
    session.sent.clear()
    match.tick(2.0 + 6.05)              # burnt out, not yet back
    assert not told() and match.player_ship is ours
    match.tick(2.0 + 6.2)
    assert match.own_id != first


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
def test_burning_ships_through_a_server(server, match):
    """The host passes on what a burning ship's captain says, both ways."""
    alone, _ = match                    # for its region and its ship maker
    pSet, new_ship = alone.set, alone.new_ship

    def client(name):
        c = Client(Session("127.0.0.1", server, name), paths.game_root())
        c.open()
        return c

    def until(done, *pump, limit=30):
        end = time.monotonic() + limit
        while not done():
            assert time.monotonic() < end, "timed out"
            for one in pump:
                one()
            time.sleep(0.01)

    ours, theirs = client("Ours"), client("Theirs")
    until(lambda: ours.state == theirs.state == "in game",
          ours.update, theirs.update)
    match = world.World(ours, pSet, new_ship(), 3, new_ship)
    tick = lambda: match.tick(time.monotonic())
    first = msg.first_ship_id(theirs.settings.seat)
    theirs.session.send(msg.create_ship(msg.ShipCreate(
        first, 3, (0.0, 200.0, 0.0), (1.0, 0.0, 0.0, 0.0), 0.0, "Theirs",
        "Multi1", seat=theirs.settings.seat, player=theirs.player,
        systems=ship_state.fresh_systems(match.player_ship))))
    until(lambda: first in match.ships, tick, theirs.update)
    pShip = match.ships[first]

    theirs.session.send(bytes([0x13]))
    until(lambda: first not in match.ships, tick, theirs.update)
    began = time.monotonic()

    def burning_turns():
        theirs.session.send(msg.state(
            first, theirs.settings.game_time + time.monotonic() - began + 60.0,
            (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0,
            position=(0.0, 200.0, 0.0)), reliable=False)

    until(lambda: pShip.GetWorldForwardTG().x > 0.98,
          burning_turns, tick, theirs.update, limit=4)

    until(lambda: match.own_id in theirs.ships, tick, theirs.update)
    ours.session.send(bytes([0x13]))
    until(lambda: match._back_at is not None, tick, theirs.update)
    # Carried on by hand, as a drifting hulk: the other player sees it go.
    own = match.own_id
    until(lambda: own in theirs.wrecks, theirs.update)
    start = match.player_ship.GetWorldLocation().x
    moved = [0.0]

    def drift():
        moved[0] += 0.1
        here = match.player_ship.GetWorldLocation()
        match.player_ship.SetTranslateXYZ(start + moved[0], here.y, here.z)
        match.player_ship.UpdateNodeOnly()

    until(lambda: theirs.wrecks[own].position[0] > start + 10.0,
          drift, tick, theirs.update, limit=4)
    theirs.leave()
    ours.leave()

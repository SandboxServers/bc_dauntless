"""Our collisions in a match: found by the engine, told to the host.

The server test needs DAUNTLESS_TEST_SERVER_DIR, as test_net_match does.
"""

import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import App
import loadspacehelper

from engine import paths
from engine.appc import collisions as engine_collisions
from engine.core.game import Mission
from engine.net import messages as msg, ship_state, world
from engine.net.client import Client
from engine.net.codec import Reader
from engine.net.features import collisions
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24120


@pytest.fixture
def region():
    return world.load_region("Multi1")


@pytest.fixture
def plugged():
    yield lambda match: collisions.started(match, Mission())
    collisions.stopped()


RADIUS = 4.0      # with no model drawn a ship has none, and meets nothing


def _ship(pSet, name="Player"):
    ship = loadspacehelper.CreateShip("Galaxy", pSet, name, "")
    ship.SetRadius(RADIUS)
    return ship


class _Wire:
    def __init__(self):
        self.sent = []

    def send(self, message, reliable=True):
        self.sent.append(message)


class _Told:
    state, ships, player = "in game", {}, 2

    def __init__(self, damage):
        self.events, self.session = [], _Wire()
        self.settings = SimpleNamespace(seat=2, game_time=0.0,
                                        collision_damage=damage)
        self.session.name = "Ours"

    def update(self):
        out, self.events = self.events, []
        return out


def _ram(match, told):
    """Another ship comes at our nose at 5 a second; one collision step."""
    ours = match.player_ship
    ours.SetTranslateXYZ(0.0, 0.0, 0.0)
    ours.AlignToVectors(world._point((0.0, 1.0, 0.0)),      # it starts turned
                        world._point((0.0, 0.0, 1.0)))      # any way
    ours.UpdateNodeOnly()
    other = msg.ShipCreate(0x4003FFFF, 3, (0.0, RADIUS, 0.0),
                           (0.0, 0.0, 0.0, 1.0), 5.0, "Kirk", "Multi1")
    told.events = [("ship", other)]
    match.tick(1.0)
    match.ships[0x4003FFFF].SetRadius(RADIUS)
    ours.SetTranslateXYZ(0.0, 0.0, 0.0)
    ours.UpdateNodeOnly()
    told.session.sent.clear()
    engine_collisions.tick_collisions(1.0 / 60)
    return [m for m in told.session.sent if m[0] == collisions.OPCODE]


@pytest.mark.parametrize("damage", [True, False])
def test_a_ram_is_reported_where_collisions_hurt(region, plugged, damage):
    told = _Told(damage)
    ours = _ship(region)
    match = world.World(told, region, ours, 3)
    match.tick(0.5)
    plugged(match)
    hull = ours.GetHull().GetCondition()
    reports = _ram(match, told)
    assert ours.GetHull().GetCondition() == hull        # the host's to say
    if not damage:
        assert not reports
        return
    [m] = reports
    r = Reader(m[13:])
    assert r.i32() == match.own_id and r.u8() == 1
    x, y, z = r.cv3()
    assert y > 0.9                                      # our nose
    r.u8()
    mass = ours.GetMass()
    assert r.f32() == pytest.approx(2 * (mass / 2) * 5.0, rel=0.01)


@pytest.fixture
def server(tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log")],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield PORT, tmp_path / "s.log"
    proc.kill()
    proc.wait()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_the_host_hurts_us_for_our_report(server, region, plugged):
    port, log = server
    client = Client(Session("127.0.0.1", port, "Ours"), paths.game_root())
    client.open()

    def until(done, pump):
        end = time.monotonic() + 30
        while not done():
            assert time.monotonic() < end, "timed out"
            pump()
            time.sleep(0.01)

    until(lambda: client.state == "in game", client.update)
    ours = _ship(region)
    match = world.World(client, region, ours, 3)
    tick = lambda: match.tick(time.monotonic())
    until(lambda: match.own_id, tick)
    plugged(match)
    whole = ours.GetHull().GetConditionPercentage()
    for _ in range(20):
        tick()
        time.sleep(0.01)

    other = _ship(region, "Other")
    ours.SetTranslateXYZ(0.0, 0.0, 0.0)
    other.SetTranslateXYZ(0.0, RADIUS, 0.0)
    velocity = App.TGPoint3()
    velocity.SetXYZ(0.0, -5.0, 0.0)
    other.SetVelocity(velocity)
    for ship in (ours, other):
        ship.SetHurtable(0)
        ship.UpdateNodeOnly()
    engine_collisions.tick_collisions(1.0 / 60)
    region.DeleteObjectFromSet("Other")

    until(lambda: ours.GetHull().GetConditionPercentage() < whole, tick)
    client.leave()
    assert "Collision: Ours took" in log.read_text(errors="replace")
    assert "collision ownership fail" not in log.read_text(errors="replace")

"""A match on a real server: two players, one of them shown in the engine.

The world tests need the engine and the game's files. The server test also
needs an openbc-server checkout with a built binary, named by
DAUNTLESS_TEST_SERVER_DIR; it runs on 127.0.0.1 and tells no master.
"""

import os
import socket
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import App
import loadspacehelper

from engine import paths
from engine.net import messages as msg, ship_state, weapons, world
from engine.net.client import Client
from engine.net.codec import Reader, Writer
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24150


def _ship(pSet, script="Galaxy", name="Player"):
    return loadspacehelper.CreateShip(script, pSet, name, "")


@pytest.fixture
def region():
    return world.load_region("Multi1")


def test_the_system_list_follows_the_hardpoints(region):
    listed = ship_state.system_list(
        ship_state.ship_properties(_ship(region, "Sovereign")))
    assert [(p.GetName(), len(c)) for p, c in listed] == [
        ("Hull", 0), ("Shield Generator", 0), ("Sensor Array", 0),
        ("Warp Core", 0), ("Impulse Engines", 2), ("Torpedoes", 6),
        ("Repair", 0), ("Phasers", 8), ("Tractors", 4), ("Warp Engines", 2),
        ("Bridge", 0)]


class _Told:
    """A client that has been told what the test says."""
    state, settings, ships, player = "joining", None, {}, 2

    def __init__(self):
        self.events = []

    def update(self):
        out, self.events = self.events, []
        return out


def test_another_ship_is_made_moved_and_removed(region):
    told = _Told()
    match = world.World(told, region, _ship(region), 3)
    ship = msg.ShipCreate(0x4003FFFF, 5, (10.0, 20.0, 30.0),
                          (1.0, 0.0, 0.0, 0.0), 0.0, "Kirk", "Multi1")
    told.events = [("ship", ship)]
    match.tick(1.0)
    made = match.ships[ship.object_id]
    ship.position, ship.speed = (15.0, 20.0, 30.0), 3.0
    told.events = [("moved", ship)]
    match.tick(1.1)
    at, velocity = made.GetWorldLocation(), made.GetVelocityTG()
    assert (at.x, at.y, at.z) == pytest.approx((15.0, 20.0, 30.0))
    assert (velocity.x, velocity.y, velocity.z) == pytest.approx((0.0, 3.0, 0.0))
    name = made.GetName()
    told.events = [("gone", ship.object_id)]
    match.tick(1.2)
    assert not match.ships and App.IsNull(region.GetObject(name))


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", PORT))
        return PORT


@pytest.fixture
def server(tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    port = _free_port()
    proc = subprocess.Popen(
        [str(binary), "-p", str(port), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log")],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield port
    proc.kill()
    proc.wait()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_two_players_see_each_other_through_a_server(server, region):
    def client(name):
        c = Client(Session("127.0.0.1", server, name), paths.game_root())
        c.open()
        return c

    def until(done, *pumps):
        end = time.monotonic() + 30
        while not done():
            assert time.monotonic() < end, "timed out"
            for pump in pumps:
                pump()
            time.sleep(0.01)

    ours, theirs = client("Ours"), client("Theirs")
    until(lambda: ours.state == theirs.state == "in game",
          ours.update, theirs.update)
    match = world.World(ours, region, _ship(region), 3)

    def ours_tick():
        match.tick(time.monotonic())

    until(lambda: match.own_id in theirs.ships, ours_tick, theirs.update)

    seat = theirs.settings.seat
    other = msg.ShipCreate(
        msg.first_ship_id(seat), 3, (25.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0),
        0.0, "Theirs", "Multi1", seat=seat, player=theirs.player,
        systems=ship_state.fresh_systems(_ship(region, "Galaxy", "Theirs")))
    theirs.session.send(msg.create_ship(other))
    until(lambda: other.object_id in match.ships, ours_tick, theirs.update)

    clock = [theirs.settings.game_time + 1.0]

    def theirs_fly():
        clock[0] += 0.1
        theirs.session.send(msg.state(other.object_id, clock[0], (0, 1, 0),
                                      (0, 0, 1), 2.0,
                                      position=(25.0, 40.0, 0.0)), reliable=False)
        theirs.update()

    made = match.ships[other.object_id]
    until(lambda: made.GetWorldLocation().y == pytest.approx(40.0, abs=0.5),
          ours_tick, theirs_fly)

    match.player_ship.SetTranslateXYZ(5.0, 6.0, 7.0)
    until(lambda: theirs.ships[match.own_id].position ==
          pytest.approx((5.0, 6.0, 7.0), abs=0.1), ours_tick, theirs.update)
    ours.leave()
    theirs.leave()


class _Wire:
    def __init__(self):
        self.sent = []

    def send(self, message, reliable=True):
        self.sent.append(message)


def _fire(sent):
    return [m for m in sent if m[0] != 0x0D]     # not the target told


def _armed(region, **kwargs):
    """A match with our ship and one other ship 20 ahead of it."""
    told = _Told()
    told.session = _Wire()
    ours = _ship(region)
    ours.SetAlertLevel(App.ShipClass.RED_ALERT)
    match = world.World(told, region, ours, 3)
    other = msg.ShipCreate(0x4003FFFF, 3, (0.0, 20.0, 0.0),
                           (0.0, 0.0, 0.0, 1.0), 0.0, "Kirk", "Multi1")   # facing us
    told.events = [("ship", other)]
    match.tick(1.0)
    ours.SetTarget(match.ships[other.object_id].GetName())
    return told, match, match.ships[other.object_id]


def test_held_phasers_are_told_once_and_let_go_once(region):
    told, match, target = _armed(region)
    system = match.player_ship.GetPhaserSystem()
    system.StartFiring(target)
    told.session.sent.clear()
    match.weapons.tell()
    match.weapons.tell()
    system.StopFiring()
    match.weapons.tell()
    start, stop = [msg.parse_fire(m) for m in _fire(told.session.sent)]
    assert (start.opcode, start.weapon, start.target) == (
        msg.START_FIRING,
        match.own_id + match.weapons._parts[system.GetName()], 0x4003FFFF)
    assert (stop.opcode, stop.weapon) == (msg.STOP_FIRING, start.weapon)


def test_a_new_target_stops_held_phasers_as_the_original_does(region):
    told, match, first = _armed(region)
    told.events = [("ship", msg.ShipCreate(0x4007FFFF, 3, (8.0, 18.0, 0.0),
                                           (0.0, 0.0, 0.0, 1.0), 0.0, "Second",
                                           "Multi1"))]
    match.tick(1.1)
    ours = match.player_ship
    system = ours.GetPhaserSystem()
    system.StartFiring(first)
    match.weapons.tell()
    told.session.sent.clear()
    ours.SetTarget(match.ships[0x4007FFFF].GetName())
    match.weapons.tell()
    match.weapons.tell()
    assert [m[0] for m in _fire(told.session.sent)] == [msg.STOP_FIRING]
    assert not system.IsFiring()
    system.StartFiring(match.ships[0x4007FFFF])     # the next press
    match.weapons.tell()
    assert msg.parse_fire(told.session.sent[-1]).target == 0x4007FFFF


def test_anothers_shots_are_fired_on_their_ship(region):
    told, match, theirs = _armed(region)
    parts = weapons.part_numbers(theirs)
    phasers = theirs.GetPhaserSystem()
    tube = theirs.GetTorpedoSystem().GetChildSubsystem(0)
    before = tube.GetNumReady()
    match.weapons.heard(msg.Fire(msg.START_FIRING,
                                 0x4003FFFF + parts[phasers.GetName()],
                                 match.own_id))
    assert phasers.IsFiring()
    match.weapons.heard(msg.Fire(msg.STOP_FIRING,
                                 0x4003FFFF + parts[phasers.GetName()]))
    assert not phasers.IsFiring()
    match.weapons.heard(msg.Fire(msg.TORPEDO, 0x4003FFFF + parts[tube.GetName()],
                                 match.own_id, direction=(0.0, -1.0, 0.0)))
    assert tube.GetNumReady() == before - 1, (before, tube.GetNumReady())


def _health_block(start, *entries):
    w = Writer().u8(start)
    for entry in entries:
        entry(w)
    return Reader(w.bytes())


def test_the_hosts_health_is_put_on_our_ship(region):
    told = _Told()
    told.session = _Wire()
    ours = _ship(region)
    match = world.World(told, region, ours, 3)
    match.tick(1.0)
    shape = ship_state.shape(ours)
    kinds = [kind for kind, _, _ in shape]
    at = kinds.index("shield")

    def hull(w):
        w.u8(51)

    def shields(w):
        w.u8(255).bit(False).raw(bytes([0, 128, 255, 255, 255, 255]))

    told.events = [("health", match.own_id, _health_block(0, hull)),
                   ("health", match.own_id, _health_block(at, shields))]
    match.tick(1.1)
    assert ours.GetHull().GetConditionPercentage() == pytest.approx(0.2)
    generator = ours.GetShields()
    assert generator.GetCurShields(0) == 0.0
    assert generator.GetCurShields(1) == pytest.approx(
        128 / 255 * generator.GetMaxShields(1))


def test_the_host_blows_us_up_and_we_come_back(region):
    from engine.appc import ship_death
    told = _Told()
    told.session = _Wire()
    made = []

    def new_ship():
        if made:
            region.DeleteObjectFromSet(made[-1].GetName())
        made.append(_ship(region))
        return made[-1]

    told.state = "in game"
    told.settings = SimpleNamespace(seat=1, game_time=0.0)
    told.session.name = "Ours"
    match = world.World(told, region, new_ship(), 3, new_ship)
    match.tick(1.0)
    first = match.own_id
    told.events = [("exploding", first, 5.0)]
    match.tick(2.0)
    assert made[0].IsDying()
    told.session.sent.clear()
    match.tick(3.0)
    # A burning ship says where it is, and nothing else.
    assert [msg.parse_state(m).object_id for m in told.session.sent] == [first]
    told.session.sent.clear()
    match.tick(2.0 + 5.0 + world.BACK_AFTER_S)
    assert match.own_id == first + world.NUMBER_STEP
    assert match.player_ship is made[1]
    assert msg.parse_create(told.session.sent[0]).object_id == match.own_id
    ship_death.reset()


def test_after_a_loss_the_new_ship_is_a_new_one(region):
    from engine.appc import ship_death
    from engine.core.game import Episode, Game, Mission, _set_current_game
    from engine.net import mission

    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    try:
        first = mission.new_ship(region, "Galaxy")
        ship_death.begin(first)                 # and still burning
        second = mission.new_ship(region, "Galaxy")
        assert second.GetObjID() != first.GetObjID()
        assert not second.IsDying() and not second.IsDead()
        for _ in range(20 * 60):
            ship_death.advance(1 / 60)
        assert not second.IsDead() and not App.IsNull(region.GetObject("Player"))
    finally:
        ship_death.reset()
        _set_current_game(None)


def test_another_ship_carries_its_players_name(region):
    told, match, theirs = _armed(region)
    assert theirs.GetName() == "Kirk"
    told.events = [("ship", msg.ShipCreate(0x400400FF, 3, (0.0, 40.0, 0.0),
                                           (1.0, 0.0, 0.0, 0.0), 0.0, "Kirk",
                                           "Multi1"))]
    match.tick(2.0)
    assert match.ships[0x400400FF].GetName() == "Kirk 2"

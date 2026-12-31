"""The multiplayer screens against a real server: a refusal and a join through
the join screen, then a loss and the next life in another class.

Needs what test_net_match.py's server test needs (DAUNTLESS_TEST_SERVER_DIR).
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

import loadspacehelper

from engine import paths
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import messages as msg, mission, ship_state, world
from engine.net.client import Client
from engine.net.features import screens
from engine.net.session import Session
from engine.ui.join_server_panel import JoinServerPanel
from engine.ui.ship_choice_panel import ShipChoicePanel

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24171
SHUTTLE, SOVEREIGN, BIRD_OF_PREY = 15, 5, 6


@pytest.fixture
def server(tmp_path):
    if not SERVER_DIR:
        pytest.skip("DAUNTLESS_TEST_SERVER_DIR is not set")
    root = Path(SERVER_DIR)
    binary = next((p for p in (root / "build-win" / "openbc-server.exe",
                               root / "build" / "openbc-server")
                   if p.is_file()), None)
    if binary is None:
        pytest.skip("no openbc-server binary")
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--password", "picard",
         "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log")],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    assert proc.poll() is None, "server did not start"
    yield PORT
    proc.kill()
    proc.wait()


@pytest.fixture
def game():
    made, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    made.SetCurrentEpisode(episode)
    _set_current_game(made)
    yield made
    _set_current_game(None)


def _until(done, *pumps, seconds=60):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        for pump in pumps:
            pump()
        time.sleep(0.01)


def test_join_by_the_screen_then_die_and_choose_another_ship(
        server, game, monkeypatch):
    from engine.appc import ship_death
    joined = []
    join = JoinServerPanel(
        connect=mission.connect, ships=screens.flyable,
        on_joined=lambda client, script: joined.append((client, script)),
        initial=lambda: {"address": "127.0.0.1:%d" % server, "name": "Ours",
                         "password": "wrong", "ship": "Shuttle"})
    join.open()
    join.dispatch_event("join")
    _until(lambda: not join.connecting, join.render_payload)
    assert join.error == "The password is wrong." and not joined

    join.dispatch_event("set:password:picard")
    join.dispatch_event("join")
    _until(lambda: not join.connecting, join.render_payload)
    assert join.error == "" and joined[0][1] == "Shuttle"
    ours = joined[0][0]

    region = world.load_region(world.region_name(ours.system_index))
    choice = ShipChoicePanel(ships=screens.flyable)
    monkeypatch.setattr(screens, "_choice", choice)
    match = world.World(ours, region, mission.new_ship(region, "Shuttle"),
                        SHUTTLE, lambda: mission.new_ship(region, "Shuttle"))
    screens.started(match, None)

    theirs = Client(Session("127.0.0.1", server, "Theirs", "picard"),
                    paths.game_root())
    theirs.open()
    _until(lambda: theirs.state == "in game", theirs.update,
           lambda: match.tick(time.monotonic()))
    seat = theirs.settings.seat
    model = loadspacehelper.CreateShip("Sovereign", region, "Theirs", "")
    other = msg.ShipCreate(
        msg.first_ship_id(seat), SOVEREIGN, (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0, 0.0), 0.0, "Theirs", region.GetName(), seat=seat,
        player=theirs.player, systems=ship_state.fresh_systems(model))
    theirs.session.send(msg.create_ship(other))
    region.DeleteObjectFromSet("Theirs")
    _until(lambda: match.own_id in theirs.ships, theirs.update,
           lambda: match.tick(time.monotonic()))

    # Their torpedoes, told to the host, until it says we blew up.
    from engine.net import weapons
    parts = weapons.part_numbers(
        loadspacehelper.CreateShip("Sovereign", region, "Parts", ""))
    region.DeleteObjectFromSet("Parts")
    guns = [other.object_id + n for name, n in parts.items()
            if "Torpedo" in name or "Phaser" in name]
    clock = [theirs.settings.game_time + 1.0, 0.0, 0]

    def shoot():
        theirs.update()
        now = time.monotonic()
        if now - clock[1] < 0.5:
            return
        clock[0], clock[1], clock[2] = clock[0] + 0.5, now, clock[2] + 1
        here = match.player_ship.GetWorldLocation()
        theirs.session.send(msg.state(
            other.object_id, clock[0], (0, 1, 0), (0, 0, 1), 0.0,
            position=(here.x, here.y - 15.0, here.z)), reliable=False)
        for gun in guns:
            theirs.session.send(msg.stop_firing(gun))
            theirs.session.send(msg.start_firing(gun, match.own_id))
            theirs.session.send(msg.torpedo(
                gun, theirs.player, (0.0, 1.0, 0.0), match.own_id))

    first = match.own_id
    _until(choice.is_open, shoot, lambda: match.tick(time.monotonic()),
           seconds=150)
    for gun in guns:
        theirs.session.send(msg.stop_firing(gun))

    # Nothing comes back while the choice is open, however long it burns.
    match._back_at = time.monotonic()
    for _ in range(20):
        match.tick(time.monotonic())
        theirs.update()
    assert match.own_id == first
    choice.dispatch_event("ship:BirdOfPrey")
    match.tick(time.monotonic())
    assert match.own_id == first + world.NUMBER_STEP
    _until(lambda: match.own_id in theirs.ships, theirs.update,
           lambda: match.tick(time.monotonic()))
    assert theirs.ships[match.own_id].species == BIRD_OF_PREY
    assert match.player_ship.GetScript() == "ships.BirdOfPrey"
    ours.leave()
    theirs.leave()
    ship_death.reset()

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Choosing a side: on entering a team match and for every next life, and in
Federation against the rest only that side's ships.

The server test needs DAUNTLESS_TEST_SERVER_DIR as test_net_match does, or the
server program in DAUNTLESS_TEST_SERVER_EXE; it runs on 127.0.0.1 and tells no
master.
"""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from engine import paths
from engine.net import features, messages as msg, mission, world
from engine.net.client import Client
from engine.net.features import match_flow, screens
from engine.net.session import Session
from engine.ui.ship_choice_panel import ShipChoicePanel
from tests.helpers.fresh_world import _fresh_world

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24155
GALAXY, BIRD_OF_PREY, WARBIRD = 3, 6, 8


@pytest.fixture
def choice(monkeypatch):
    monkeypatch.delenv("DAUNTLESS_TEAM", raising=False)
    panel = ShipChoicePanel(ships=screens.flyable)
    monkeypatch.setattr(screens, "_choice", panel)
    monkeypatch.setattr(screens, "_asks", True)     # joined by the screen
    _fresh_world()
    yield panel
    features.call("stopped")


def _shown(panel):
    panel.invalidate()
    return json.loads(panel.render_payload()[len("setNextShip("):-2])


class _Told(Client):
    """A client that has been told what the test says."""

    def __init__(self, rules):
        sent = self.sent = []

        class Wire:
            name, player = "Ours", 2

            def send(self, m, reliable=True):
                sent.append(m)

        super().__init__(Wire(), None)
        self.state, self.system_index = "in game", 1
        self.settings = msg.Settings(
            0.0, True, 0, "Multiplayer.Episode.%s.%s" % (rules, rules))
        match_flow.match_settings(self, bytes.fromhex("350801ffff"))

    def update(self):
        out, self.events = self.events, []
        return out


def _match(client, ship="Galaxy", species=GALAXY):
    region = world.load_region("Multi1")
    match = world.World(client, region, mission.new_ship(region, ship),
                        species, lambda: mission.new_ship(region, ship))
    features.call("started", match, None)
    return match


def _created(client):
    return [msg.parse_create(m) for m in client.sent
            if m[0] in (msg.CREATE, msg.CREATE_PLAYER)]


def _teams(client):
    return [m[-1] for m in client.sent if m[0] == match_flow.TEAM]


def test_no_ship_until_side_and_ship_are_chosen(choice):
    client = _Told("Mission3")
    match = _match(client)
    match.tick(1.0)
    match.tick(2.0)
    assert choice.is_open() and not _created(client)
    shown = _shown(choice)
    assert shown["entering"] and shown["sides"] == ["Federation",
                                                    "Non-Federation"]
    federation = [s for s, _ in shown["ships"]]
    assert "Galaxy" in federation and "BirdOfPrey" not in federation

    choice.dispatch_event("side:1")
    others = [s for s, _ in _shown(choice)["ships"]]
    assert "BirdOfPrey" in others and not set(others) & set(federation)
    assert set(others) | set(federation) == {s for s, _ in screens.flyable()}
    choice.dispatch_event("ship:Galaxy")        # not this side's
    choice.handle_key_esc()                     # nor by Esc
    assert choice.is_open()

    choice.dispatch_event("ship:BirdOfPrey")
    match.tick(3.0)
    created, = _created(client)
    assert created.species == BIRD_OF_PREY and _teams(client)[-1] == 1
    # The side is told ahead of the ship.
    kinds = [m[0] for m in client.sent]
    first = next(i for i, k in enumerate(kinds)
                 if k in (msg.CREATE, msg.CREATE_PLAYER))
    assert kinds[first - 1] == match_flow.TEAM
    assert match.player_ship.GetScript() == "ships.BirdOfPrey"


def test_the_side_can_be_changed_for_the_next_life(choice):
    client = _Told("Mission3")
    match = _match(client)
    choice.dispatch_event("ship:Galaxy")
    match.tick(1.0)
    client.events = [("exploding", match.own_id, 2.0)]
    match.tick(2.0)
    assert choice.is_open() and not _shown(choice)["entering"]
    assert _shown(choice)["side"] == 0
    choice.dispatch_event("side:1")
    choice.dispatch_event("ship:Warbird")
    match.tick(10.0)
    assert _teams(client)[-1] == 1
    assert _created(client)[-1].species == WARBIRD
    assert match_flow.state(client).team == 1


def test_teams_that_are_not_factions_fly_any_ship(choice):
    match = _match(_Told("Mission2"))
    match.tick(1.0)
    shown = _shown(choice)
    assert shown["sides"] == ["Team 1", "Team 2"]
    assert len(shown["ships"]) == len(screens.flyable())


def test_a_free_for_all_asks_nothing(choice):
    client = _Told("Mission1")
    match = _match(client)
    match.tick(1.0)
    assert not choice.is_open() and len(_created(client)) == 1


def test_a_round_that_ends_while_we_choose(choice):
    client = _Told("Mission3")
    match = _match(client)
    match.tick(1.0)
    client._handle(bytes.fromhex("3801000000"))
    match.tick(2.0)
    choice.dispatch_event("ship:Galaxy")
    match.tick(3.0)
    assert not _created(client)                 # not into an ended round
    client._handle(bytes([match_flow.RESTART]))
    match.tick(4.0)
    match.tick(5.0)
    assert len(_created(client)) == 1 and match._back_at is None


@pytest.fixture
def server(tmp_path):
    exe = os.environ.get("DAUNTLESS_TEST_SERVER_EXE", "")
    if not SERVER_DIR:
        pytest.skip("DAUNTLESS_TEST_SERVER_DIR is not set")
    if not exe:
        exe = next(Path(SERVER_DIR).glob("build*/openbc-server*"))
    proc = subprocess.Popen(
        [str(exe), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log"),
         "-m", "Multiplayer.Episode.Mission3.Mission3"],
        cwd=SERVER_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    assert proc.poll() is None, "server did not start"
    yield PORT
    proc.kill()
    proc.wait()


def test_the_others_see_the_side_and_ship_chosen(server, choice):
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
    region = world.load_region(world.region_name(ours.system_index))
    match = world.World(ours, region, mission.new_ship(region, "Galaxy"),
                        GALAXY, lambda: mission.new_ship(region, "Galaxy"))
    features.call("started", match, None)

    def pump():
        match.tick(time.monotonic())

    until(choice.is_open, pump)
    choice.dispatch_event("side:1")
    choice.dispatch_event("ship:BirdOfPrey")
    until(lambda: match.own_id in theirs.ships
          and match_flow.state(theirs).teams.get(ours.player) == 1,
          pump, theirs.update)
    assert theirs.ships[match.own_id].species == BIRD_OF_PREY
    ours.leave()
    theirs.leave()

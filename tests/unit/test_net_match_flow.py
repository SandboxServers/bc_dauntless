"""Rules, teams, scores, rounds and leavers, without the engine. The bytes are
layouts seen in recordings of original games."""

import math
from types import SimpleNamespace

import pytest

from engine.net import features, messages as msg
from engine.net.client import Client
from engine.net.features import match_flow
from engine.net.session import Session
from engine.ui.net_score_panel import NetScorePanel, snapshot


class _Session(Session):
    def __init__(self):
        super().__init__("127.0.0.1", 1, "Us")
        self.player = 2
        self.sent = []

    def send(self, payload, reliable=True):
        self.sent.append(payload)


def _client(mission="Mission1"):
    client = Client(_Session(), ".")
    client.settings = msg.Settings(
        1.0, True, 1, "Multiplayer.Episode.%s.%s" % (mission, mission))
    return client


def _hear(client, *messages):
    for m in messages:
        client._handle(bytes.fromhex(m))


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(match_flow, "_clock", lambda: now[0])
    monkeypatch.delenv("DAUNTLESS_TEAM", raising=False)
    return now


def test_the_rules(clock):
    client = _client()
    _hear(client, "3508030669010000ff")         # 6 minutes, ends at 361
    match = match_flow.state(client)
    assert (client.state, client.system_index) == ("in game", 3)
    assert (match.player_limit, match.minutes, match.end_time, match.limit) == (
        8, 6, 361, None)
    assert match.time_left() == pytest.approx(360.0)
    clock[0] += 60.0
    assert snapshot(client)["clock"] == "5:00"
    other = _client()
    _hear(other, "350803ff01")
    assert match_flow.state(other).time_left() is None
    assert snapshot(other)["limit"] == "Score limit 10000"
    assert not match_flow.state(other).team_mode


def test_scores_and_who_destroyed_whom(clock):
    client = _client()
    client.players.update({2: "Us", 3: "Kirk", 4: "Khan"})
    _hear(client, "350803ffff", "3703000000000000000100000000000000",
          # 2 kills 3, score 1580; 4 had a part worth 114
          "3602000000010000002c060000030000000200000001040000007200 0000"
          .replace(" ", ""))
    table = {r["name"]: (r["kills"], r["deaths"], r["score"])
             for r in match_flow.rows(client)}
    assert table == {"Us": (1, 0, 1580), "Kirk": (0, 2, 0), "Khan": (0, 0, 114)}
    assert match_flow.rows(client)[0]["me"]
    assert match_flow.state(client).notices() == ["Us destroyed Kirk"]
    _hear(client, "3600000000030000000300000000")        # nobody's kill
    assert match_flow.state(client).notices()[-1] == "Kirk was destroyed"
    clock[0] += match_flow.NOTICE_S + 1
    assert not match_flow.state(client).notices()


def test_teams(clock):
    client = _client("Mission2")
    _hear(client, "350803ffff", "3f0300000000000000000000000000000000",
          "3f04000000000000000000000000000000ff",
          "40010100000070000000" "")
    match = match_flow.state(client)
    assert match.team_mode and match.teams == {3: 0}
    assert match.totals[1] == (1, 112)
    match_flow.started(_World(client), None)
    assert client.session.sent[-1] == bytes.fromhex("410200000001")  # the emptier
    _hear(client, "410500000000")
    assert match.teams[5] == 0 and match.team == 1


def test_the_side_asked_for(clock, monkeypatch):
    monkeypatch.setenv("DAUNTLESS_TEAM", "1")
    client = _client("Mission3")
    _hear(client, "350803ffff")
    match_flow.started(_World(client), None)
    assert client.session.sent == [bytes.fromhex("410200000000")]


def test_no_team_without_teams(clock):
    client = _client()
    _hear(client, "350803ffff")
    match_flow.started(_World(client), None)
    assert not client.session.sent


class _World:
    def __init__(self, client):
        self.client = client


def test_the_end_and_the_next_round(clock):
    client = _client("Mission2")
    client.players.update({2: "Us"})
    _hear(client, "3508030669010000ff", "3f0200000001000000000000002c01000001")
    match = match_flow.state(client)
    match_flow.choose_team(client, 1)
    client.session.sent.clear()
    client.events.clear()
    client.ships[5] = SimpleNamespace(player=0)
    _hear(client, "3801000000", "3801000000")
    assert client.events == [("match over", 1)]
    assert match.over == 1 and match.time_left() == 0.0
    client.ships.clear()
    assert snapshot(client)["over"] == "Time expired"
    clock[0] += 30.0
    client.ships[5] = SimpleNamespace(player=0)
    _hear(client, "39")
    assert client.events[-1] == ("restart",) and not client.ships
    assert match.over is None and match.rounds == 1 and not match.scores
    assert match.totals == [(0, 0), (0, 0)]
    assert match.time_left() == pytest.approx(360.0, abs=1.0)
    assert client.session.sent == [bytes.fromhex("410200000001")]


def test_a_player_leaves(clock):
    client = _client()
    session = client.session
    name = "Beta".encode("utf-16-le") + b"\0\0"
    for number in (3, 4):
        session._receive(bytes([0x00, 10 + len(name), 0x00, number, 0, number,
                                240, 0, 0, 1]) + name, [])
    _hear(client, "350803ffff", "3704000000010000000000000009000000")
    assert client.players == {3: "Beta", 4: "Beta"}
    session.state = "connected"
    for number in (3, 4):
        session._receive(bytes([0x05, 10, 0x00, number, 0, number,
                                240, 0, 0, 1]), [])
    assert session.state == "connected"
    table = {r["player"]: r["left"] for r in match_flow.rows(client)}
    # As the original's script, neither is listed; a score is kept all the same.
    assert table == {2: False}
    assert match_flow.state(client).scores[4].kills == 1


def test_the_panel_says_nothing_outside_a_match(clock):
    client = [None]
    panel = NetScorePanel(client=lambda: client[0])
    assert panel.render_payload() is None
    client[0] = _client()
    assert panel.render_payload().startswith("setNetScore({")
    assert panel.render_payload() is None
    client[0] = None
    assert panel.render_payload() == 'setNetScore({"on": false});'


def test_short_messages_change_nothing(clock):
    client = _client()
    _hear(client, "350803ffff")
    for opcode in match_flow.MESSAGES:
        if opcode == match_flow.RESTART:
            continue
        try:
            client._handle(bytes([opcode, 1]))
        except ValueError:
            pass            # what Client.update passes over
    assert not match_flow.state(client).scores
    assert match_flow.state(client).over is None

"""Chat and player notices: messages as recorded from original games."""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from engine import paths
from engine.net import messages as msg
from engine.net.client import Client
from engine.net.features import chat
from engine.net.session import Session


class _Wire(Session):
    def __init__(self):
        super().__init__("127.0.0.1", 1, "Alpha")
        self.player, self.sent = 2, []

    def send(self, payload, reliable=True):
        self.sent.append(payload)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(chat, "_texts", lambda key, fallback: fallback)
    made = Client(_Wire(), ".")
    made.state = "in game"
    made.players[2], made.players[3] = "Alpha", "Beta"
    chat.started(type("W", (), {"client": made}), None)
    yield made
    chat.stopped()


def _texts(client):
    return [(kind, text) for _, kind, text in client.chat_lines]


def test_an_introduction_names_a_player():
    session = Session("127.0.0.1", 1, "x")
    # recorded from the original's host: Beta, number 3
    body = bytes.fromhex("03c000020142006500740061000000")
    session._receive(bytes([0, len(body) + 5, 0, 0, 0]) + body, [])
    assert session.names == {3: "Beta"}


def test_recorded_chat_and_team_chat(client):
    client._handle(bytes.fromhex("2c02000000100068656c6c6f2066726f6d20616c706861"))
    client._handle(bytes.fromhex("2d020000000c00666f72206f75722073696465"))
    assert _texts(client) == [("chat", "Alpha: hello from alpha"),
                              ("team", "Alpha: for our side")]
    assert client.chat[1] == (2, "for our side", True)


def test_the_hosts_own_lines(client):
    client._handle(msg.chat(1, "Cease fire"))
    client._handle(msg.chat(9, "hi"))
    assert _texts(client) == [("chat", "Server: Cease fire"),
                              ("chat", "Player 9: hi")]


def test_recorded_join_and_leave(client):
    client._handle(bytes.fromhex("1766080000f1008000000000005903000003"))
    client._handle(bytes.fromhex("1766080000f1008000000000005903000002"))  # us
    client._handle(bytes.fromhex("180400000042657461"))
    assert _texts(client) == [
        ("notice", "Beta joined."),
        ("notice", "Beta left.")]
    assert [e[0] for e in client.events] == ["message"] * 3


def _shown(panel):
    script = panel.render_payload()
    return None if script is None else json.loads(script[script.index("(") + 1:-1])


def test_typing_and_sending(client, monkeypatch):
    keys, held = set(), [False]
    monkeypatch.setattr(chat, "_pressed", lambda name: name in keys)
    monkeypatch.setattr(chat, "_capture_active", lambda: held[0])
    panel = chat.ChatPanel()
    assert _shown(panel) == {"lines": [], "input": None}
    keys.add(chat.KEY_TEAM_CHAT)
    assert _shown(panel)["input"]["label"] == "To team:"
    keys.clear()
    panel.dispatch_event("send:%20for%20us%21%20")
    assert client.session.sent == [msg.chat(2, "for us!", True)]
    assert not panel.is_open()
    keys.add(chat.KEY_CHAT)
    assert _shown(panel)["input"]["label"] == "To all:"
    keys.clear()
    panel.dispatch_event("send:")               # an empty line is not sent
    panel.dispatch_event("send:late")           # nor one with the field closed
    assert len(client.session.sent) == 1


def test_losing_the_keyboard_closes_the_field(client, monkeypatch):
    held = [True]
    monkeypatch.setattr(chat, "_pressed", lambda name: False)
    monkeypatch.setattr(chat, "_capture_active", lambda: held[0])
    panel = chat.ChatPanel()
    panel.open(False)
    _shown(panel)
    held[0] = False
    _shown(panel)
    assert not panel.is_open()


def test_nothing_outside_a_match():
    panel = chat.ChatPanel()
    assert not panel.visible
    assert panel.render_payload() is None
    panel.open(False)
    assert not panel.is_open()


def test_old_lines_leave_the_screen(client, monkeypatch):
    monkeypatch.setattr(chat, "_pressed", lambda name: False)
    client._handle(msg.chat(3, "hi"))
    panel = chat.ChatPanel()
    assert _shown(panel)["lines"] == [{"kind": "chat", "text": "Beta: hi"}]
    now = chat.time.monotonic()
    monkeypatch.setattr(chat.time, "monotonic", lambda: now + chat.STAYS_S + 1)
    assert _shown(panel)["lines"] == []


SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24141


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_two_players_talk_through_a_server(tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    server = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(tmp_path / "s.log")],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    clients = []

    def until(done):
        end = time.monotonic() + 30
        while not done():
            assert time.monotonic() < end, "timed out"
            for c in clients:
                c.update()
            time.sleep(0.01)

    def lines(c):
        return [text for _, _, text in getattr(c, "chat_lines", [])]

    try:
        for name in ("Ours", "Theirs"):
            clients.append(Client(Session("127.0.0.1", PORT, name),
                                  paths.game_root()))
            clients[-1].open()
            until(lambda: clients[-1].state == "in game")
        ours, theirs = clients
        assert chat.send(theirs, "hello")
        until(lambda: "Theirs: hello" in lines(ours)
              and "Theirs: hello" in lines(theirs))
        assert any("(Theirs)" in line for line in lines(ours))
    finally:
        for c in clients:
            c.leave()
        server.kill()
        server.wait()

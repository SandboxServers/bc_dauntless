# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A host that sends script files: we keep none of it. Our server's optional
file is turned down and we play; a host that cannot do without its file, and
any other host, is left with the reason said plainly.

The server tests need DAUNTLESS_TEST_SERVER_DIR (an openbc-server checkout);
DAUNTLESS_TEST_SERVER_BIN names another binary than its build's.
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from engine import paths
from engine.net import name_hash
from engine.net.client import Client
from engine.net.codec import Writer
from engine.net.session import Session
from engine.ui.join_server_panel import words

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24162
SENTENCE = ("This server sends script files, which this game does not accept.")
CONTENT = b"# a host's script, which must not reach the disk\n" * 20


class _Session:
    """Stands where the connection does: what is sent, and what comes in."""
    state, reason, player = "connected", "", 2

    def __init__(self):
        self.sent, self.incoming, self.left = [], [], False

    def send(self, payload, reliable=True):
        if self.state == "connected":
            self.sent.append(payload)

    def update(self):
        got, self.incoming = self.incoming, []
        return got

    def leave(self, reason="left the game"):
        self.left, self.state, self.reason = True, "closed", reason


def _offer(path):
    return (Writer().u8(0x25).u16(len(path)).bytes() + path.encode("latin-1")
            + CONTENT)


def _asks():
    folder = "scripts/Multiplayer"
    return (Writer().u8(0x20).u8(4).u16(len(folder)).bytes()
            + folder.encode() + Writer().u16(0).bit(False).bytes())


def _joining(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(name_hash, "load", lambda *a: None)
    monkeypatch.setattr("engine.net.features.host_file.string_hash",
                        lambda *a: 7)
    client = Client(_Session(), tmp_path)
    client.state = "joining"
    return client


def _hand(client, *messages):
    client.session.incoming += list(messages)
    client.update()


def test_our_servers_file_is_turned_down(monkeypatch, tmp_path):
    client = _joining(monkeypatch, tmp_path)
    _hand(client, _asks(),
          _offer("scripts/Multiplayer/OpenBCTorpedoFix.py"), _asks())
    none_held = bytes([0x21, 4, 7, 0, 0, 0, 0, 0, 0])
    assert client.session.sent == [none_held, b"\x27", none_held]
    assert client.state == "joining"
    assert not list(tmp_path.rglob("*"))


def test_disconnected_for_declining_says_why(monkeypatch, tmp_path):
    client = _joining(monkeypatch, tmp_path)
    _hand(client, _offer("scripts/Multiplayer/OpenBCTorpedoFix.py"))
    client.session.leave("refused: disconnected")   # the host's boot
    client.update()
    assert words(client.reason) == SENTENCE


def test_any_other_file_leaves_at_once(monkeypatch, tmp_path):
    client = _joining(monkeypatch, tmp_path)
    _hand(client, _offer("Scripts/Multiplayer/SpeciesToShip.pyc"))
    assert client.state == "closed" and client.session.left
    assert words(client.reason) == SENTENCE
    assert b"\x27" not in client.session.sent    # which would say we took it
    assert not list(tmp_path.rglob("*"))


def _host(tmp_path, *switches):
    root = Path(SERVER_DIR)
    binary = os.environ.get("DAUNTLESS_TEST_SERVER_BIN") or str(next(
        root.glob("build*/openbc-server.exe" if os.name == "nt"
                  else "build*/openbc-server")))
    return subprocess.Popen(
        [binary, "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1",
         "--log-file", str(tmp_path / "s.log"), *switches],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _join(tmp_path):
    client = Client(Session("127.0.0.1", PORT, "Ours"), paths.game_root())
    client.open()
    end = time.monotonic() + 40
    while client.state not in ("in game", "closed"):
        assert time.monotonic() < end, client.state
        client.update()
        time.sleep(0.01)
    return client


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_a_host_that_offers_its_file_lets_us_play(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path / "cache")
    proc = _host(tmp_path, "--torpedo-fix")
    try:
        client = _join(tmp_path)
        assert client.state == "in game", client.reason
        client.leave()
    finally:
        proc.kill()
        proc.wait()
    log = (tmp_path / "s.log").read_text(errors="replace")
    assert "could not keep OpenBCTorpedoFix" in log, log[-2000:]
    assert not list((tmp_path / "cache").rglob("*.py"))


@pytest.mark.skipif(not SERVER_DIR or not os.environ.get(
    "DAUNTLESS_TEST_SERVER_SYSTEMS"),
    reason="needs a server with --all-systems: DAUNTLESS_TEST_SERVER_SYSTEMS=1")
def test_a_host_that_needs_its_file_is_left(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path / "cache")
    proc = _host(tmp_path, "--all-systems", "--torpedo-fix")
    try:
        client = _join(tmp_path)
        assert client.state == "closed"
        assert words(client.reason) == SENTENCE, client.reason
    finally:
        proc.kill()
        proc.wait()
    assert not list((tmp_path / "cache").rglob("*.py"))

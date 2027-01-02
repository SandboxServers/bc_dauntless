# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A host that sends script files: we keep none of it. Our server's own file,
known by its SHA-256, counts as held. Any other text at its path is turned
down: we play where the host can do without, and else leave, as we leave any
other host, with the reason said plainly.

The server tests need DAUNTLESS_TEST_SERVER_DIR (an openbc-server checkout);
DAUNTLESS_TEST_SERVER_BIN names another binary than its build's.
"""

import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from engine import paths
from engine.net import name_hash
from engine.net.file_check import file_hash
from engine.net.features import host_file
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


def _offer(path, content=CONTENT):
    return (Writer().u8(0x25).u16(len(path)).bytes() + path.encode("latin-1")
            + content)


OURS = "scripts/Multiplayer/OpenBCTorpedoFix.py"
ALTERED = CONTENT + b"import os\n"
NONE_HELD = bytes([0x21, 4, 7, 0, 0, 0, 0, 0, 0])


def _asks():
    folder = "scripts/Multiplayer"
    return (Writer().u8(0x20).u8(4).u16(len(folder)).bytes()
            + folder.encode() + Writer().u16(0).bit(False).bytes())


def _joining(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(name_hash, "load", lambda *a: None)
    monkeypatch.setattr(host_file, "string_hash", lambda *a: 7)
    monkeypatch.setattr(host_file, "_held", None)
    monkeypatch.setattr(host_file, "KNOWN",
                        {hashlib.sha256(CONTENT).hexdigest()})
    client = Client(_Session(), tmp_path)
    client.state = "joining"
    return client


def _hand(client, *messages):
    client.session.incoming += list(messages)
    client.update()


def test_our_own_file_counts_as_held(monkeypatch, tmp_path):
    client = _joining(monkeypatch, tmp_path)
    _hand(client, _asks(), _offer(OURS), _asks())
    held = (Writer().u8(0x21).u8(4).u32(7).u16(1).u32(7)
            .u32(file_hash(CONTENT)).u8(0).bytes())
    assert client.session.sent == [NONE_HELD, b"\x27", held]
    assert not client.declined_file
    assert not list(tmp_path.rglob("*"))


def test_an_altered_file_is_turned_down(monkeypatch, tmp_path):
    client = _joining(monkeypatch, tmp_path)
    _hand(client, _asks(), _offer(OURS, ALTERED), _asks())
    assert client.session.sent == [NONE_HELD, b"\x27", NONE_HELD]
    assert client.state == "joining"
    assert not list(tmp_path.rglob("*"))


def test_disconnected_for_declining_says_why(monkeypatch, tmp_path):
    client = _joining(monkeypatch, tmp_path)
    _hand(client, _offer(OURS, ALTERED))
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


def _alter_what_comes(monkeypatch):
    """One byte more on every offered file, as if the server's had changed."""
    real = host_file.MESSAGES[host_file.FILE]
    monkeypatch.setitem(host_file.MESSAGES, host_file.FILE,
                        lambda client, m: real(client, m + b"\n"))


def _played(tmp_path, monkeypatch, *switches):
    """Join a server started with these; the client and the server's log."""
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(host_file, "_held", None)
    proc = _host(tmp_path, *switches)
    try:
        client = _join(tmp_path)
        state = client.state
        client.leave()
    finally:
        proc.kill()
        proc.wait()
    assert not list((tmp_path / "cache").rglob("*.py"))
    return state, client, (tmp_path / "s.log").read_text(errors="replace")


needs_server = pytest.mark.skipif(
    not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
needs_systems = pytest.mark.skipif(
    not SERVER_DIR or not os.environ.get("DAUNTLESS_TEST_SERVER_SYSTEMS"),
    reason="needs a server with --all-systems: DAUNTLESS_TEST_SERVER_SYSTEMS=1")
LITERAL = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:[^"\\]|\\.)*"|,|\}\s*;', re.S)


def _lines(source):
    """client_fix.c's arrays of lines, each as the text it adds."""
    out = {}
    for array in re.finditer(r"static const char \*const (\w+)\[\]\s*=\s*\{",
                             source):
        lines, line = [], None
        for token in LITERAL.finditer(source, array.end()):
            text = token.group()
            if text.startswith('"'):
                line = (line or "") + text[1:-1].encode("latin-1").decode(
                    "unicode_escape")
            elif not text.startswith("/"):
                if line is not None:
                    lines.append(line + "\n")
                line = None
                if text.startswith("}"):
                    break
        out[array.group(1)] = "".join(lines)
    return out


def _texts(source, header):
    """parts -> the text bc_client_fix_text makes of them."""
    have = _lines(source)
    body = re.search(r"^int bc_client_fix_text\(.*?^\}", source,
                     re.S | re.M).group(0)
    parts_of = {name: int(value) for name, value in
                re.findall(r"#define (BC_FIX_\w+)\s+(\d+)u", header)}
    parts_of.pop("BC_FIX_ALL", None)
    steps = re.findall(r"^\s*(?:if \(parts & (.+?)\) )?ADD\((\w+)\);"
                       r"(?:\s*else ADD\((\w+)\);)?", body, re.M)
    assert len(steps) == body.count("ADD(") - sum(bool(s[2]) for s in steps), \
        "a step of bc_client_fix_text this test cannot read"
    mask = 0
    for value in parts_of.values():
        mask |= value
    out = {}
    for parts in range(1, mask + 1, 2):         # the torpedo fix is in all
        if parts & ~mask:
            continue
        text = ""
        for condition, yes, no in steps:
            take = yes if not condition \
                or parts & eval(condition, {}, parts_of) else no
            text += have[take] if take else ""
        out[parts] = text.encode("latin-1")
    return out


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_every_text_of_our_servers_file_is_known():
    """A text this list lacks turns us away from a server that needs it. Add
    its SHA-256 to host_file.KNOWN only if this client has what it adds."""
    root = Path(SERVER_DIR)
    source = (root / "src/shared/protocol/client_fix.c").read_text("latin-1")
    header = (root / "include/openbc/client_fix.h").read_text("latin-1")
    texts = _texts(source, header)
    unknown = {parts: hashlib.sha256(text).hexdigest()
               for parts, text in texts.items()
               if hashlib.sha256(text).hexdigest() not in host_file.KNOWN}
    assert texts and not unknown, unknown


SYSTEMS = [("--all-systems", "--torpedo-fix"),
           ("--all-systems", "--stations", "--torpedo-fix")]


@needs_server
def test_our_servers_offered_file_counts_as_held(tmp_path, monkeypatch):
    state, client, log = _played(tmp_path, monkeypatch, "--torpedo-fix")
    assert state == "in game", client.reason
    assert "kept OpenBCTorpedoFix" in log, log[-2000:]


@needs_server
def test_an_altered_offer_still_lets_us_play(tmp_path, monkeypatch):
    _alter_what_comes(monkeypatch)
    state, client, log = _played(tmp_path, monkeypatch, "--torpedo-fix")
    assert state == "in game", client.reason
    assert "could not keep OpenBCTorpedoFix" in log, log[-2000:]


@needs_systems
@pytest.mark.parametrize("switches", SYSTEMS)
def test_a_server_that_needs_its_file_lets_us_in(tmp_path, monkeypatch,
                                                 switches):
    state, client, log = _played(tmp_path, monkeypatch, *switches)
    assert state == "in game", client.reason
    assert "kept OpenBCTorpedoFix" in log, log[-2000:]


@needs_systems
def test_a_server_that_needs_a_changed_file_is_left(tmp_path, monkeypatch):
    _alter_what_comes(monkeypatch)
    state, client, log = _played(tmp_path, monkeypatch, *SYSTEMS[0])
    assert state == "closed"
    assert words(client.reason) == SENTENCE, client.reason
    assert "has not got OpenBCTorpedoFix" in log, log[-2000:]

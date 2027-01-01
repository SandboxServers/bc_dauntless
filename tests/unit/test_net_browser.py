"""The server lists: the GameSpy wire, the search against stand-ins on
127.0.0.1, and what the join screen does with them. No engine."""

import socket
import threading
import time

import pytest

from engine.net import browser
from engine.ui.join_server_panel import JoinServerPanel

from tests.unit.test_net_screens import SHIPS, _shown

MASTER, ONE, TWO, SILENT = 24192, 24193, 24194, 24195


def _answer(name, players, **more):
    said = dict(gamename="bcommander", gamever="60", location="1",
                hostname=name, missionscript="Multiplayer.Episode.Mission1",
                mapname="DM", numplayers=players, maxplayers=8,
                gamemode="openplaying", timelimit=-1, fraglimit=10,
                system="Multi1", password=0, **more)
    return "".join("\\%s\\%s" % kv for kv in said.items()).encode()


class _Server:
    """Answers "\\status\\" with these datagrams."""

    def __init__(self, port, *datagrams):
        self.asked = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.05)
        self.datagrams, self.done = datagrams, False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.done:
            try:
                data, sender = self.sock.recvfrom(100)
            except OSError:
                continue
            self.asked.append(data)
            for datagram in self.datagrams:
                self.sock.sendto(datagram, sender)

    def close(self):
        self.done = True
        self.thread.join()
        self.sock.close()


class _Master:
    """One visit to a master server's list."""

    def __init__(self, *ports, marker=True):
        self.said = b""
        self.list = b"".join(socket.inet_aton("127.0.0.1")
                             + p.to_bytes(2, "big") for p in ports)
        self.list += b"\\final\\" if marker else b""
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", MASTER))
        self.sock.listen(1)
        self.sock.settimeout(5)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(5)
            conn.sendall(b"\\basic\\\\secure\\ABCDEF")
            while not self.said.endswith(b"bcommander\\final\\"):
                self.said += conn.recv(500)
            for i in range(0, len(self.list), 5):    # in pieces
                conn.sendall(self.list[i:i + 5])

    def close(self):
        self.sock.close()
        self.thread.join()


@pytest.fixture
def stand_ins():
    made = []
    yield lambda thing: made.append(thing) or thing
    for thing in made:
        thing.close()


def _settings(**more):
    given = dict(lan_address="127.0.0.1", lan_ports=(ONE, TWO, SILENT),
                 masters=(("127.0.0.1", MASTER),), lan_wait=0.5,
                 answer_wait=0.5, master_wait=2.0)
    given.update(more)
    return browser.Settings(**given)


def _finish(search):
    search.join(20)
    return search.poll()


def test_the_answer_to_a_masters_challenge():
    # Both as openbc-server answers them (tests/integration checks that).
    assert browser.validation(b"ABCDEF") == b"zfmiAycI"
    assert len(browser.validation(b"a1B2c3")) == 8


def test_an_answer_in_two_datagrams_and_a_server_that_is_silent(stand_ins):
    first = _answer("Alpha", 2, player_0="Kirk")
    stand_ins(_Server(ONE, first + b"\\queryid\\2.1",
                      b"\\player_1\\Spock\\final\\\\queryid\\2.2"))
    stand_ins(_Server(TWO, b"\\gamename\\other\\hostname\\x\\final\\"))
    search = browser.Search("lan", _settings())
    servers, status = _finish(search)
    assert status == "done"
    (server,) = servers                     # another game's answer is not one
    assert (server.address, server.name, server.type, server.system) == \
        ("127.0.0.1:%d" % ONE, "Alpha", "DM", "Multi1")
    assert (server.players, server.max_players, server.version,
            server.password) == (2, 8, "60", False)
    assert server.player_names == ("Kirk", "Spock") and 0 <= server.ping < 500


def test_nobody_home():
    assert _finish(browser.Search("lan", _settings())) == ([], "done")


def test_a_passworded_servers_star_and_unsafe_text():
    said = browser.fields(_answer("*Secret\r\n" + "x" * 200, 0))
    said["password"] = "1"
    server = browser.server("127.0.0.1", ONE, said, 5)
    assert server.password and server.name.startswith("Secretxx")
    assert len(server.name) < 64 and "\n" not in server.name
    said["numplayers"] = "lots"
    assert browser.server("127.0.0.1", ONE, said, 5).players == 0
    assert browser.fields(b"\x01\x02") == {}


@pytest.mark.parametrize("marker", [True, False])
def test_the_internet_list(stand_ins, marker):
    master = stand_ins(_Master(ONE, TWO, ONE, marker=marker))
    one = stand_ins(_Server(ONE, _answer("Alpha", 1) + b"\\final\\"))
    stand_ins(_Server(TWO, _answer("Beta", 3) + b"\\final\\"))
    servers, status = _finish(browser.Search("internet", _settings()))
    assert status == "done" and one.asked == [b"\\status\\"]
    assert sorted(s.name for s in servers) == ["Alpha", "Beta"]
    assert master.said == (
        b"\\gamename\\bcommander\\validate\\zfmiAycI\\final\\\\queryid\\1.1"
        b"\\list\\cmp\\gamename\\bcommander\\final\\")


def test_no_master_answering():
    search = browser.Search("internet", _settings(master_wait=0.3))
    assert _finish(search) == ([], "no list")


def test_a_list_is_not_trusted_with_broadcast_addresses():
    entry = lambda ip, port: socket.inet_aton(ip) + port.to_bytes(2, "big")
    data = (entry("255.255.255.255", 1) + entry("224.0.0.1", 1)
            + entry("0.0.0.0", 1) + entry("127.0.0.1", 0)
            + entry("127.0.0.1", 9))
    assert browser.listed(data + b"\\final\\") == [("127.0.0.1", 9)]
    assert browser.listed(b"\\error\\no\\final\\") is None
    assert browser.listed(b"abc") is None


# -- nothing leaves the machine under test -------------------------------------

def test_the_real_addresses_are_refused_under_the_guard():
    assert browser.loopback_only()          # tests/conftest.py
    for kind in ("lan", "internet"):
        with pytest.raises(browser.NotLoopback):
            browser.Search(kind, browser.Settings())
    with pytest.raises(browser.NotLoopback):
        browser.Search("internet", _settings(masters=(("localhost.x", 1),)))


def test_a_listed_address_elsewhere_fails_the_search(monkeypatch):
    search = browser.Search.__new__(browser.Search)
    monkeypatch.setattr(browser.socket.socket, "sendto",
                        lambda *a: pytest.fail("sent"))
    search._stopped = threading.Event()
    with pytest.raises(browser.NotLoopback):
        search._ask([("192.0.2.1", 1)], 0.1)


def test_where_normal_use_goes_and_how_that_is_overridden(monkeypatch):
    for name in ("LAN_ADDRESS", "LAN_PORTS", "MASTERS"):
        monkeypatch.delenv("DAUNTLESS_" + name, raising=False)
    usual = browser.Settings.from_environment()
    assert usual.lan_address == "255.255.255.255"
    assert (usual.lan_ports[0], usual.lan_ports[-1]) == (22101, 22201)
    assert usual.masters[0] == ("master.333networks.com", 28900)
    monkeypatch.setenv("DAUNTLESS_LAN_ADDRESS", "127.0.0.1")
    monkeypatch.setenv("DAUNTLESS_LAN_PORTS", "24190-24192,24199")
    monkeypatch.setenv("DAUNTLESS_MASTERS", "127.0.0.1:24192")
    ours = browser.Settings.from_environment()
    assert ours.lan_ports == (24190, 24191, 24192, 24199)
    assert ours.masters == (("127.0.0.1", 24192),)
    monkeypatch.setenv("DAUNTLESS_MASTERS", "nonsense")
    assert browser.Settings.from_environment().masters == ()


# -- the join screen -----------------------------------------------------------

def _found(name, port, ping, players):
    said = browser.fields(_answer(name, players))
    return browser.server("127.0.0.1", port, said, ping)


class _Search:
    def __init__(self, kind):
        self.kind, self.stopped = kind, False
        self.found = [_found("Zulu", ONE, 10, 1), _found("Alpha", TWO, 90, 5)]

    def poll(self):
        return list(self.found), "done"

    def stop(self):
        self.stopped = True


def _panel():
    made = []

    def search(kind):
        made.append(_Search(kind))
        return made[-1]

    panel = JoinServerPanel(
        connect=lambda *a: pytest.fail("joined"), ships=lambda: SHIPS,
        on_joined=None, search=search,
        initial=lambda: {"address": "127.0.0.1:22101", "name": "Player",
                         "ship": "Galaxy", "password": ""})
    panel.open()
    return panel, made


def test_opening_the_screen_searches_nothing():
    panel, made = _panel()
    shown = _shown(panel)["browse"]
    assert shown["tab"] == "direct" and shown["rows"] == [] and not made
    panel.dispatch_event("refresh")
    assert not made


def test_a_list_is_searched_when_opened_and_a_pick_fills_the_address():
    panel, made = _panel()
    panel.dispatch_event("tab:lan")
    shown = _shown(panel)["browse"]
    assert [s.kind for s in made] == ["lan"]
    assert [r["name"] for r in shown["rows"]] == ["Zulu", "Alpha"]  # by ping
    assert shown["status"] == "2 servers found."
    assert shown["rows"][0]["players"] == "1/8"
    panel.dispatch_event("sort:name")
    assert _shown(panel)["browse"]["rows"][0]["name"] == "Alpha"
    panel.dispatch_event("pick:127.0.0.1:%d" % TWO)
    assert _shown(panel)["address"] == "127.0.0.1:%d" % TWO
    panel.dispatch_event("pick:10.9.9.9:1")             # not on the list
    panel.invalidate()
    assert _shown(panel)["address"] == "127.0.0.1:%d" % TWO

    panel.dispatch_event("tab:internet")
    assert made[0].stopped and made[1].kind == "internet"
    panel.dispatch_event("refresh")
    assert made[1].stopped and len(made) == 3
    panel.dispatch_event("cancel")
    assert made[2].stopped and not panel.is_open()
    panel.open()
    assert _shown(panel)["browse"]["tab"] == "direct" and len(made) == 3

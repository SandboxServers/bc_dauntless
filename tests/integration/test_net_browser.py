"""The server lists against real openbc-servers on 127.0.0.1, then a join of
the one picked. Needs what test_net_match.py's server test needs."""

import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from engine.net import browser, mission
from engine.ui.join_server_panel import JoinServerPanel

from tests.unit.test_net_browser import _Master

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORTS = (24190, 24191)

pytestmark = pytest.mark.skipif(not SERVER_DIR,
                                reason="DAUNTLESS_TEST_SERVER_DIR not set")


@pytest.fixture
def servers(tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    procs = []
    for port, more in zip(PORTS, (["-n", "Open Room"],
                                  ["-n", "Locked Room", "--password",
                                   "picard"])):
        procs.append(subprocess.Popen(
            [str(binary), "-p", str(port), "--bind", "127.0.0.1",
             "--no-master", "--no-lan", "--manifest",
             "manifests/vanilla-1.1.json", "--data", "data/vanilla-1.1",
             "--log-file", str(tmp_path / ("%d.log" % port))] + more,
            cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(1.5)
    yield PORTS
    for proc in procs:
        proc.kill()
        proc.wait()


def _search(kind):
    return browser.Search(kind, browser.Settings(
        lan_address="127.0.0.1", lan_ports=PORTS,
        masters=(("127.0.0.1", 24192),), lan_wait=1.0, answer_wait=1.0))


def test_the_server_agrees_on_the_validation(servers):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(3)
        for challenge in (b"ABCDEF", b"q7Zk~2"):
            s.sendto(b"\\secure\\" + challenge, ("127.0.0.1", servers[0]))
            said = browser.fields(s.recv(4096))
            assert said["validate"].encode() == browser.validation(challenge)


@pytest.mark.parametrize("kind", ["lan", "internet"])
def test_both_lists_then_join_the_one_picked(servers, kind):
    master = _Master(*servers) if kind == "internet" else None
    joined, frames = [], []
    panel = JoinServerPanel(
        connect=mission.connect, search=_search,
        ships=lambda: [("Galaxy", "Galaxy")],
        on_joined=lambda client, ship: joined.append(client),
        initial=lambda: {"address": "127.0.0.1:1", "name": "Ours",
                         "ship": "Galaxy", "password": ""})
    panel.open()
    panel.dispatch_event("tab:" + kind)
    end = time.monotonic() + 30
    while True:
        began = time.perf_counter()
        panel.render_payload()                  # one frame
        frames.append(time.perf_counter() - began)
        found, status = panel._servers()
        if status != "searching":
            break
        assert time.monotonic() < end
        time.sleep(1 / 60)
    if master:
        master.close()
    print(kind, found, "slowest frame %.1f ms" % (max(frames) * 1000))
    by_name = {s.name: s for s in found}
    assert set(by_name) == {"Open Room", "Locked Room"}
    locked = by_name["Locked Room"]
    assert locked.password and not by_name["Open Room"].password
    assert (locked.type, locked.players, locked.version) == ("DM", 0, "60")
    assert max(frames) < 0.05

    panel.dispatch_event("pick:" + locked.address)
    panel.dispatch_event("set:password:picard")
    panel.dispatch_event("join")
    end = time.monotonic() + 30
    while panel.connecting:
        assert time.monotonic() < end
        panel.render_payload()
        time.sleep(0.01)
    assert panel.error == "" and joined
    joined[0].leave()

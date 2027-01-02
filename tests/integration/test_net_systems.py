"""A host with every map and the single-player systems: we warp through several
systems in one session, and another player sees it. Such a host turns away a
game without its script file, which ours does not take, so the test stands in
as one that holds it (see test_net_host_file.py for what a player meets).

Needs DAUNTLESS_TEST_SERVER_DIR with a server that has --all-systems; it runs
on 127.0.0.1 and tells no master.
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

import App

from engine import paths
from engine.appc import warp
from engine.appc.windows import TacticalControlWindow
from engine.core.loop import TICK_DELTA
from engine.net import features, messages as msg
from engine.net.client import Client
from engine.net.codec import Reader, Writer
from engine.net.features import host_file, warp as net_warp
from engine.net.file_check import file_hash, parse_request
from engine.net.name_hash import string_hash
from engine.net.session import Session

from tests.integration.test_net_warp import (          # noqa: F401
    SERVER_DIR, _match, _other, _run, _set_of, _tunnel, game)
from engine.core.loop import GameLoop
from engine.appc import dash
from engine.net import ship_state

PORT = 24132

# One region of five single-player systems, two other maps, and back.
TRIP = ("Systems.Itari.Itari3", "Systems.XiEntrades.XiEntrades5",
        "Systems.Tevron.Tevron2", "Systems.Poseidon.Poseidon1",
        "Systems.Multi1.Multi1", "Systems.Alioth.Alioth4",
        "Systems.DryDock.DryDock", "Systems.Albirea.Albirea2")


def _hold_the_file(monkeypatch):
    """Answer as a game that has the host's file: its hash, from the offer."""
    held = {}

    def sent(client, m):
        r = Reader(m[1:])
        r.raw(r.u16())
        held[client] = file_hash(r.raw(r.left()))
        client.session.send(bytes([host_file.FILE_DECLINED]))

    def asked(client, m):
        round_, folder, pattern, _ = parse_request(m)
        if round_ != host_file.ROUND or pattern:
            return False
        w = Writer().u8(0x21).u8(round_)
        w.u32(string_hash(folder, client.tables))
        if client in held:
            w.u16(1).u32(string_hash("OpenBCTorpedoFix.py", client.tables))
            w.u32(held[client])
        else:
            w.u16(0)
        client.session.send(w.u8(0).bytes())

    monkeypatch.setitem(host_file.MESSAGES, host_file.FILE, sent)
    monkeypatch.setitem(host_file.MESSAGES, host_file.CHECK, asked)


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_a_run_through_several_systems(game, tmp_path, monkeypatch):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    _hold_the_file(monkeypatch)
    log = tmp_path / "s.log"
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--system", "8", "--all-systems", "--torpedo-fix",
         "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(log)],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _trip(game, log)
    finally:
        proc.kill()
        proc.wait()
        print(log.read_text(errors="replace")[-4000:] if log.exists() else "")


def _trip(game, log):
    def client(name):
        c = Client(Session("127.0.0.1", PORT, name), paths.game_root())
        c.open()
        return c

    def until(done, *pumps, seconds=60):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "timed out: " + str(done())
            for pump in pumps:
                pump()
            time.sleep(0.005)

    ours, theirs = client("Ours"), client("Theirs")
    until(lambda: ours.state == theirs.state == "in game",
          ours.update, theirs.update)
    assert ours.system_index == 8, ours.system_index
    assert msg.SINGLE_SYSTEMS in ours.maps and len(ours.maps) >= 9, ours.maps

    match = _match(game, ours)
    loop = GameLoop()

    # A course to every map and system the host has, not only to where we are.
    db = App.g_kLocalizationManager.Load("data/TGL/Bridge Menus.tgl")
    menu = TacticalControlWindow.GetInstance().FindMenu(
        db.GetString("Helm")).GetSubmenuW(db.GetString("Set Course"))
    offered = [c.GetLabel().replace(" ", "").lower() for c in menu._children]
    for name in ("Albirea", "Poseidon", "Itari", "Tevron", "XiEntrades"):
        assert name.lower() in offered, (name, offered)

    assert any(o.startswith("mregion") for o in offered), offered

    def our_tick():
        match.tick(time.monotonic())
        loop.tick()
        dash.tick(match.player_ship, TICK_DELTA)
        time.sleep(max(0.0, TICK_DELTA - 0.01))

    until(lambda: match.own_id in theirs.ships, our_tick, theirs.update)
    seat = theirs.settings.seat
    other = _other(player=theirs.player, seat=seat)
    other.object_id = msg.first_ship_id(seat)
    other.systems = ship_state.fresh_systems(match.player_ship)
    theirs.session.send(msg.create_ship(other))
    until(lambda: other.object_id in match.ships, our_tick, theirs.update)
    ship = match.ships[other.object_id]

    for module in TRIP:
        region = module.rsplit(".", 1)[-1]
        # They go first and we follow.
        theirs.session.send(net_warp.start_warp(
            other.object_id, module, (10.0, 20.0, 30.0), 2.0))
        until(lambda: _set_of(ship) == region, our_tick, theirs.update)
        _tunnel()
        warp.WarpSequence_Create(match.player_ship, module,
                                 placement="Player Start").Play()
        until(lambda: _set_of(match.player_ship) == region
              and match.player_ship.GetWarpEngineSubsystem()
              .GetWarpSequence() is None, our_tick, theirs.update)
        until(lambda: App.g_kSetManager.get_explicit_rendered_set().GetName()
              == region, our_tick, theirs.update, seconds=10)
        print("arrived", region, len(App.g_kSetManager.get_explicit_rendered_set()
                                     .GetClassObjectList(App.CT_PLANET)))
    ours.leave()
    theirs.leave()
    text = log.read_text(errors="replace")
    assert "has not got" not in text and "could not keep" not in text


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_stations_are_there_after_a_warp(game, tmp_path, monkeypatch):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    _hold_the_file(monkeypatch)
    log = tmp_path / "s.log"
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT + 1), "--bind", "127.0.0.1",
         "--no-master", "--no-lan", "--system", "8", "--all-systems",
         "--stations", "--torpedo-fix",
         "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(log)],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        c = Client(Session("127.0.0.1", PORT + 1, "Ours"), paths.game_root())
        c.open()
        end = time.monotonic() + 60
        while c.state != "in game":
            assert time.monotonic() < end, c.reason
            c.update()
            time.sleep(0.01)
        match = _match(game, c)
        loop = GameLoop()

        def fly(done, seconds=60):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, (
                    _set_of(match.player_ship),
                    {i: (s.GetName(), _set_of(s))
                     for i, s in match.ships.items()})
                match.tick(time.monotonic())
                loop.tick()
                dash.tick(match.player_ship, TICK_DELTA)
                time.sleep(max(0.0, TICK_DELTA - 0.01))

        fly(lambda: match.own_id, 20)
        _run(match, 1.0)
        _tunnel()
        warp.WarpSequence_Create(
            match.player_ship, "Systems.Starbase12.Starbase12",
            placement="Player Start").Play()
        fly(lambda: _set_of(match.player_ship) == "Starbase12"
            and len(match.ships) >= 1)
        print("stations", [(s.GetName(), _set_of(s))
                           for s in match.ships.values()])
        assert any(_set_of(s) == "Starbase12" for s in match.ships.values())

        # One of each station, the host's: none of the regions' own beside it.
        for region, name in (("Vesuvi5", "GekiStation"),
                             ("Vesuvi6", "Facility")):
            here = App.g_kSetManager.GetSet(region)
            assert here is not None, region
            theirs = [s for s in match.ships.values() if _set_of(s) == region]
            assert len(theirs) == 1, (region, [s.GetName() for s in theirs])
            stations = [o.GetName() for o in
                        here.GetClassObjectList(App.CT_SHIP)
                        if o.GetName().startswith(name)]
            assert stations == [theirs[0].GetName()], stations

        # No shuttle traffic of our own at the starbase, long as we may stay.
        _run(match, 20.0)
        assert not [o.GetName() for o in App.g_kSetManager.GetSet(
            "Starbase12").GetClassObjectList(App.CT_SHIP)
            if "Shuttle" in o.GetName()]

        # Dock is off at the starbase, and the game's own again once we leave.
        import Bridge.BridgeUtils
        import Systems.Starbase12.Starbase12_S as starbase
        pressed = []

        class _Button:
            def SetDisabled(self):
                pressed.append("off")

            def SetEnabled(self):
                pressed.append("on")

        monkeypatch.setattr(Bridge.BridgeUtils, "GetDockButton", _Button)
        starbase.SetupGraffSet()
        assert pressed == ["off"], pressed
        ours = starbase.SetupGraffSet
        features.call("stopped")
        assert starbase.SetupGraffSet is not ours   # the game's own again
        assert starbase.SetupGraffSet.__module__ == starbase.__name__
        c.leave()
    finally:
        proc.kill()
        proc.wait()
        print(log.read_text(errors="replace")[-4000:] if log.exists() else "")

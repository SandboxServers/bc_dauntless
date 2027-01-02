# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Docking at a server's Starbase 12: the game's flight in, Graff, the refill
and the flight out, with the repair the server's.

Needs DAUNTLESS_TEST_SERVER_DIR with a server that has --stations and repairs
at its dock (DAUNTLESS_TEST_SERVER_BIN names another binary than its build's).
It runs on 127.0.0.1 and tells no master.
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

import App

from engine import paths, warp_vfx
from engine.appc import dash, ship_death, warp
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.core.loop import GameLoop, TICK_DELTA
from engine.net import features, mission
from engine.net.codec import Writer
from engine.net.features import host_file

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24163


def _repairs_at_its_dock():
    fix = Path(SERVER_DIR, "src/shared/protocol/client_fix.c")
    return SERVER_DIR and fix.is_file() \
        and host_file.DOCKING.decode() in fix.read_text("latin-1")


def _collision(ship_id, force):
    """A hit on the nose, as our own game reports one."""
    w = Writer().u8(0x15).i32(0x8124).i32(0x800050).i32(0).i32(ship_id)
    return w.u8(1).cv3(0.0, 1.0, 0.0).u8(200).f32(force).bytes()


@pytest.fixture
def joined(tmp_path, monkeypatch):
    root = Path(SERVER_DIR)
    binary = os.environ.get("DAUNTLESS_TEST_SERVER_BIN") or str(next(
        root.glob("build*/openbc-server.exe" if os.name == "nt"
                  else "build*/openbc-server")))
    log = tmp_path / "s.log"
    loop = GameLoop()
    monkeypatch.setenv("DAUNTLESS_JOIN", "127.0.0.1:%d" % PORT)
    monkeypatch.setenv("DAUNTLESS_PLAYER_NAME", "Kirk")
    monkeypatch.setenv("DAUNTLESS_SHIP", "Galaxy")
    monkeypatch.delenv("DAUNTLESS_PASSWORD", raising=False)
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(host_file, "_held", None)
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    proc = subprocess.Popen(
        [binary, "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--system", "8", "--all-systems", "--stations",
         "--torpedo-fix", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(log)],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.5)
        mission.Initialize(pMission=episode.GetCurrentMission())
        yield mission._world, loop, log
    finally:
        mission.shutdown()
        proc.kill()
        proc.wait()
        warp.configure_warp_vfx()
        warp_vfx.get().stop()
        ship_death.reset()
        App.g_kSetManager.DeleteAllSets()
        _set_current_game(None)
        print(log.read_text(errors="replace")[-3000:] if log.exists() else "")


@pytest.mark.skipif(not _repairs_at_its_dock(),
                    reason="needs a server that repairs at its dock")
def test_docking_at_a_servers_starbase(joined, monkeypatch):
    match, loop, log = joined

    def run(done, seconds, what):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, what
            match.tick(time.monotonic())
            loop.tick()
            dash.tick(match.player_ship, TICK_DELTA)
            time.sleep(max(0.0, TICK_DELTA - 0.01))

    def here():
        return match.player_ship.GetContainingSet().GetName()

    def station():
        return next((s for s in match.ships.values()
                     if s.GetName() == "Starbase 12"), None)

    run(lambda: match.own_id, 20, "no ship")
    assert host_file.docks()
    vfx = warp_vfx.get()
    warp.configure_warp_vfx(
        enabled=lambda: True, stop=vfx.stop,
        start=lambda heading, t_align, t_transit, vantage=None,
        dst_vantage=None, t_hold=0.0: vfx.start(
            heading, t_align, t_transit, App.g_kUtopiaModule.GetGameTime(),
            vantage, dst_vantage, t_hold=t_hold),
        vantage_of=lambda key: (1.0, 2.0, 3.0))
    warp.WarpSequence_Create(match.player_ship,
                             "Systems.Starbase12.Starbase12",
                             placement="Player Start").Play()
    ship = match.player_ship
    run(lambda: here() == "Starbase12" and station() is not None
        and ship.GetWarpEngineSubsystem().GetWarpSequence() is None,
        90, "not at the starbase")

    import Bridge.BridgeUtils
    import Systems.Starbase12.Starbase12_S as starbase
    button = Bridge.BridgeUtils.GetDockButton()
    print("dock button", type(button), button.IsEnabled())
    assert button.IsEnabled()
    said = []
    import Bridge.Characters.Graff
    greet = Bridge.Characters.Graff.SayGreeting
    monkeypatch.setattr(Bridge.Characters.Graff, "SayGreeting",
                        lambda action: said.append(1) or greet(action))

    # Hurt by the server, and short of torpedoes and probes.
    hull, shields = ship.GetHull(), ship.GetShields()

    def whole():
        return hull.GetConditionPercentage() > 0.999 and all(
            shields.GetCurShields(f) > shields.GetMaxShields(f) * 0.98
            for f in range(App.ShieldClass.NUM_SHIELDS))

    def wait(seconds):
        until = time.monotonic() + seconds
        run(lambda: time.monotonic() > until, seconds + 30, "a wait")

    wait(2.0)
    for _ in range(4):
        match.client.session.send(_collision(match.own_id, 4000.0))
        wait(0.5)
    run(lambda: not whole(), 20, "the server did not hurt us")
    torpedoes = ship.GetTorpedoSystem()
    full = torpedoes.GetNumAvailableTorpsToType(0)
    torpedoes.LoadAmmoType(0, -10)
    assert torpedoes.GetNumAvailableTorpsToType(0) == full - 10
    ship.GetSensorSubsystem().SetNumProbes(0)
    assert "repaired" not in log.read_text(errors="replace")

    starbase.DockStarbase()
    pSet = ship.GetContainingSet()
    run(lambda: pSet.GetCamera("DockingCam"), 20, "no cutscene")
    run(lambda: "slot=1 repaired" in log.read_text(errors="replace"),
        150, "the server did not repair us at the dock")
    run(whole, 20, "the repair did not reach our ship")
    run(lambda: not pSet.GetCamera("DockingCam"), 200, "the flight out")
    assert App.g_kUtopiaModule.GetCurrentStarbaseTorpedoLoad(0) == -1
    assert ship.GetSensorSubsystem().GetNumProbes() > 0
    assert ship.GetContainingSet() is pSet
    assert said, "Graff did not greet us"
    assert not App.TopWindow_GetTopWindow().IsCutsceneMode()

    # A ship lost on the way in: the cutscene ends and the next one is free.
    starbase.DockStarbase()
    run(lambda: pSet.GetCamera("DockingCam"), 20, "no second cutscene")
    assert App.TopWindow_GetTopWindow().IsCutsceneMode()
    features.event(match, ("exploding", match.own_id))
    assert not pSet.GetCamera("DockingCam")
    assert not App.TopWindow_GetTopWindow().IsCutsceneMode()
    assert torpedoes.GetNumAvailableTorpsToType(0) == full

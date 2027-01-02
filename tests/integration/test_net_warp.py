"""Warp in a match, in the engine, and through a real server.

The server test needs DAUNTLESS_TEST_SERVER_DIR as test_net_match does; it
runs on 127.0.0.1 and tells no master.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import App

from engine import paths, warp_vfx
from engine.appc import dash, warp, warp_button
from engine.core.loop import GameLoop, TICK_DELTA
from engine.net import features, messages as msg, ship_state, world
from engine.net.client import Client
from engine.net.features import warp as net_warp
from engine.net.session import Session
from tests.helpers.fresh_world import _fresh_world

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24130
OTHER = 0x4003FFFF


class _Wire:
    def __init__(self):
        self.sent, self.name = [], "Ours"

    def send(self, message, reliable=True):
        self.sent.append(message)

    def warps(self):
        return [net_warp.parse_start_warp(m) for m in self.sent
                if m[0] == net_warp.START_WARP]


class _Told(Client):
    """A client that has been told what the test says."""

    def __init__(self):
        super().__init__(_Wire(), None)
        self.state, self.system_index = "in game", 8
        self.settings = msg.Settings(0.0, True, 0, "")
        self.said = []

    @property
    def player(self):
        return 2

    def update(self):
        for m in self.said:
            self._handle(m)
        self.said = []
        out, self.events = self.events, []
        return out


@pytest.fixture
def game(monkeypatch):
    game = _fresh_world()
    import Bridge.TacticalMenuHandlers as tactical
    monkeypatch.setattr(tactical, "UpdateOrders", lambda *a, **k: None)
    saved = sys.modules.pop("Bridge.HelmMenuHandlers", None)
    import Bridge.HelmMenuHandlers as helm
    helm.CreateMenus()
    warp.configure_warp_hooks(realize=None, teardown=None)
    yield game
    features.call("stopped")            # a test's match is left as a real one is
    warp.configure_warp_vfx()
    warp_vfx.get().stop()
    if saved is not None:
        sys.modules["Bridge.HelmMenuHandlers"] = saved


def _match(game, client):
    from engine.net import mission
    pSet = world.load_region(world.region_name(client.system_index))
    ship = mission.new_ship(pSet, "Galaxy")
    match = world.World(client, pSet, ship, 3,
                        lambda: mission.new_ship(pSet, "Galaxy"))
    features.call("started", match, None)
    return match


def _other(region="Albirea3", player=None, seat=1):
    return msg.ShipCreate(OTHER, 3, (25.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0),
                          0.0, "Kirk", region, seat=seat, player=player)


def _set_of(ship):
    return ship.GetContainingSet().GetName()


def _tunnel():
    """As the host sets it up, without a renderer."""
    vfx = warp_vfx.get()

    def start(heading, t_align, t_transit, vantage=None, dst_vantage=None,
              t_hold=0.0):
        vfx.start(heading, t_align, t_transit,
                  App.g_kUtopiaModule.GetGameTime(), vantage, dst_vantage,
                  t_hold=t_hold)

    warp.configure_warp_vfx(enabled=lambda: True, start=start, stop=vfx.stop,
                            vantage_of=lambda key: (1.0, 2.0, 3.0))


def _run(match, seconds, until=None):
    loop = GameLoop()
    for _ in range(int(seconds / TICK_DELTA)):
        match.tick(time.monotonic())
        loop.tick()
        dash.tick(match.player_ship, TICK_DELTA)
        if until is not None and until():
            return True
    return until is None


def _go(match, module, tunnel):
    """The course button, or the warp sequence itself. Both take the tunnel:
    a match's regions have no system map to dash across."""
    _tunnel()
    if tunnel:
        warp.WarpSequence_Create(match.player_ship, module,
                                 placement="Player Start").Play()
    else:
        _press(module)


def _press(module):
    button = App.SortedRegionMenu_GetWarpButton()
    button.SetDestination(module)
    warp_button.press(button)


def test_the_map_starts_in_its_own_region_and_offers_the_others(game):
    match = _match(game, _Told())
    assert match.set.GetName() == "Albirea3"
    for name in ("Albirea1", "Albirea2"):
        assert App.g_kSetManager.GetSet(name).GetObject("Player Start")
    db = App.g_kLocalizationManager.Load("data/TGL/Bridge Menus.tgl")
    from engine.appc.windows import TacticalControlWindow
    course = TacticalControlWindow.GetInstance().FindMenu(
        db.GetString("Helm")).GetSubmenuW(db.GetString("Set Course"))
    systems = App.g_kLocalizationManager.Load("data/TGL/Systems.TGL")
    assert course.GetSubmenuW(systems.GetString("Albirea")) is not None


@pytest.mark.parametrize("tunnel", [False, True])
def test_our_warp_is_told_once_and_we_arrive(game, tunnel):
    told = _Told()
    match = _match(game, told)
    match.tick(1.0)
    told.session.sent.clear()
    _go(match, "Systems.Albirea.Albirea1", tunnel)
    assert _run(match, 60.0,
                lambda: _set_of(match.player_ship) == "Albirea1"
                and not dash.is_dashing(match.player_ship))
    _run(match, 8.0)
    (ship, region, point, seconds), = told.session.warps()
    assert (ship, region) == (match.own_id, "Albirea1")
    # The host lets us out after that and 3.55 s more: not before the engine does.
    assert seconds == 5.0          # as the original's game tells it
    assert point != (0.0, 0.0, 0.0)


@pytest.mark.parametrize("tunnel", [False, True], ids=["button", "sequence"])
def test_a_warp_inside_our_own_region_is_told_once_each_time(game, tunnel):
    told = _Told()
    match = _match(game, told)
    match.tick(time.monotonic())
    ship = match.player_ship
    for count in (1, 2):
        _go(match, "Systems.Albirea.Albirea3", tunnel)
        assert _run(match, 60.0, lambda: net_warp._sequence(ship) is None
                    and _set_of(ship) == "Albirea3")
        warps = told.session.warps()
        assert len(warps) == count
        assert warps[-1][:2] == (match.own_id, "Albirea3")
        assert warps[-1][3] == 5.0


def test_another_ship_leaves_and_comes_back_to_our_region(game):
    told = _Told()
    match = _match(game, told)
    told.ships[OTHER] = _other()
    told.events = [("ship", told.ships[OTHER])]
    match.tick(1.0)
    ship = match.ships[OTHER]
    ours = match.player_ship

    told.said = [net_warp.start_warp(OTHER, "Systems.Albirea.Albirea1",
                                     (1.0, 2.0, 3.0), 5.0)]
    match.tick(1.1)
    match.tick(1.1 + net_warp.DEPART_S)     # seen to fly off, then gone
    assert _set_of(ship) == net_warp.ELSEWHERE
    assert ours.GetContainingSet().GetObject("Kirk") is None

    told.said = [b"\x1f" + OTHER.to_bytes(4, "little")
                 + (9).to_bytes(4, "little") + b"Albirea1\0"]
    match.tick(5.0)
    assert _set_of(ship) == "Albirea1"
    _run(match, 4.0)
    at = ship.GetWorldLocation()
    assert (at.x, at.y, at.z) == pytest.approx((1.0, 2.0, 3.0), abs=0.5)

    told.said = [net_warp.start_warp(OTHER, "Systems.Albirea.Albirea3",
                                     (40.0, 0.0, 0.0), 5.0),
                 b"\x1f" + OTHER.to_bytes(4, "little")
                 + (9).to_bytes(4, "little") + b"Albirea3\0"]
    match.tick(9.0)
    assert ours.GetContainingSet().GetObject("Kirk") is ship

    told.events = [("gone", OTHER)]
    match.tick(9.1)
    assert App.IsNull(App.g_kSetManager.GetSet("Albirea3").GetObject("Kirk"))


def test_one_who_is_elsewhere_when_we_join_is_not_here(game):
    told = _Told()
    told.ships[OTHER] = _other("Albirea2")
    match = _match(game, told)
    match.tick(1.0)
    assert _set_of(match.ships[OTHER]) == "Albirea2"
    told.events = [("gone", OTHER)]
    match.tick(1.1)
    assert App.IsNull(App.g_kSetManager.GetSet("Albirea2").GetObject("Kirk"))


@pytest.mark.parametrize("tunnel", [False, True])
@pytest.mark.parametrize("end", ["restart", "lost"])
def test_a_warp_cut_short_leaves_us_in_charge(game, tunnel, end):
    from engine.appc import ship_death
    told = _Told()
    match = _match(game, told)
    match.tick(1.0)
    first = match.player_ship
    _go(match, "Systems.Albirea.Albirea1", tunnel)
    if tunnel:
        assert _run(match, 30.0, lambda: _set_of(first) == "warp")
    else:
        assert _run(match, 30.0, lambda: bool(told.session.warps()))
    told.session.sent.clear()
    if end == "restart":
        told.said = [bytes([msg.RESTART])]
    else:
        told.events = [("exploding", match.own_id, 2.0)]
    match.tick(time.monotonic())
    try:
        # A restart gives a fresh ship at once; a lost one waits out its burning.
        ship = match.player_ship
        assert (ship is not first) == (end == "restart")
        assert _set_of(ship) == "Albirea3"
        assert App.g_kSetManager.get_explicit_rendered_set() is match.set
        assert not dash.is_dashing(ship)
        assert ship.GetWarpEngineSubsystem().GetWarpSequence() is None
        # Nothing of the old warp happens later.
        _run(match, 45.0)
        here = _set_of(match.player_ship)
        assert here == "Albirea3", here
        assert App.g_kSetManager.get_explicit_rendered_set() is match.set
    finally:
        ship_death.reset()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_two_players_warp_through_a_server(game, tmp_path):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    log = tmp_path / "s.log"
    proc = subprocess.Popen(
        [str(binary), "-p", str(PORT), "--bind", "127.0.0.1", "--no-master",
         "--no-lan", "--system", "8", "--manifest", "manifests/vanilla-1.1.json",
         "--data", "data/vanilla-1.1", "--log-file", str(log)],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _two_players(game)
    finally:
        proc.kill()
        proc.wait()
        print(log.read_text(errors="replace")[-3000:] if log.exists() else "")


def _two_players(game):
    def client(name):
        c = Client(Session("127.0.0.1", PORT, name), paths.game_root())
        c.open()
        return c

    heard = []

    def until(done, *pumps, seconds=40):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "timed out"
            for pump in pumps:
                pump()
            time.sleep(0.01)

    ours, theirs = client("Ours"), client("Theirs")
    until(lambda: ours.state == theirs.state == "in game",
          ours.update, theirs.update)
    assert ours.system_index == 8

    read = theirs._handle

    def note(m):
        if m[0] in (net_warp.START_WARP, net_warp.ENTER_SET):
            heard.append((time.monotonic(), m))
        read(m)

    theirs._handle = note
    match = _match(game, ours)
    loop = GameLoop()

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

    # They warp: they are gone from here, and the host says when they arrive.
    theirs.session.send(net_warp.start_warp(
        other.object_id, "Systems.Albirea.Albirea2", (10.0, 20.0, 30.0), 2.0))
    until(lambda: _set_of(ship) == net_warp.ELSEWHERE, our_tick, theirs.update)
    until(lambda: _set_of(ship) == "Albirea2", our_tick, theirs.update)

    # We follow them.
    heard.clear()
    began = time.monotonic()
    _press("Systems.Albirea.Albirea2")
    until(lambda: any(m[0] == net_warp.ENTER_SET for _, m in heard),
          our_tick, theirs.update)
    until(lambda: _set_of(match.player_ship) == "Albirea2"
          and not dash.is_dashing(match.player_ship), our_tick, theirs.update)
    told = [(round(t - began, 1), m) for t, m in heard]
    assert [m[0] for _, m in told] == [net_warp.START_WARP, net_warp.ENTER_SET]
    assert net_warp.parse_start_warp(told[0][1])[:2] == (match.own_id, "Albirea2")
    assert net_warp.parse_enter_set(told[1][1]) == (match.own_id, "Albirea2")
    assert _set_of(ship) == match.player_ship.GetContainingSet().GetName()

    # In the same place again, the host sends us their movement.
    clock = [theirs.settings.game_time + time.monotonic() - began + 60.0]

    def they_fly():
        clock[0] += 0.02
        theirs.session.send(msg.state(other.object_id, clock[0], (0, 1, 0),
                                      (0, 0, 1), 0.0,
                                      position=(50.0, 60.0, 5.0)),
                            reliable=False)
        theirs.update()

    until(lambda: ship.GetWorldLocation().x == pytest.approx(50.0, abs=0.5),
          our_tick, they_fly)

    # A third, joining now, is told where each ship is.
    third = client("Third")
    until(lambda: third.state == "in game" and len(third.ships) == 2,
          our_tick, theirs.update, third.update)
    assert {s.system for s in third.ships.values()} == {"Albirea2"}
    third.leave()
    ours.leave()
    theirs.leave()


def test_a_match_warps_at_the_originals_pace_and_leaving_gives_ours_back():
    from engine.appc import warp
    from engine.net.features import warp as feature

    def hop(distance):
        return warp._transit_duration((0.0, 0.0, 0.0), (distance, 0.0, 0.0))

    feature._fly_at_our_own_pace()
    own = hop(150.0)
    feature._fly_at_match_pace()
    feature._fly_at_match_pace()
    assert hop(0.0) == hop(150.0) == hop(9000.0) == 5.0
    feature._fly_at_our_own_pace()
    assert hop(150.0) == own != 5.0


def test_a_match_has_no_shuttle_traffic_of_our_own():
    from engine.net.features import warp as feature
    from engine.systems import shuttle_service

    feature._shuttles_again()
    shuttle_service.set_enabled(True)
    feature._no_shuttles()
    feature._no_shuttles()
    assert not shuttle_service.enabled()
    feature._shuttles_again()
    assert shuttle_service.enabled()



def _draws(numbers):
    left = iter(numbers)
    return lambda *_: next(left)


def test_our_exit_is_drawn_in_a_region_the_warp_itself_builds(game, monkeypatch):
    """Two who warped to a single-player system came out on its one fixed point;
    the first of them told the host (0, 0, 0)."""
    told = _Told()
    match = _match(game, told)
    match.tick(1.0)
    told.session.sent.clear()
    assert App.g_kSetManager.GetSet("Beol1") is None
    monkeypatch.setattr(net_warp.random, "randrange",
                        _draws([150, 60, 130] * 10))
    _go(match, "Systems.Beol.Beol1", True)
    assert _run(match, 60.0, lambda: _set_of(match.player_ship) == "Beol1")
    _run(match, 8.0)
    (_, region, point, _), = told.session.warps()
    assert region == "Beol1"
    assert point == pytest.approx((50.0, -40.0, 30.0))
    at = match.player_ship.GetWorldLocation()
    assert (at.x, at.y, at.z) == pytest.approx(point, abs=0.5)


def test_an_exit_with_somebody_on_it_is_drawn_again(game, monkeypatch):
    told = _Told()
    match = _match(game, told)
    told.ships[OTHER] = _other()
    told.events = [("ship", told.ships[OTHER])]
    match.tick(1.0)
    other = match.ships[OTHER]
    other.SetTranslateXYZ(50.0, -40.0, 30.0)
    other.UpdateNodeOnly()
    pSet = other.GetContainingSet()
    monkeypatch.setattr(net_warp.random, "randrange",
                        _draws([150, 60, 130, 110, 110, 110]))
    net_warp._draw_exit(pSet, "Player Start", match.player_ship)
    at = pSet.GetObject("Player Start").GetWorldLocation()
    assert (at.x, at.y, at.z) == pytest.approx((10.0, 10.0, 10.0))

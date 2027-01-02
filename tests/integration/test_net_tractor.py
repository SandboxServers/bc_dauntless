# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The tractor beam of a match moves ships as measured in the original's.

The other ship's beam comes to us as the host tells it (start and stop of
fire); our ship is flown by our own helm, and the engine's motion, power and
weapon steps run as in the game.
"""
import math
from types import SimpleNamespace

import pytest

import App
import loadspacehelper

from engine import host_loop
from engine.core import loop
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import features, messages as msg, weapons, world
from engine.net.features import tractor as tractor_of_a_match

try:
    import _dauntless_host as _h
except ImportError:
    _h = None

pytestmark = pytest.mark.skipif(
    _h is None or not hasattr(_h, "combat_tractor_match"),
    reason="native tractor match binding not built")

DT = 1.0 / 60.0
OWN, THEIRS = 0x4003FFFF, 0x4007FFFF


class _Told:
    """A host that says what the test puts in `events`."""
    state, ships, player = "in game", {}, 2

    def __init__(self):
        self.events, self.sent = [], []
        self.session = SimpleNamespace(
            name="Ours", send=lambda m, reliable=True: self.sent.append(m))
        self.settings = SimpleNamespace(seat=2, game_time=0.0,
                                        collision_damage=False)

    def update(self):
        out, self.events = self.events, []
        return out


def _place(ship, at, forward=(0.0, 1.0, 0.0)):
    ship.SetTranslateXYZ(*at)
    ship.AlignToVectors(App.TGPoint3(*forward), App.TGPoint3(0.0, 0.0, 1.0))
    ship.UpdateNodeOnly()


def _at(ship):
    p = ship.GetWorldLocation()
    return (p.x, p.y, p.z)


def _speed(ship):
    v = ship.GetVelocityTG()
    return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)


class _Match:
    """We, in `ours`, at `at`; another player in `theirs` at the origin,
    nose along +y, whose beam the host has started on us."""

    def __init__(self, ours="Sovereign", theirs="Vorcha", at=(0.0, -30.0, 0.2)):
        region = world.load_region("Multi1")
        for other in list(region.GetClassObjectList(App.CT_SHIP)):
            region.DeleteObjectFromSet(other.GetName())
        self.region = region
        player = loadspacehelper.CreateShip(ours, region, "Player", "")
        App.Game_GetCurrentGame().SetPlayer(player)
        self.told = _Told()
        self.match = world.World(self.told, region, player, 1)
        self.match.own_id = OWN
        weapons.active = self.match.weapons
        tractor_of_a_match.started(self.match, Mission())
        self.ours = player
        _place(player, at)
        self.theirs = loadspacehelper.CreateShip(theirs, region, "Them", "")
        self.match.ships[THEIRS] = self.theirs
        _place(self.theirs, (0.0, 0.0, 0.0))
        # Beams are off until the ship is at red alert, its system on.
        self.theirs.SetAlertLevel(App.ShipClass.RED_ALERT)
        self.helm = host_loop._PlayerControl()
        self.now = 0.0

    def fire(self, opcode=msg.START_FIRING):
        number = weapons.part_numbers(self.theirs)[
            self.theirs.GetTractorBeamSystem().GetName()]
        self.match.weapons.heard(msg.Fire(opcode, THEIRS + number, OWN))

    def run(self, seconds, fly=True):
        from engine.appc import native_motion
        ships = [self.ours, self.theirs]
        for _ in range(int(round(seconds / DT))):
            self.now += DT
            App.g_kTimerManager._time += DT
            if fly:
                self.helm.apply(self.ours, DT, host_loop._NO_INPUT)
            native_motion.tick_all_ship_motion(DT)
            loop._update_ship_subsystems()
            host_loop._advance_weapons(ships, DT)
            host_loop._advance_combat(ships, DT, push_render_data=False)
            host_loop._combat_tick_boundary()

    @property
    def held(self):
        system = self.theirs.GetTractorBeamSystem()
        return any(system.GetChildSubsystem(i).IsFiring()
                   for i in range(system.GetNumChildSubsystems()))


@pytest.fixture
def match():
    made = []
    game, episode, mission = Game(), Episode(), Mission()
    episode.SetCurrentMission(mission)
    game.SetCurrentEpisode(episode)
    _set_current_game(game)

    def make(**kind):
        made.append(_Match(**kind))
        return made[-1]

    yield make
    features.call("stopped")
    weapons.active = None
    _set_current_game(None)


def test_a_ship_at_rest_slides_to_ten_units_out(match):
    """Vorcha aft beam (70) on a Sovereign (mass 100): 0.5115 x 0.7 = 0.358
    a second, no velocity, to (0, -10.5, 0.2), where it stays. The holder is
    not moved."""
    m = match()
    m.fire()
    m.run(1.0)
    assert m.held
    start = _at(m.ours)
    m.run(10.0)
    assert math.dist(start, _at(m.ours)) / 10.0 == pytest.approx(0.358, abs=0.002)
    assert _speed(m.ours) == 0.0
    m.run(60.0)
    assert _at(m.ours) == pytest.approx((0.0, -10.5, 0.2), abs=0.003)
    assert _at(m.theirs) == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)


def test_distance_does_not_weaken_it(match):
    speeds = []
    for far in (15.0, 80.0):
        m = match(at=(0.0, -far, 0.2))
        m.fire()
        m.run(1.0)
        start = _at(m.ours)
        m.run(5.0)
        speeds.append(math.dist(start, _at(m.ours)) / 5.0)
        features.call("stopped")
        m.region.DeleteObjectFromSet("Them")
    assert speeds == pytest.approx([0.358, 0.358], abs=0.002)


def test_a_moving_ship_is_braked_against_its_engines(match):
    """Sovereign (MaxAccel 1.6) under a Vorcha beam (brake 0.7): speeds up at
    0.9, tops out at 7.5 - 0.7, stops at 2.3 a second a second."""
    m = match(at=(0.0, -100.0, 0.2))
    _place(m.ours, (0.0, -100.0, 0.2), forward=(1.0, 0.0, 0.0))
    m.fire()
    m.run(DT)
    m.helm.impulse_level = 9
    m.run(1.0)
    first = _speed(m.ours)
    m.run(1.0)
    assert _speed(m.ours) - first == pytest.approx(0.900, abs=0.005)
    # Top speed without leaving the beam: turn the helm's course about.
    m.run(6.0)
    _place(m.ours, (0.0, -60.0, 0.2), forward=(1.0, 0.0, 0.0))
    m.run(4.0)
    assert _speed(m.ours) == pytest.approx(6.80, abs=0.03)
    _place(m.ours, (0.0, -60.0, 0.2), forward=(1.0, 0.0, 0.0))
    m.helm.impulse_level = 0
    before = _speed(m.ours)
    m.run(1.0)
    assert before - _speed(m.ours) == pytest.approx(2.30, abs=0.01)
    m.run(5.0)
    assert _speed(m.ours) == 0.0


def test_its_own_holder_is_not_moved_and_nor_is_the_held_ship_there(match):
    """Our beam on another player: their game moves them, ours neither them
    nor us."""
    m = match(ours="Vorcha", theirs="Sovereign", at=(0.0, 30.0, 0.0))
    _place(m.theirs, (0.0, 0.0, 0.0))
    m.ours.SetAlertLevel(App.ShipClass.RED_ALERT)
    m.ours.SetTarget("Them")
    system = m.ours.GetTractorBeamSystem()
    system.TurnOn()
    system.StartFiring(m.theirs)
    m.run(5.0)
    assert system.IsFiring()
    assert _at(m.ours) == pytest.approx((0.0, 30.0, 0.0), abs=1e-9)
    assert _at(m.theirs) == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)


def test_range_is_from_the_emitter(match):
    m = match(at=(0.0, -119.8 - 0.5, 0.2))
    m.fire()
    m.run(0.2)
    assert m.held
    _place(m.ours, (0.0, -120.3 - 0.5, 0.2))
    m.run(0.1)
    assert not m.held
    _place(m.ours, (0.0, -50.0, 0.2))       # the order stands
    m.run(0.5)
    assert m.held


def test_out_of_arc_it_drops(match):
    m = match()
    m.fire()
    m.run(0.2)
    assert m.held
    _place(m.ours, (30.0, -30.0, 0.2))      # 45 degrees off astern
    m.run(0.1)
    assert not m.held


def test_a_ship_in_the_way_drops_it_after_a_while(match):
    m = match(at=(0.0, -40.0, 0.2))
    third = loadspacehelper.CreateShip("Galaxy", m.region, "Third", "")
    third.SetRadius(4.0)
    m.match.ships[0x400BFFFF] = third
    _place(third, (30.0, -20.0, 0.2))
    m.fire()
    m.run(0.5)
    assert m.held
    _place(third, (0.0, -20.0, 0.2))
    m.run(2.0)
    assert m.held
    m.run(0.2)
    assert not m.held
    m.run(2.0)
    assert not m.held                       # not taken through it
    _place(third, (30.0, -20.0, 0.2))
    m.run(0.3)
    assert not m.held
    m.run(0.2)
    assert m.held


def test_a_destroyed_emitter_ends_it(match):
    m = match()
    m.fire()
    m.run(0.2)
    system = m.theirs.GetTractorBeamSystem()
    emitters = [system.GetChildSubsystem(i)
                for i in range(system.GetNumChildSubsystems())]
    for emitter in emitters:
        if emitter.IsFiring():
            emitter.SetCondition(0.0)
    m.run(0.05)
    assert not m.held


def _ours_on_theirs(match, ours="Vorcha", at=(0.0, 30.0, 0.0)):
    """We hold the other player, who sits at the origin."""
    m = match(ours=ours, theirs="Sovereign", at=at)
    _place(m.theirs, (0.0, 0.0, 0.0))
    m.ours.SetAlertLevel(App.ShipClass.RED_ALERT)
    m.ours.SetTarget("Them")
    system = m.ours.GetTractorBeamSystem()
    system.TurnOn()
    m.run(DT, fly=False)
    return m, system, m.ours.GetPowerSubsystem()


@pytest.mark.parametrize("ours, kept, cut", [
    ("Vorcha", 950.0, 850.0),           # main battery 100000
    ("Sovereign", 1900.0, 1750.0),      # 200000
])
def test_our_battery_all_but_empty_ends_our_beam(match, ours, kept, cut):
    m, system, power = _ours_on_theirs(match, ours)
    system.StartFiring(m.theirs)
    m.run(0.2)
    assert system.IsFiring()
    power.SetMainBatteryPower(kept)
    m.run(DT, fly=False)
    assert system.IsFiring()
    power.SetMainBatteryPower(cut)
    m.run(0.05, fly=False)
    assert not system.IsFiring()


def test_a_cut_beam_stays_off_while_the_order_stands(match):
    m, system, power = _ours_on_theirs(match)
    system.StartFiring(m.theirs)
    m.run(0.2)
    power.SetMainBatteryPower(850.0)
    m.run(0.05, fly=False)
    power.SetMainBatteryPower(50000.0)
    m.run(2.0, fly=False)
    assert system.IsEngaged() and not system.IsFiring()
    system.StopFiring()
    m.run(DT, fly=False)
    system.StartFiring(m.theirs)
    m.run(0.2, fly=False)
    assert system.IsFiring()


def test_no_beam_starts_on_a_nearly_flat_battery(match):
    m, system, power = _ours_on_theirs(match)
    power.SetMainBatteryPower(4000.0)
    m.run(DT, fly=False)
    system.StartFiring(m.theirs)
    assert not system.IsFiring()            # not even for one step
    power.SetMainBatteryPower(8000.0)
    m.run(1.0, fly=False)
    assert not system.IsFiring()
    system.StopFiring()
    power.SetMainBatteryPower(6000.0)
    m.run(DT, fly=False)
    system.StartFiring(m.theirs)
    m.run(0.2, fly=False)
    assert system.IsFiring()


@pytest.mark.parametrize("ahead", [10.0, 20.0, 80.0])
def test_a_forward_projector_takes_a_level_ship_ahead(match, ahead):
    """The Vorcha's is 0.18 below its centre and its arc ends level."""
    m, system, _ = _ours_on_theirs(match, at=(0.0, -ahead, 0.0))
    system.StartFiring(m.theirs)
    m.run(0.1, fly=False)
    assert system.IsFiring()


def test_well_above_the_arc_is_still_refused(match):
    m, system, _ = _ours_on_theirs(match, at=(0.0, -20.0, -1.0))
    system.StartFiring(m.theirs)
    m.run(0.1, fly=False)
    assert not system.IsFiring()


def test_the_arc_is_the_engines_own_once_the_match_is_left(match):
    m, system, _ = _ours_on_theirs(match, at=(0.0, -20.0, 0.0))
    features.call("stopped")
    system.StartFiring(m.theirs)
    m.run(0.1, fly=False)
    assert not system.IsFiring()


def test_the_draw_follows_the_power_setting(match):
    m = match()
    m.fire()
    system = m.theirs.GetTractorBeamSystem()
    system.SetPowerPercentageWanted(1.25)
    m.run(0.5)
    assert system.GetPowerWanted() == pytest.approx(
        system.GetNormalPowerWanted() * 1.25 * DT, rel=1e-3)


def test_a_wreck_is_still_held(match):
    m = match()
    m.fire()
    m.run(0.5)
    m.ours.SetDead()
    start = _at(m.ours)
    m.run(2.0, fly=False)
    assert m.held
    assert math.dist(start, _at(m.ours)) == pytest.approx(0.716, abs=0.01)


def test_single_player_again_once_the_match_is_left(match):
    from engine.appc import tractor
    match()
    assert tractor.match_step is not None
    features.call("stopped")
    assert tractor.match_step is None

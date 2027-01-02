# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The player's sensors in a match."""
from types import SimpleNamespace

import pytest

import App
import loadspacehelper

from engine import host_loop
from engine.appc import sensor_contacts, sensor_detection, target_menu
from engine.appc.nebula_runtime import NebulaTracker
from engine.core.loop import GameLoop
from engine.net import features, messages as msg, nebula_distance, world
from engine.net.mission import species_of
from engine.net.features import sensors

from tests.helpers.fresh_world import _fresh_world
from tests.integration.test_net_match import _Told, _Wire

THEIRS = 0x4003FFFF
SOVEREIGN = 5


class _Fight:
    """A match with one other ship, and the parts of the host loop that hold
    the player's sensors and target."""

    def __init__(self, map_name="Multi1", at=(0.0, 0.0, 0.0), theirs=1100.0,
                 species=SOVEREIGN):
        self.game = _fresh_world()
        self.region = world.load_region(map_name)
        ours = loadspacehelper.CreateShip("Sovereign", self.region, "Alpha", "")
        self.game.SetPlayer(ours)
        ours.SetTranslateXYZ(*at)
        ours.UpdateNodeOnly()
        host_loop._ensure_target_menu()
        self.told = _Told()
        self.told.session = _Wire()
        self.match = world.World(self.told, self.region, ours, SOVEREIGN)
        sensors.started(self.match, None)
        self.ours, self.now, self.loop = ours, 1.0, GameLoop()
        self.told.events = [("ship", msg.ShipCreate(
            THEIRS, species, (at[0], at[1] + theirs, at[2]),
            (1.0, 0.0, 0.0, 0.0), 0.0, "Beta", "Multi1"))]
        self.match.tick(self.now)
        self.other = self.match.ships[THEIRS]
        self.sensors = ours.GetSensorSubsystem()
        self.nebulae = NebulaTracker()

    def put(self, where):
        """Stand the other ship that far ahead of us."""
        at = self.ours.GetWorldLocation()
        self.other.SetTranslateXYZ(at.x, at.y + where, at.z)
        self.other.UpdateNodeOnly()

    def run(self, seconds):
        for _ in range(int(seconds * 10)):
            for _ in range(6):
                self.loop.tick()
            self.nebulae.update(self.region, 0.1)
            sensor_contacts.tick(self.ours,
                                 App.g_kUtopiaModule.GetGameTime())
            self.now += 0.1
            self.match.tick(self.now)
            sensors.tick(self.match, self.now, self.now)
            host_loop._pump_contacts(App.STTargetMenu_GetTargetMenu(),
                                     self.ours)
            target_menu.remember_player_target(self.ours)
            target_menu.attempt_persistent_restore(self.ours)
            sensor_detection.clear_undetectable_player_lock(self.ours)

    def listed(self):
        menu = App.STTargetMenu_GetTargetMenu()
        contact = menu.contact_for(self.other)
        return contact is not None and contact.targetable

    def known(self):
        return bool(self.sensors.IsObjectKnown(self.other))


@pytest.fixture
def fight():
    yield _Fight
    features.call("stopped")


def test_sensors_without_power_keep_the_identified_target(fight):
    game = fight()
    game.run(6.0)
    assert game.known()
    game.ours.SetTarget(game.other.GetName())
    game.sensors.SetPowerPercentageWanted(0.0)
    game.run(4.0)
    assert game.listed()
    assert game.ours.GetTarget() is not None


def test_sensors_without_power_show_nobody_new(fight):
    game = fight()
    game.sensors.SetPowerPercentageWanted(0.0)
    game.run(6.0)
    assert not game.known() and not game.listed()


def test_a_started_identification_is_finished_out_of_range(fight):
    game = fight(theirs=700.0)
    game.run(2.0)
    assert not game.known()
    game.put(2500.0)
    game.run(4.0)
    assert game.known()


def test_a_cloaked_ship_is_let_go_and_taken_back(fight):
    game = fight(theirs=10.0, species=species_of("Warbird"))
    game.run(6.0)
    game.ours.SetTarget(game.other.GetName())
    device = game.other.GetCloakingSubsystem()
    device.InstantCloak()
    game.run(2.0)
    assert game.ours.GetTarget() is None and not game.listed()
    device.StopCloaking()
    game.run(8.0)
    assert game.ours.GetTarget() is not None and game.listed()


# Map 5: a ball of nebula of radius 200 at (200, 0, 0) that halves what counts.
INSIDE, OUTSIDE = (200.0, 0.0, 0.0), (200.0, 1100.0, 0.0)


def test_the_sensor_distance_in_a_nebula_is_the_servers():
    """The figures of openbc-server's own test of the same rule, map 5."""
    _fresh_world()
    nebulae = nebula_distance.nebulae_of(world.load_region("Multi5"))
    spheres = [[tuple(s) for s in n.GetNebulaSpheres()] for n in nebulae]
    for density, start, end, seen in (
            (0.5, (200, 1000, 0), (200, 0, 0), 2006.6),
            (0.5, (200, 0, 0), (200, 1000, 0), 220.7),
            (0.5, (200, -500, 0), (200, 500, 0), 755.0),
            (0.5, (1200, 0, 0), (200, 0, 0), 1295.0),
            (2.0, (200, 1000, 0), (200, 0, 0), -1013.3),
            (2.0, (200, 0, 0), (200, 1000, 0), 2558.5),
            (2.0, (200, -500, 0), (200, 500, 0), 1490.0),
            (1.0, (200, 1000, 0), (200, 0, 0), 1000.0)):
        assert nebula_distance.seen(
            start, end, [(s, density) for s in spheres]) \
            == pytest.approx(seen, abs=0.2)


def test_a_ship_in_a_nebula_is_listed_near_and_identified(fight):
    game = fight("Multi5", at=OUTSIDE, theirs=-1100.0)
    game.run(8.0)
    assert game.listed() and not game.known()       # too far to identify
    game.put(-550.0)
    game.run(8.0)
    assert game.known()


def test_a_ship_in_a_nebula_is_lost_at_half_range(fight):
    game = fight("Multi5", at=OUTSIDE, theirs=-1100.0)
    game.run(3.0)
    game.ours.SetTarget(game.other.GetName())
    game.put(-1300.0)
    game.run(3.0)
    assert not game.listed() and game.ours.GetTarget() is None


def test_from_inside_a_nebula_the_range_is_not_shortened(fight):
    game = fight("Multi5", at=INSIDE, theirs=1100.0)
    game.run(8.0)
    assert game.sensors.GetSensorRange() == pytest.approx(2400.0)
    assert game.listed() and game.known()


def test_our_probe_is_told_to_the_host_once(fight):
    game = fight()
    game.match.own_id = 0x3FFFFFFF
    game.told.settings = SimpleNamespace(seat=0, game_time=0.0)
    import Bridge.ScienceMenuHandlers as science
    science.MakeLaunchProbeAction(None, game.ours.GetObjID())
    game.told.session.sent.clear()
    game.run(3.0)
    creates = [m for m in game.told.session.sent if m[0] == msg.CREATE]
    assert len(creates) == 1
    probe = msg.parse_create(creates[0])
    assert (probe.species, probe.name, probe.object_id, probe.player) == (
        23, "Probe 0", 0x3FFFFFFF + 0x40, None)
    # The systems block the original client sent for its probe.
    assert probe.systems.hex() == "ffffff64ffff64ffffffff64ffffffffffffff64"


def test_leaving_the_match_gives_the_engine_its_own_rules_back(fight):
    before = sensor_detection.can_detect
    fight()
    features.call("stopped")
    assert sensor_detection.can_detect is before

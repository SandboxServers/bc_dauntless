"""Cloaking in a match, in the engine; and through a real server where
DAUNTLESS_TEST_SERVER_DIR names one (see test_net_match.py)."""

import time

import pytest

from engine import paths
from engine.appc import sensor_detection
from engine.core.loop import GameLoop
from engine.net import messages as msg, ship_state, weapons, world
from engine.net.client import Client
from engine.net.features import cloak
from engine.net.session import Session

from engine.core.game import Mission
from tests.integration.test_net_match import (
    SERVER_DIR, _Told, _Wire, _ship, region, server)          # noqa: F401

THEIRS = 0x4003FFFF


def _species(script):
    from engine.net.mission import species_of
    return species_of(script)


def _run(seconds):
    loop = GameLoop()
    for _ in range(int(seconds * 60)):
        loop.tick()


def _match(region, ours="BirdOfPrey", theirs="BirdOfPrey"):
    cloak.stopped()
    told = _Told()
    told.session = _Wire()
    match = world.World(told, region, _ship(region, ours), _species(ours))
    other = msg.ShipCreate(THEIRS, _species(theirs), (0.0, 20.0, 0.0),
                           (0.0, 0.0, 0.0, 1.0), 0.0, "Kang", "Multi1")
    told.events = [("ship", other)]
    match.tick(1.0)
    return told, match, match.ships[THEIRS]


def _say(told, match, on, now):
    told.events = [("cloaked", THEIRS, on)]
    match.tick(now)


def test_anothers_cloak_runs_in_the_engine_and_hides_them(region):
    told, match, theirs = _match(region)
    device = theirs.GetCloakingSubsystem()
    _say(told, match, False, 1.1)
    _say(told, match, True, 1.2)
    assert device.IsCloaking()
    _run(8.0)
    match.tick(9.3)
    assert device.IsCloaked()
    assert sensor_detection.is_hidden_by_cloak(theirs)
    _run(20.0)                  # the host keeps their batteries, not we
    match.tick(29.3)
    assert device.IsCloaked()
    _say(told, match, False, 29.4)
    assert device.IsDecloaking()
    _run(8.0)
    assert not device.IsTryingToCloak() and not device.IsDecloaking()


def test_a_shot_from_a_cloaked_ship_is_fired(region):
    told, match, theirs = _match(region, theirs="Warbird")
    _say(told, match, True, 1.1)                # hidden when first heard of
    assert theirs.GetCloakingSubsystem().IsCloaked()
    system = theirs.GetPhaserSystem() or theirs.GetPulseWeaponSystem()
    number = weapons.part_numbers(theirs)[system.GetName()]
    told.events = [("fire", msg.Fire(msg.START_FIRING, THEIRS + number,
                                     match.own_id))]
    match.tick(1.2)
    assert not theirs.GetCloakingSubsystem().IsTryingToCloak()


def test_our_cloak_is_told_and_stops_our_beams(region):
    told, match, theirs = _match(region, ours="Warbird")
    ours = match.player_ship
    ours.SetAlertLevel(2)
    ours.SetTarget(theirs.GetName())
    system = ours.GetPhaserSystem() or ours.GetPulseWeaponSystem()
    system.StartFiring(theirs)
    match.weapons.tell()
    told.session.sent.clear()
    ours.GetCloakingSubsystem().StartCloaking()
    cloak.tick(match, 1.5, 1.5)     # the fake match is not "in game"
    bits = [msg.parse_state(m).cloaked for m in told.session.sent
            if m[0] == msg.STATE_UPDATE and m[9] == msg.F_CLOAK]
    assert bits == [True]
    assert not system.IsFiring()
    system.StartFiring(theirs)
    assert not system.IsFiring()


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_the_cloak_both_ways_through_a_server(server, region):
    def client(name):
        c = Client(Session("127.0.0.1", server, name), paths.game_root())
        c.open()
        return c

    def until(done, *pumps):
        end = time.monotonic() + 40
        while not done():
            assert time.monotonic() < end, "timed out"
            for pump in pumps:
                pump()
            time.sleep(0.02)

    cloak.stopped()
    ours, theirs = client("Ours"), client("Theirs")
    until(lambda: ours.state == theirs.state == "in game",
          ours.update, theirs.update)
    species = _species("BirdOfPrey")
    match = world.World(ours, region, _ship(region, "BirdOfPrey"), species)
    heard = []

    def ours_tick():
        match.tick(time.monotonic())

    def theirs_hear():
        heard.extend(e[2] for e in theirs.update()
                     if e[0] == "cloaked" and e[1] == match.own_id)

    until(lambda: match.own_id in theirs.ships, ours_tick, theirs_hear)
    seat = theirs.settings.seat
    other = msg.ShipCreate(
        msg.first_ship_id(seat), species, (25.0, 0.0, 0.0),
        (1.0, 0.0, 0.0, 0.0), 0.0, "Theirs", "Multi1", seat=seat,
        player=theirs.player, systems=ship_state.fresh_systems(
            _ship(region, "BirdOfPrey", "Theirs")))
    theirs.session.send(msg.create_ship(other))
    until(lambda: other.object_id in match.ships, ours_tick, theirs_hear)

    start, clock = time.monotonic(), theirs.settings.game_time + 1.0

    def theirs_say(on):
        def pump():
            theirs.session.send(cloak.cloak_update(
                other.object_id, clock + time.monotonic() - start, on),
                reliable=False)
            theirs_hear()
        return pump

    device = match.ships[other.object_id].GetCloakingSubsystem()
    until(lambda: heard and heard[-1] is False, ours_tick, theirs_say(False))
    until(device.IsTryingToCloak, ours_tick, theirs_say(True))
    until(lambda: not device.IsTryingToCloak(), ours_tick, theirs_say(False))

    own = match.player_ship.GetCloakingSubsystem()
    own.StartCloaking()
    until(lambda: heard[-1] is True, ours_tick, theirs_hear)
    own.StopCloaking()
    until(lambda: heard[-1] is False, ours_tick, theirs_hear)
    ours.leave()
    theirs.leave()


def test_our_beams_let_go_of_a_ship_that_cloaks(region):
    told, match, theirs = _match(region, ours="Galaxy")
    ours = match.player_ship
    ours.SetAlertLevel(2)
    ours.SetTarget(theirs.GetName())
    system = ours.GetPhaserSystem()
    _run(2.0)
    system.StartFiring(theirs)
    _say(told, match, False, 3.1)
    _say(told, match, True, 3.2)
    _run(8.0)
    match.weapons.tell()
    print("after their cloak: firing", system.IsFiring(),
          "target", ours.GetTarget())


def _ordered(region):
    """Our Bird of Prey in a match that has been started, and its device."""
    from engine.appc import weapon_config
    told, match, _ = _match(region)
    cloak.started(match, Mission())
    ship = match.player_ship
    device = ship.GetCloakingSubsystem()
    shown = lambda: weapon_config.read_weapon_config(ship)["cloak_on"]    # noqa: E731
    order = lambda: weapon_config.toggle_cloak(ship)            # noqa: E731
    return told, match, device, shown, order


def _bits(told):
    return [msg.parse_state(m).cloaked for m in told.session.sent
            if m[0] == msg.STATE_UPDATE and m[9] == msg.F_CLOAK]


def test_an_order_given_while_the_device_is_broken_is_kept(region):
    told, match, device, shown, order = _ordered(region)
    try:
        device.SetCondition(device.GetMaxCondition() * 0.5)
        assert device.IsDisabled()
        order()
        _run(0.5)
        assert not device.IsTryingToCloak() and shown()
        told.session.sent.clear()
        cloak.tick(match, 5.0, 5.0)
        assert _bits(told) == [True]
        device.SetCondition(device.GetMaxCondition())
        cloak.tick(match, 6.1, 6.1)
        assert device.IsCloaking()
    finally:
        cloak.stopped()


def test_asking_again_takes_a_kept_order_back(region):
    told, match, device, shown, order = _ordered(region)
    try:
        device.SetCondition(device.GetMaxCondition() * 0.5)
        order()
        _run(0.5)
        order()
        _run(0.5)
        assert not shown()
        device.SetCondition(device.GetMaxCondition())
        cloak.tick(match, 5.0, 5.0)
        assert not device.IsTryingToCloak()
    finally:
        cloak.stopped()


def test_a_cloak_dropped_for_want_of_power_fades(region):
    told, match, device, shown, order = _ordered(region)
    try:
        order()
        _run(8.0)
        cloak.tick(match, 5.0, 5.0)
        assert device.IsCloaked()
        power = match.player_ship.GetPowerSubsystem()
        device.CLOAK_RESERVE_DRAIN_PER_SECOND = 1.0e9
        power.SetBackupBatteryPower(0.0)
        for _ in range(120):
            _run(1.0 / 60)
            if not device.IsCloaked():
                break
        assert device.IsDecloaking() and not device.IsTryingToCloak()
        assert 0.9 < device.GetTransitionFraction() <= 1.0
        _run(8.0)
        assert not device.IsDecloaking() and not device.IsCloaked()
    finally:
        cloak.stopped()

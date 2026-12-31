"""Collision reports: the message, and when one is sent."""

import struct
from types import SimpleNamespace as NS

import pytest

from engine.net import features
from engine.net.codec import Reader
from engine.net.features import collisions


def _read(m):
    r = Reader(m)
    head = (r.u8(), r.i32(), r.i32(), r.i32(), r.i32(), r.u8())
    x, y, z = r.cv3()
    far = r.u8() / 255.0
    force = r.f32()
    assert not r.left()
    return head, (x * far, y * far, z * far), force


def test_the_report_is_as_a_stock_client_lays_it_out():
    m = collisions.report(0x3FFFFFFF, (0.0, 0.8, 0.0), 1281.0)
    assert len(m) == 26
    assert m[:13] == bytes.fromhex("15248100005000800000000000")
    head, point, force = _read(m)
    assert head == (0x15, 0x8124, 0x800050, 0, 0x3FFFFFFF, 1)
    assert point == pytest.approx((0.0, 0.8, 0.0), abs=0.01)
    assert force == 1281.0


class _Thing:
    def __init__(self, number, mass, at=(0.0, 0.0, 0.0), immobile=False):
        self.number, self.mass, self.at = number, mass, at
        self.immobile = immobile

    def GetObjID(self):
        return self.number

    def GetMass(self):
        return self.mass

    def IsImmobile(self):
        return self.immobile

    def GetRadius(self):
        return 2.0

    def GetWorldLocation(self):
        return NS(x=self.at[0], y=self.at[1], z=self.at[2])

    def GetWorldRotation(self):
        # Turned to face +X: right is -Y, forward +X, up +Z.
        columns = ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        return NS(GetCol=lambda i: NS(x=columns[i][0], y=columns[i][1],
                                      z=columns[i][2]))


def _event(ours, hit, impulse, point=(1.0, 0.0, 0.0)):
    return NS(GetDestination=lambda: ours, GetSource=lambda: hit,
              GetNumPoints=lambda: 1, GetCollisionForce=lambda: impulse,
              GetPoint=lambda i: NS(x=point[0], y=point[1], z=point[2]))


@pytest.fixture
def match(monkeypatch):
    sent, now = [], [100.0]
    ours = _Thing(1, 120.0)
    world = NS(own_id=0x3FFFFFFF, player_ship=ours, client=NS(
        settings=NS(collision_damage=True),
        session=NS(send=lambda m, reliable=True: sent.append((m, reliable)))))
    monkeypatch.setattr(collisions, "_world", world)
    monkeypatch.setattr(collisions, "_clock", lambda: now[0])
    monkeypatch.setattr(collisions, "_last", {})
    return NS(world=world, ours=ours, sent=sent, now=now)


def test_the_force_is_twice_the_reduced_mass_times_the_closing_speed(match):
    other = _Thing(2, 120.0)
    closing = 5.0
    impulse = 1.2 * closing / (1 / 120 + 1 / 120)       # as the engine has it
    collisions.on_collision(None, _event(match.ours, other, impulse))
    [(m, reliable)] = match.sent
    _, point, force = _read(m)
    assert reliable
    assert force == pytest.approx(2 * 60 * closing)
    assert point == pytest.approx((0.0, 0.5, 0.0), abs=0.01)    # ahead of us


def test_a_thing_that_cannot_move_still_counts_its_mass(match):
    rock = _Thing(2, 400.0, immobile=True)
    impulse = 1.2 * 5.0 * 120.0
    collisions.on_collision(None, _event(match.ours, rock, impulse))
    assert _read(match.sent[0][0])[2] == pytest.approx(
        2 * (120 * 400 / 520) * 5.0)


def test_no_more_often_than_a_stock_client_about_one_thing(match):
    other, third = _Thing(2, 120.0), _Thing(3, 120.0)
    for t, hit in ((100.0, other), (100.05, other), (100.05, third),
                   (100.2, other)):
        match.now[0] = t
        collisions.on_collision(None, _event(match.ours, hit, 100.0))
    assert len(match.sent) == 3


def test_only_our_own_and_only_with_collision_damage_on(match):
    other = _Thing(2, 120.0)
    collisions.on_collision(None, _event(other, match.ours, 100.0))
    match.world.client.settings.collision_damage = False
    collisions.on_collision(None, _event(match.ours, other, 100.0))
    match.world.client.settings.collision_damage = True
    match.world.own_id = 0
    collisions.on_collision(None, _event(match.ours, other, 100.0))
    assert not match.sent


def test_the_part_is_plugged_in():
    assert collisions in features.MODULES

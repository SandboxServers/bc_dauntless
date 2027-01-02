# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A joiner is told of torpedoes in flight and of holes in hulls."""
import pytest

import App
import loadspacehelper

from engine.appc import projectiles
from engine.net import features, world
from engine.net.codec import Writer
from engine.net.features import late_join

MINE, THEIRS = 0x3FFFFFFF, 0x4003FFFF


class _Client:
    def __init__(self):
        self.events = []


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Late")
    mine = world.World.__new__(world.World)
    mine.set, mine.own_id, mine._back_at = region, MINE, None
    mine.player_ship = loadspacehelper.CreateShip("Galaxy", region, "Alpha", "")
    them = loadspacehelper.CreateShip("Sovereign", region, "Beta", "")
    mine.ships = {THEIRS: them}
    yield mine
    for torpedo in list(projectiles._active):
        projectiles.expire(torpedo)
    App.g_kSetManager.DeleteSet("Late")


def _told(match, message):
    client = _Client()
    assert features.message(client, message)
    for event in client.events:
        assert features.event(match, event)
    return client.events


def test_a_torpedo_under_way_is_flying(match):
    w = Writer().u8(2).u8(0).i32(late_join.TORPEDO_CLASS).i32(0x4000001A).u8(2)
    for v in (10.0, -20.0, 30.0, 1.0, 0.0, 0.0, 0.0):
        w.f32(v)
    w.cv3(0.0, 1.0, 0.0).f32(19.0).u8(0).u8(6).raw(b"Multi3")
    w.i32(THEIRS).i32(MINE).u8(3).u8(0).raw(b"\0\0\0\0")

    _told(match, w.bytes())

    (torpedo,) = list(projectiles._active)
    at = torpedo.GetWorldLocation()
    assert (at.x, at.y, at.z) == pytest.approx((10.0, -20.0, 30.0))
    assert torpedo.GetVelocityTG().y == pytest.approx(19.0)
    assert torpedo.GetTargetID() == match.player_ship.GetObjID()
    assert torpedo.GetDamage() > 0


def test_a_ship_is_still_the_clients_to_read():
    ship = Writer().u8(2).u8(0).i32(0x8008).i32(THEIRS).bytes()
    assert not features.message(_Client(), ship)


def test_a_hole_is_put_in_the_ship_it_names(match, monkeypatch):
    holes = []
    them = match.ships[THEIRS]
    monkeypatch.setattr(type(them), "AddObjectDamageVolume",
                        lambda self, *a: holes.append((self.GetName(), a)))
    w = Writer().u8(late_join.DAMAGE_VOLUME).i32(THEIRS)
    w.cv4(0.0, 300.0, 0.0).cf16(26.0).cf16(275.0)

    _told(match, w.bytes())

    ((name, (x, y, z, radius, strength)),) = holes
    assert name == "Beta"
    assert (x, y, z) == pytest.approx((0.0, 3.0, 0.0), abs=0.01)
    assert radius == pytest.approx(0.26, abs=0.001)
    assert strength == pytest.approx(275.0, abs=0.5)

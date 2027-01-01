"""Stock arcs that reach past straight up or straight down hold what lies there.

Directions are answers of the original's banks: asked what each can hit, they
answer yes beyond the pole, on the far side of the bank's yaw limits.
"""
import math

import App
from tests.helpers.p2_surface import create_ship


def _bank(kind, name):
    system = create_ship(kind).GetPhaserSystem()
    for i in range(system.GetNumChildSubsystems()):
        bank = system.GetChildSubsystem(i)
        if bank.GetName() == name:
            return App.PhaserBank_Cast(bank)
    raise AssertionError(name)


def _can_hit(bank, yaw_deg, pitch_deg):
    """A point 30 units from the bank's mount, yaw and pitch from forward and up."""
    yaw, pitch = math.radians(yaw_deg), math.radians(pitch_deg)
    mount = bank.GetProperty().GetPosition()
    point = App.TGPoint3()
    point.SetXYZ(mount.x + 30.0 * math.cos(pitch) * math.sin(yaw),
                 mount.y + 30.0 * math.cos(pitch) * math.cos(yaw),
                 mount.z + 30.0 * math.sin(pitch))
    return bool(bank.CanHit(point))


def test_a_dorsal_beam_reaches_over_the_top():
    # Yaw -60..40, height 30..165: behind the ship and high up is still inside.
    bank = _bank("CardHybrid", "Dorsal Beam 1")
    assert _can_hit(bank, 0.0, 60.0)
    assert _can_hit(bank, 180.0, 60.0)
    assert not _can_hit(bank, 180.0, 5.0)


def test_a_ventral_phaser_reaches_under_the_bottom():
    # Faces aft, yaw -70..70, height -160..1: dead ahead is reached only
    # from underneath.
    bank = _bank("Marauder", "Ventral Phaser")
    assert _can_hit(bank, 0.0, -45.0)
    assert _can_hit(bank, 180.0, -45.0)
    assert not _can_hit(bank, 0.0, -5.0)

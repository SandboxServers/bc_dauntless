# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A torpedo is told to the host as leaving the way its tube points, forward or
aft, wherever the target is. The host flies it from there."""
import pytest

from engine.appc import projectiles
from engine.net import messages as msg, weapons
from tests.integration.test_net_shots_told import _run, match  # noqa: F401


def _told(sent):
    """(weapon id, direction) of each torpedo told."""
    return [(f.weapon, f.direction) for f in
            (msg.parse_fire(m) for m in sent if m[0] == msg.TORPEDO)]


@pytest.mark.parametrize("at", [(20.0, 30.0, 0.0), (0.0, -30.0, 0.0), None])
def test_forward_and_aft_tubes_say_the_way_they_point(match, at):
    ship, other, sent = match("Sovereign")
    if at is None:
        ship.SetTarget("")
    else:
        other.SetTranslateXYZ(*at)
        other.UpdateNodeOnly()
    tubes = ship.GetTorpedoSystem()
    numbers = weapons.part_numbers(ship)
    ahead = {}
    for i in range(tubes.GetNumChildSubsystems()):
        tube = tubes.GetChildSubsystem(i)
        ahead[numbers[tube.GetName()]] = tube.GetDirection().y
    for i in range(tubes.GetNumChildSubsystems()):
        tubes.GetChildSubsystem(i).FireDumb()
        _run([ship, other], 0.5)        # one launcher at a time

    told = _told(sent)
    assert {ahead[w - 0x3FFFFFFF] > 0 for w, _ in told} == {True, False}
    forward = ship.GetWorldRotation().GetCol(1)
    for weapon, direction in told:
        sign = ahead[weapon - 0x3FFFFFFF]
        assert direction == pytest.approx(
            (forward.x * sign, forward.y * sign, forward.z * sign), abs=0.02)

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A torpedo another player has launched is launched here too, wherever our
copies of the two ships are by then and however its tube stands."""
import math

import pytest

import App
import loadspacehelper

from engine.appc import projectiles
from engine.net import messages as msg, weapons, world

OWN, THEIRS = 0x3FFFFFFF, 0x4003FFFF


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Told")
    own = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
    client = type("Client", (), {"ships": {}, "events": []})()
    made = world.World(client, region, own, 5)
    made.own_id = OWN
    them = loadspacehelper.CreateShip("Sovereign", region, "Beta", "")
    made.ships[THEIRS] = them
    yield made
    for torpedo in list(projectiles._active):
        projectiles.expire(torpedo)
    App.g_kSetManager.DeleteSet("Told")


def _heard(match, at, name="Forward Torpedo 1"):
    """Their forward tube's launch at us, we being at `at` from them."""
    match.player_ship.SetTranslateXYZ(*at)
    match.player_ship.UpdateNodeOnly()
    them = match.ships[THEIRS]
    tube = weapons.part_numbers(them)[name]
    before = {t.GetObjID() for t in projectiles._active}
    match.weapons.heard(msg.Fire(msg.TORPEDO, THEIRS + tube, OWN,
                                 direction=(0.0, 1.0, 0.0)))
    return [t for t in projectiles._active if t.GetObjID() not in before]


def _bearing(degrees):
    return (50.0 * math.sin(math.radians(degrees)),
            50.0 * math.cos(math.radians(degrees)), 0.0)


@pytest.mark.parametrize("degrees", [0, 30, 36, 160])
def test_it_flies_at_its_target_from_any_bearing(match, degrees):
    (torpedo,) = _heard(match, _bearing(degrees))

    assert torpedo.GetTargetID() == match.player_ship.GetObjID()
    assert torpedo.GetVelocityTG().y > 0.0          # out of the tube, forward


def test_one_hard_on_anothers_heels_is_not_lost_to_our_reloading(match):
    assert len(_heard(match, _bearing(0))) == 1

    assert len(_heard(match, _bearing(0))) == 1


def test_a_salvo_bunched_by_the_line_is_whole(match):
    for name in ("Forward Torpedo 1", "Forward Torpedo 2",
                 "Forward Torpedo 3", "Forward Torpedo 4"):
        assert len(_heard(match, _bearing(0), name)) == 1

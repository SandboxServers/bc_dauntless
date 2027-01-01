"""In a match a torpedo turns as the original's does."""
import math

import App
import loadspacehelper
import pytest

from engine import host_loop
from engine.appc import projectiles
from engine.net.features import torpedoes

DT = 1.0 / 60.0


def _turned_after_a_second(name):
    """Degrees a photon torpedo has turned one second after launch, fired
    ahead at a target that has just moved to the side."""
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, name)
    try:
        ours = loadspacehelper.CreateShip("Sovereign", region, "Alpha", "")
        theirs = loadspacehelper.CreateShip("Galaxy", region, "Beta", "")
        theirs.SetTranslateXYZ(0.0, 60.0, 0.0)
        theirs.UpdateNodeOnly()
        ours.SetAlertLevel(App.ShipClass.RED_ALERT)
        ours.SetTarget("Beta")
        ours.GetTorpedoSystem().StartFiring(theirs)
        first = torpedo = None
        flown = 0.0
        for _ in range(120):
            App.g_kTimerManager._time += DT
            host_loop._advance_weapons([ours, theirs], DT)
            host_loop._advance_combat([ours, theirs], DT,
                                      push_render_data=False)
            host_loop._combat_tick_boundary()
            if torpedo is None and list(projectiles._active):
                torpedo = list(projectiles._active)[0]
                first = torpedo.GetVelocityTG()
                theirs.SetTranslateXYZ(60.0, 0.0, 0.0)
                theirs.UpdateNodeOnly()
            elif torpedo is not None:
                flown += DT
                if flown >= 1.0:
                    break
        assert torpedo is not None, "nothing was fired"
        now = torpedo.GetVelocityTG()
        dot = first.x * now.x + first.y * now.y + first.z * now.z
        length = math.sqrt(first.x ** 2 + first.y ** 2 + first.z ** 2) \
            * math.sqrt(now.x ** 2 + now.y ** 2 + now.z ** 2)
        return math.degrees(math.acos(max(-1.0, min(1.0, dot / length))))
    finally:
        for torpedo in list(projectiles._active):
            projectiles.expire(torpedo)
        App.g_kSetManager.DeleteSet(name)


def test_a_match_turns_torpedoes_as_the_original_and_leaving_undoes_it():
    alone = _turned_after_a_second("TurnAlone")
    torpedoes.started(None, None)
    try:
        in_match = _turned_after_a_second("TurnMatch")
    finally:
        torpedoes.stopped()
    after = _turned_after_a_second("TurnAfter")
    # 0.15 rad/s falling to nothing at 6 s; in a match 0.225, at 7.5 s.
    assert alone == pytest.approx(7.9, abs=0.3)
    assert in_match == pytest.approx(12.0, abs=0.3)
    assert after == pytest.approx(alone, abs=1e-6)

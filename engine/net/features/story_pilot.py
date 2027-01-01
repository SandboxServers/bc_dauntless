# Written for OpenBC (GPL-3.0-or-later). A test pilot, only with DAUNTLESS_STORY_PILOT set;
# it flies a story for pictures and tests.
"""Fires on whatever the server calls a raider, and writes pictures at the story's steps."""

import os
import time

import App

ON = os.environ.get("DAUNTLESS_STORY_PILOT", "")        # +8 or -8: its side of the target
SHOTS = os.environ.get("DAUNTLESS_STORY_SHOTS", "")     # folder for pictures
LOOK = os.environ.get("DAUNTLESS_STORY_LOOK", "")       # print what the weapons do
FIRE_FROM, MOVE_EVERY_S = 18.0, 1.0

_state = {}


def raiders(world):
    return [s for s in world.ships.values() if s.GetName().startswith("Raider")
            and not s.IsDying() and not s.IsDead()]


def _vector(x, y, z):
    v = App.TGPoint3()
    v.SetXYZ(x, y, z)
    return v


def _fly(world, now):
    ours = world.player_ship
    targets = raiders(world)
    if not targets or ours.IsDying() or ours.IsDead():
        return
    target = targets[0]
    at = target.GetWorldLocation()
    if now >= _state.get("move_at", 0.0) or _state.get("on") != target.GetName():
        _state["move_at"], _state["on"] = now + MOVE_EVERY_S, target.GetName()
        ours.SetTranslateXYZ(at.x + float(ON), at.y - FIRE_FROM, at.z)
        ours.AlignToVectors(_vector(0.0, 1.0, 0.0), _vector(0.0, 0.0, 1.0))
        ours.SetVelocity(_vector(0.0, 0.0, 0.0))
        ours.UpdateNodeOnly()
        ours.SetAlertLevel(App.ShipClass.RED_ALERT)
        ours.SetTarget(target.GetName())
    phasers, tubes = ours.GetPhaserSystem(), ours.GetTorpedoSystem()
    if phasers is not None and not phasers.IsFiring():
        phasers.StartFiring(target)             # held, as a player holds it
    if tubes is not None and now >= _state.get("trigger_at", 0.0):
        _state["trigger_at"], _state["held"] = now + 1.0, not _state.get("held")
        if _state["held"]:
            tubes.StartFiring(target)
        else:
            tubes.StopFiring()
    if LOOK and now >= _state.get("look_at", 0.0):
        _state["look_at"] = now + 4.0
        banks = [App.PhaserBank_Cast(phasers.GetChildSubsystem(i))
                 for i in range(phasers.GetNumChildSubsystems())]
        print("look alert=%s target=%s firing=%s held=%s charge=%s canfire=%s" % (
            ours.GetAlertLevel(), ours.GetTarget() and ours.GetTarget().GetName(),
            phasers.IsFiring(), sorted(world.weapons.held),
            [round(b.GetChargeLevel(), 1) for b in banks],
            [int(bool(b.CanFire())) for b in banks]), flush=True)


def _picture(world):
    """A frame every two seconds; its name says when, and what was on."""
    from engine import renderer
    now = time.monotonic()
    first = _state.setdefault("first", now)
    if "view" not in _state:
        _state["view"] = True
        from engine.appc.top_window import TopWindow_GetTopWindow
        TopWindow_GetTopWindow().ForceTacticalVisible()
    if now >= _state.get("picture_at", first + 2.0):
        _state["picture_at"] = now + float(os.environ.get("DAUNTLESS_STORY_EVERY", "2"))
        from engine.net.features import story
        cut = story._cutscene
        renderer.request_frame_png("%s/%05.1f%s.png" % (SHOTS, now - first, "-cut" if cut else ""))


def watch(world, now):
    if SHOTS:
        _picture(world)


def tick(world, now, game_time):
    if ON:
        _fly(world, time.monotonic())

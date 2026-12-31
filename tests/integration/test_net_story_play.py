# Written for OpenBC (GPL-3.0-or-later)
"""One player of a story that the server runs, flown without a window.

Run one per player, at the same time, against a server already running a story
mission on this PC:

    DAUNTLESS_STORY_PORT=24190 DAUNTLESS_STORY_NAME=Kirk \\
    DAUNTLESS_STORY_REPORT=out.json pytest tests/integration/test_net_story_play.py

The player waits for the others, fires on whatever the server calls a raider,
and writes down what it was told and what the engine showed.
"""

import json
import os
import time
from pathlib import Path

import pytest

import _dauntless_host as _h
import App

from engine import host_loop
from engine.appc import collisions, crew_speech, native_combat as _native_combat
from engine.appc import ship_death
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.core.loop import GameLoop, TICK_DELTA
from engine.net import mission
from engine.net.client import Client
from engine.net.features import story

PORT = os.environ.get("DAUNTLESS_STORY_PORT", "")
END_GAME = 0x38
LIMIT_S = 200.0
FIRE_FROM = 15.0        # how far from the target the pilot puts itself
MOVE_EVERY_S = 1.0


class Tap(Client):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ended = False

    def _handle(self, m):
        if m and m[0] == END_GAME:
            self.ended = True
        super()._handle(m)


def _vector(x, y, z):
    v = App.TGPoint3()
    v.SetXYZ(x, y, z)
    return v


def _raiders(world):
    return [s for s in world.ships.values()
            if s.GetName().startswith("Raider") and not s.IsDying()
            and not s.IsDead()]


def _pilot(world, state, now):
    ours = world.player_ship
    targets = _raiders(world)
    if not targets or ours.IsDying() or ours.IsDead():
        return
    target = targets[0]
    at = target.GetWorldLocation()
    side = 8.0 if os.environ.get("DAUNTLESS_STORY_NAME") == "Kirk" else -8.0
    if now >= state.get("move_at", 0.0) or state.get("on") != target.GetName():
        state["move_at"], state["on"] = now + MOVE_EVERY_S, target.GetName()
        ours.SetTranslateXYZ(at.x + side, at.y - FIRE_FROM, at.z)
        ours.AlignToVectors(_vector(0.0, 1.0, 0.0), _vector(0.0, 0.0, 1.0))
        ours.SetVelocity(_vector(0.0, 0.0, 0.0))
        ours.UpdateNodeOnly()
        ours.SetAlertLevel(App.ShipClass.RED_ALERT)
        ours.SetTarget(target.GetName())
    phasers, tubes = ours.GetPhaserSystem(), ours.GetTorpedoSystem()
    if phasers is not None and not phasers.IsFiring():
        phasers.StartFiring(target)             # held, as a player holds it
        state["asked"] = state.get("asked", 0) + 1
    if tubes is not None and now >= state.get("trigger_at", 0.0):
        state["trigger_at"], state["held"] = now + 1.0, not state.get("held")
        if state["held"]:
            tubes.StartFiring(target)
        else:
            tubes.StopFiring()


@pytest.mark.skipif(not PORT, reason="DAUNTLESS_STORY_PORT not set")
def test_play_the_story(monkeypatch):
    loop = GameLoop()
    monkeypatch.setattr(mission, "Client", Tap)
    monkeypatch.setenv("DAUNTLESS_JOIN", "127.0.0.1:%s" % PORT)
    monkeypatch.setenv("DAUNTLESS_PLAYER_NAME",
                       os.environ.get("DAUNTLESS_STORY_NAME", "Kirk"))
    monkeypatch.setenv("DAUNTLESS_SHIP", "Sovereign")
    monkeypatch.delenv("DAUNTLESS_PASSWORD", raising=False)
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    seen = {"told": [], "events": []}

    def note(what):
        if what not in seen["events"]:
            seen["events"].append(what)
            print(what, flush=True)

    try:
        mission.Initialize(pMission=episode.GetCurrentMission())
        world = mission._world
        client, state = world.client, {}
        until = time.monotonic() + LIMIT_S
        ended_at = None
        while time.monotonic() < until:
            started = time.monotonic()
            _pilot(world, state, started)
            mission.tick()
            loop.tick()
            for pSet in list(App.g_kSetManager._sets.values()):
                _h.part_resolve_stale(
                    pSet.GetClassObjectList(App.CT_DAMAGEABLE_OBJECT))
            collisions.tick_collisions(TICK_DELTA)
            # Weapons recharge, reload and hit as in the host loop's own tick.
            ships = _native_combat.tick_ships()
            with host_loop._combat_effect_scope():
                host_loop._advance_weapons(ships, TICK_DELTA)
                host_loop._advance_combat(ships, TICK_DELTA,
                                          player=world.player_ship,
                                          push_render_data=False)
            host_loop._combat_tick_boundary()

            told = getattr(client, "story", [])
            while len(seen["told"]) < len(told):
                kind, texts = told[len(seen["told"])]
                seen["told"].append([kind, texts])
                print("told", kind, texts, flush=True)
            for s in _raiders(world):
                note("saw " + s.GetName())
            if App.TopWindow_GetTopWindow().IsCutsceneMode():
                note("cutscene on")
            elif "cutscene on" in seen["events"]:
                note("cutscene off")
            if crew_speech.last_talk_time("Kiska") if hasattr(
                    crew_speech, "last_talk_time") else \
                    crew_speech.bus()._last_talk.get("Kiska"):
                note("Kiska spoke")
            current = game.GetCurrentEpisode()
            if current._goals:
                note("goal listed " + " ".join(current._goals))
            if current._disabled_goals:
                note("goal done " + " ".join(sorted(current._disabled_goals)))
            if client.ended:
                note("end of game")
                ended_at = ended_at or time.monotonic()
                if time.monotonic() - ended_at > 2.0:
                    break
            if client.state == "closed":
                note("closed: %s" % client.reason)
                break
            time.sleep(max(0.0, TICK_DELTA - (time.monotonic() - started)))
        seen["asked_to_fire"] = state.get("asked", 0)
    finally:
        report = os.environ.get("DAUNTLESS_STORY_REPORT")
        if report:
            Path(report).write_text(json.dumps(seen, indent=1))
        mission.shutdown()
        ship_death.reset()
        App.g_kSetManager.DeleteAllSets()
        _set_current_game(None)

    kinds = [kind for kind, _ in seen["told"]]
    assert story.LINE in kinds and story.GOAL_DONE in kinds, seen
    assert "end of game" in seen["events"], seen

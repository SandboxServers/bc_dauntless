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
from engine.net.features.story_pilot import raiders

PORT = os.environ.get("DAUNTLESS_STORY_PORT", "")
END_GAME = 0x38
LIMIT_S = 420.0
EXPECT = os.environ.get("DAUNTLESS_STORY_EXPECT", "")
LATE = os.environ.get("DAUNTLESS_STORY_LATE", "")
FIRE_FROM = 15.0        # how far from the target the pilot puts itself


class Tap(Client):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ended = False

    def _handle(self, m):
        if m and m[0] == END_GAME:
            self.ended = True
        super()._handle(m)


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
        client = world.client
        until = time.monotonic() + LIMIT_S
        ended_at = None
        while time.monotonic() < until:
            started = time.monotonic()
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
            for s in raiders(world):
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
    finally:
        report = os.environ.get("DAUNTLESS_STORY_REPORT")
        if report:
            Path(report).write_text(json.dumps(seen, indent=1))
        mission.shutdown()
        ship_death.reset()
        App.g_kSetManager.DeleteAllSets()
        _set_current_game(None)

    kinds = [kind for kind, _ in seen["told"]]
    words = [texts[0] for kind, texts in seen["told"] if kind == story.WORDS]
    if EXPECT == "lost":            # nobody fires: they get away, no goal struck
        assert story.GOAL_DONE not in kinds, seen
        assert any("has failed" in w for w in words), seen
    else:
        assert story.LINE in kinds and story.GOAL_DONE in kinds, seen
    if LATE:                        # joined mid-fight: one goal, how many are left
        assert story.LINE not in kinds and kinds.count(story.GOAL_ADD) <= 2, seen
        assert any(w.startswith("Raiders left: ") for w in words), seen
    assert "end of game" in seen["events"], seen

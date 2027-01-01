# Written from OpenBC (GPL-3.0-or-later): its protocol docs, server code and recorded games
"""One whole match on a real server, told step by step.

Two players. "Kirk" is Dauntless: the match is booted by engine.net.mission and
driven by the engine's own calls (phasers, the cloak device, a warp sequence,
collision detection). "Alpha" is a scripted player made of engine.net's
session, client and messages alone, which sends what an original client sends
for each step, as seen in recordings of original games.

The match is flown once. Each step records what Dauntless received and what the
server logged, and passes or fails on its own. A Dauntless part whose feature
module is not there yet is skipped, with what was seen.

Needs the engine, the game's files and, in DAUNTLESS_TEST_SERVER_DIR, a server
checkout with a built binary. It runs on 127.0.0.1 and tells no master.
"""

import importlib.util
import os
import subprocess
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

import pytest

import _dauntless_host as _h
import App
import loadspacehelper

from engine import paths
from engine.appc import collisions, ship_death
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.core.loop import GameLoop, TICK_DELTA
from engine.net import messages as msg, mission, ship_state, weapons, world
from engine.net.client import Client
from engine.net.codec import Reader, Writer
from engine.net.session import Session

SERVER_DIR = os.environ.get("DAUNTLESS_TEST_SERVER_DIR", "")
PORT = 24180
RADIUS = 4.0            # with no model drawn a ship has none, and meets nothing

# What the stock game sends that engine/net does not name.
SUBSYSTEM_SWITCH, START_WARP, COLLISION, ENTER_SET = 0x0A, 0x10, 0x15, 0x1F
NEW_IDS = 0x80          # a next ship's number, past the parts of the last
OUR_AT = (0.0, 0.0, 0.0)
THEIR_AT = (0.0, 25.0, 0.0)     # ahead of us, inside phaser range


# -- the steps and their parts: (step, part, feature module it waits for) ----

PARTS = [
    ("join", "scripted", None), ("join", "dauntless", None),
    ("chat", "server", None), ("chat", "dauntless receives", None),
    ("chat", "dauntless sends", "chat"),
    ("cloak", "scripted cloaks: server", None),
    ("cloak", "scripted cloaks: dauntless", "cloak"),
    ("cloak", "scripted decloaks: dauntless", "cloak"),
    ("cloak", "dauntless cloaks", "cloak"),
    ("cloak", "dauntless decloaks", "cloak"),
    ("collision", "scripted report: server", None),
    ("collision", "scripted report: dauntless", None),
    ("collision", "dauntless rams", "collisions"),
    ("kill", "server", None), ("kill", "scripted told", None),
    ("kill", "dauntless ship", None),
    ("kill", "dauntless score", "match_flow"),
    ("kill", "scripted comes back", None),
    ("warp", "scripted out: server", None),
    ("warp", "scripted out: dauntless", "warp"),
    ("warp", "scripted back: server", None),
    ("warp", "scripted back: dauntless", "warp"),
    ("warp", "dauntless out", "warp"),
    ("warp", "dauntless back", "warp"),
    ("round end", "server, ships mid-warp", None),
    ("round end", "dauntless", "match_flow"),
    ("restart", "server", None),
    ("restart", "dauntless clears the round", "match_flow"),
    ("restart", "dauntless flies again", "match_flow"),
    ("restart", "scripted flies again", None),
]


class Results(dict):
    @contextmanager
    def part(self, step, name):
        try:
            yield
        except Exception:
            self[step, name] = traceback.format_exc(limit=-3)
        else:
            self.setdefault((step, name), None)


class Tap(Client):
    """A client that also keeps every message as it came."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.raw = []

    def _handle(self, m):
        self.raw.append(bytes(m))
        super()._handle(m)


# -- what an original client sends -------------------------------------------

def choose_team(player, team=0):
    return Writer().u8(msg.TEAM).i32(player).u8(team).bytes()


def switch(system_id, on):
    """[0A][class 0x104][event 0x8000DD][source 0][system][on]"""
    return Writer().u8(SUBSYSTEM_SWITCH).i32(0x104).i32(0x8000DD).i32(0) \
        .i32(system_id).u8(1 if on else 0).bytes()


def start_warp(ship_id, region, place, seconds=5.0):
    """[10][class 0x812A][event 0x8000EC][source 0][ship][len u8]
    [region script][place 3f][warp time f32]"""
    name = ("Systems.%s.%s" % (region, region)).encode("ascii")
    w = Writer().u8(START_WARP).i32(0x812A).i32(0x8000EC).i32(0).i32(ship_id)
    w.u8(len(name)).raw(name)
    for v in place:
        w.f32(v)
    return w.f32(seconds).bytes()


def collision_report(ship_id, force):
    """[15][class 0x8124][event 0x800050][other 0][own ship][points]
    [direction cv3, distance u8][force f32]; hit on the nose."""
    w = Writer().u8(COLLISION).i32(0x8124).i32(0x800050).i32(0).i32(ship_id)
    return w.u8(1).cv3(0.0, 1.0, 0.0).u8(200).f32(force).bytes()


class Scripted:
    """The other player: engine.net's session, client and messages, no engine."""

    def __init__(self, port, species, shape):
        self.client = Tap(Session("127.0.0.1", port, "Alpha"),
                          paths.game_root())
        self.species = species
        self.systems, self.parts = shape
        self.object_id = 0
        self.position = THEIR_AT
        self.speed = 0.0
        self.cloaked = False
        self.region = "Multi1"
        self.alive = False
        self._sent = self._whole_sent = 0.0
        self._whole = None

    @property
    def send(self):
        return self.client.session.send

    def game_time(self):
        return self.client.settings.game_time + time.monotonic() - self._t0

    def joined(self):
        self._t0 = time.monotonic()
        self.send(choose_team(self.client.player))

    def create(self):
        seat = self.client.settings.seat
        self.object_id = self.object_id + NEW_IDS if self.object_id \
            else msg.first_ship_id(seat)
        self.position, self.speed, self.cloaked = THEIR_AT, 0.0, False
        self.region, self.alive, self._whole = "Multi1", True, None
        self.send(msg.create_ship(msg.ShipCreate(
            self.object_id, self.species, self.position,
            (0.0, 0.0, 0.0, 1.0), 0.0, "Alpha", "Multi1", seat=seat,
            player=self.client.player, systems=self.systems)))

    def cloak(self, on):
        self.cloaked = on
        self.send(switch(self.object_id + self.parts["Cloaking Device"], on))
        self.fly(force=True)

    def fly(self, force=False):
        """Ten updates a second, a whole one each second: facing back at us."""
        now = time.monotonic()
        if not self.alive or (not force and now - self._sent < 0.1):
            return
        self._sent = now
        full = self._whole is None or now - self._whole_sent >= 1.0
        flags = msg.F_POWER | (msg.F_CLOAK if full or force else 0)
        if full:
            flags |= msg.F_POSITION | msg.F_FORWARD | msg.F_UP | msg.F_SPEED
        w = Writer().u8(msg.STATE_UPDATE).i32(self.object_id)
        w.f32(self.game_time()).u8(flags)
        if full:
            self._whole, self._whole_sent = self.position, now
            for v in self.position:
                w.f32(v)
            w.bit(False)
            w.cv3(0.0, -1.0, 0.0).cv3(0.0, 0.0, 1.0).cf16(self.speed)
        if flags & msg.F_CLOAK:
            w.bit(self.cloaked)
        self.send(w.bytes(), reliable=False)

    def pump(self):
        self.client.update()
        self.fly()


# -- the match ----------------------------------------------------------------

class Rig:
    def __init__(self, port, log, orders):
        self.port, self.log_path, self.orders = port, log, orders
        self.order_no = 0
        self.loop = None
        self.them = None
        self.match = None       # Dauntless's engine.net.world.World

    # what was seen
    def log(self, since=0):
        return self.log_path.read_text(errors="replace")[since:]

    def mark(self):
        us = self.match.client if self.match else None
        return (len(self.log()), len(us.raw) if us else 0,
                len(self.them.client.raw))

    def us_got(self, mark, opcode):
        return [m for m in self.match.client.raw[mark[1]:] if m[0] == opcode]

    def they_got(self, mark, opcode):
        return [m for m in self.them.client.raw[mark[2]:] if m[0] == opcode]

    def seen(self, mark):
        """For a failure: the opcodes each got and the server's last lines."""
        def count(messages):
            out = {}
            for m in messages:
                out["%02X" % m[0]] = out.get("%02X" % m[0], 0) + 1
            return out
        lines = [line for line in self.log(mark[0]).splitlines()
                 if "StateUpdate" not in line and "dispatch opcode" not in line]
        return "\nDauntless got %s\nscripted got %s\nserver:\n%s" % (
            count(self.match.client.raw[mark[1]:]),
            count(self.them.client.raw[mark[2]:]), "\n".join(lines[-15:]))

    # time
    def tick(self):
        """One game tick of both players, in the host loop's order."""
        started = time.monotonic()
        mission.tick()
        self.loop.tick()
        # The host loop's step boundary: a ship posed by hand has its parts
        # found again before anything can hit it.
        for pSet in list(App.g_kSetManager._sets.values()):
            _h.part_resolve_stale(
                pSet.GetClassObjectList(App.CT_DAMAGEABLE_OBJECT))
        collisions.tick_collisions(TICK_DELTA)
        ship_death.advance(TICK_DELTA)
        self.them.pump()
        time.sleep(max(0.0, TICK_DELTA - (time.monotonic() - started)))

    def run(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.tick()

    def until(self, done, mark, what, seconds=15.0, each=None):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "not within %.0f s: %s%s" % (
                seconds, what() if callable(what) else what, self.seen(mark))
            if each is not None:
                each()
            self.tick()

    def logged(self, mark, text, seconds=10.0):
        self.until(lambda: text in self.log(mark[0]), mark,
                   "the server logs %r" % text, seconds)

    def order(self, words):
        """An order to the server's lab file, answered in its log."""
        self.order_no += 1
        mark = self.mark()
        with self.orders.open("a") as f:
            f.write("%d %s\n" % (self.order_no, words))
        self.logged(mark, 'order %d "%s" done' % (self.order_no, words))

    # the two ships as Dauntless has them
    @property
    def ours(self):
        return self.match.player_ship

    def theirs(self):
        return self.match.ships.get(self.them.object_id)

    def face_off(self):
        """Us at the middle, facing +Y; the other 25 ahead."""
        ours = self.ours
        ours.SetTranslateXYZ(*OUR_AT)
        ours.AlignToVectors(_vector(0.0, 1.0, 0.0), _vector(0.0, 0.0, 1.0))
        ours.SetVelocity(_vector(0.0, 0.0, 0.0))
        ours.UpdateNodeOnly()
        self.them.position = THEIR_AT


def _vector(x, y, z):
    v = App.TGPoint3()
    v.SetXYZ(x, y, z)
    return v


def _region_of(ship):
    pSet = ship.GetContainingSet() if ship is not None else None
    return pSet.GetName() if pSet is not None else None


def _cloak_state(ship):
    cloak = ship.GetCloakingSubsystem()
    return "trying=%s cloaking=%s cloaked=%s" % (
        bool(cloak.IsTryingToCloak()), bool(cloak.IsCloaking()),
        bool(cloak.IsCloaked()))


def _join(rig, r, binary_port):
    """Both into the game, the scripted player first."""
    region = world.load_region("Multi1")
    model = loadspacehelper.CreateShip("BirdOfPrey", region, "Model", "")
    shape = (ship_state.fresh_systems(model), weapons.part_numbers(model))
    region.DeleteObjectFromSet("Model")
    rig.them = them = Scripted(binary_port, mission.species_of("BirdOfPrey"),
                               shape)
    them.client.open()
    end = time.monotonic() + 30
    while them.client.state != "in game":
        assert time.monotonic() < end, \
            "scripted player not in the game: %s" % them.client.reason
        them.client.update()
        time.sleep(0.01)
    them.joined()
    them.create()

    mission.Initialize(pMission=App.Game_GetCurrentGame()
                       .GetCurrentEpisode().GetCurrentMission())
    rig.match = mission._world
    mark = (0, 0, 0)
    rig.until(lambda: rig.match.own_id and them.object_id in rig.match.ships
              and rig.match.own_id in them.client.ships, mark,
              "each has the other's ship", 30)
    rig.ours.SetRadius(RADIUS)
    rig.theirs().SetRadius(RADIUS)
    rig.face_off()
    rig.run(1.5)
    with r.part("join", "scripted"):
        ship = them.client.ships[rig.match.own_id]
        assert ship.name == "Kirk", ship
        assert "Alpha spawned object" in rig.log(), rig.seen(mark)
    with r.part("join", "dauntless"):
        assert rig.theirs().GetName() == "Alpha", rig.seen(mark)
        assert "Kirk spawned object" in rig.log(), rig.seen(mark)


def _need_their_ship(rig):
    """Where an earlier step has lost the scripted ship, it makes another, so
    that this step is judged on its own."""
    if rig.theirs() is not None:
        return
    mark = rig.mark()
    rig.them.create()
    rig.until(lambda: rig.theirs() is not None, mark,
              "Dauntless has the scripted player's ship")
    rig.theirs().SetRadius(RADIUS)
    rig.run(1.0)


def _chat(rig, r):
    them, us = rig.them, rig.match.client
    mark = rig.mark()
    them.send(msg.chat(them.client.player, "hello all"))
    them.send(msg.chat(them.client.player, "hello side", team=True))
    with r.part("chat", "server"):
        rig.logged(mark, "[ALL] Alpha: hello all")
        rig.logged(mark, "[TEAM] Alpha: hello side")
        rig.until(lambda: rig.they_got(mark, msg.CHAT)
                  and rig.they_got(mark, msg.TEAM_CHAT), mark,
                  "the sender gets both back")
    with r.part("chat", "dauntless receives"):
        want = [(them.client.player, "hello all", False),
                (them.client.player, "hello side", True)]
        rig.until(lambda: all(c in us.chat for c in want), mark,
                  "both lines in %r" % us.chat)
    with r.part("chat", "dauntless sends"):
        mark = rig.mark()
        _say("from Kirk", team=False)
        _say("Kirk to the side", team=True)
        rig.logged(mark, "[ALL] Kirk: from Kirk")
        rig.logged(mark, "[TEAM] Kirk: Kirk to the side")
        rig.until(lambda: (us.player, "from Kirk", False) in them.client.chat
                  and (us.player, "Kirk to the side", True) in them.client.chat,
                  mark, "the scripted player reads both: %r" % them.client.chat)


def _say(text, team):
    """Speak as the player does: open the chat field, type, send. The field is
    the chat feature's, so without it there is nothing to type into."""
    from engine.net.features import chat
    panel = chat.ChatPanel()
    panel.open(team)
    panel.dispatch_event("send:" + quote(text))


def _cloak(rig, r):
    them = rig.them
    _need_their_ship(rig)
    mark = rig.mark()
    them.cloak(True)
    with r.part("cloak", "scripted cloaks: server"):
        rig.logged(mark, "cloaking")
        rig.until(lambda: rig.us_got(mark, SUBSYSTEM_SWITCH), mark,
                  "the switch is told to the other player")
    with r.part("cloak", "scripted cloaks: dauntless"):
        rig.until(lambda: rig.theirs().GetCloakingSubsystem().IsCloaked(), mark,
                  "the other ship is cloaked in the engine")
    rig.run(6.0)
    mark = rig.mark()
    them.cloak(False)
    with r.part("cloak", "scripted decloaks: dauntless"):
        rig.logged(mark, "decloaking")
        cloak = rig.theirs().GetCloakingSubsystem()
        rig.until(lambda: not cloak.IsTryingToCloak() and not cloak.IsCloaked(),
                  mark, "the other ship is seen again: " +
                  _cloak_state(rig.theirs()))
        assert "trying to cloak" not in rig.log(mark[0])
    rig.run(6.0)

    ours = rig.ours.GetCloakingSubsystem()
    mark = rig.mark()
    ours.StartCloaking()

    def told(on):
        """What the scripted player was last told of our cloak."""
        for m in reversed(rig.they_got(mark, msg.STATE_UPDATE)):
            u = msg.parse_state(m)
            if u.object_id == rig.match.own_id and u.cloaked is not None:
                return u.cloaked is on
        return False

    with r.part("cloak", "dauntless cloaks"):
        rig.until(lambda: told(True), mark, "the scripted player is told we "
                  "cloak (%s)" % _cloak_state(rig.ours))
        rig.logged(mark, "cloaking")
    rig.run(6.0)
    mark = rig.mark()
    ours.StopCloaking()
    with r.part("cloak", "dauntless decloaks"):
        rig.until(lambda: told(False), mark,
                  "the scripted player is told we decloak")
        rig.logged(mark, "decloaking")
    rig.run(6.0)


def _collision(rig, r):
    them = rig.them
    _need_their_ship(rig)
    rig.face_off()
    rig.run(1.0)
    mark = rig.mark()
    hull = rig.theirs().GetHull().GetConditionPercentage()
    them.send(collision_report(them.object_id, 20.0))
    with r.part("collision", "scripted report: server"):
        rig.logged(mark, "Collision: Alpha took")
    with r.part("collision", "scripted report: dauntless"):
        rig.until(lambda: rig.theirs().GetHull().GetConditionPercentage()
                  < hull, mark, "the other ship's hull falls from %.3f" % hull)

    mark = rig.mark()
    ours = rig.ours
    hull = ours.GetHull().GetConditionPercentage()
    # Nose into the other ship: a slow bump, so that our weapons survive it
    # for the steps that follow.
    ours.SetTranslateXYZ(0.0, THEIR_AT[1] - 1.5 * RADIUS, 0.0)
    ours.SetVelocity(_vector(0.0, 0.5, 0.0))
    ours.UpdateNodeOnly()
    for ship in (ours, rig.theirs()):
        _h.part_resolve(ship)           # posed by hand, not by a tick
    collisions.tick_collisions(TICK_DELTA)
    with r.part("collision", "dauntless rams"):
        rig.logged(mark, "Collision: Kirk took")
        rig.until(lambda: ours.GetHull().GetConditionPercentage() < hull, mark,
                  "our hull falls from %.3f by the host's word" % hull)
        assert "collision ownership fail" not in rig.log(mark[0])
    rig.run(1.0)
    rig.face_off()


def _refusals(phasers, target):
    """Which of the engine's conditions for firing is not met."""
    from engine.appc import weapon_subsystems as ws
    sensors = phasers.GetParentShip().GetSensorSubsystem()
    def ask(name, *args):
        try:
            return getattr(ws, name)(*args)
        except Exception as error:
            return type(error).__name__

    said = {name: ask(name, phasers)
            for name in ("_is_on", "_is_offline", "_cloak_blocks_fire",
                         "_dewarp_blocks_fire")}
    said["undetectable"] = target is None \
        or ask("_target_undetectable", phasers, target)
    said["in range"] = target is not None and phasers._can_engage(
        phasers.GetParentShip(), target)
    said["sensors"] = (round(sensors.GetConditionPercentage(), 2),
                       bool(sensors.IsDisabled()))
    return said


def _weapons_of(rig):
    """What stands between our phasers and a shot, for a failure."""
    ours, target = rig.ours, rig.theirs()
    phasers = ours.GetPhaserSystem()
    banks = [phasers.GetChildSubsystem(i)
             for i in range(phasers.GetNumChildSubsystems())]
    at = ours.GetWorldLocation()
    to = target.GetWorldLocation() if target is not None else None
    return "system %r condition %.2f disabled=%s on=%s power=%r; alert=%s " \
        "banks=%s target at %r, us at %r, %s" % (
        phasers.GetName(), phasers.GetConditionPercentage(),
        bool(phasers.IsDisabled()), bool(phasers.IsOn()),
        round(phasers.GetNormalPowerPercentage(), 2),
        ours.GetAlertLevel(),
        [(b.GetName(), round(b.GetConditionPercentage(), 2),
          round(b.GetChargeLevel(), 2), bool(b.IsDisabled())) for b in banks],
        to and (round(to.x), round(to.y), round(to.z), _region_of(target)),
        (round(at.x), round(at.y), round(at.z), _region_of(ours)),
        _cloak_state(ours))


def _kill(rig, r):
    them = rig.them
    _need_their_ship(rig)
    rig.face_off()
    rig.run(1.0)
    victim, victim_ship = them.object_id, rig.theirs()
    # The ram was on our nose, where the Vor'cha's one phaser bank sits, and
    # can leave our sensors disabled, with which we see nothing to fire at:
    # the lab mends both. It then leaves the other ship one touch from the
    # end; the shot is ours.
    rig.order("condition Kirk 2000 Disruptor")
    rig.order("condition Kirk 7000 Sensor_Array")
    rig.run(3.0)                        # until we have heard it is whole
    rig.order("condition Alpha 0 Shield_Generator")
    rig.order("hull Alpha 1")
    mark = rig.mark()
    ours = rig.ours
    ours.SetAlertLevel(App.ShipClass.RED_ALERT)
    ours.SetTarget(victim_ship.GetName())
    phasers = ours.GetPhaserSystem()
    _refusals(phasers, victim_ship)     # the failure message must not fail

    tries = {"asked": 0, "took": 0}

    def shoot():
        target = rig.match.ships.get(victim)
        if target is not None and not phasers.IsFiring():
            phasers.StartFiring(target)
            tries["asked"] += 1
            tries["took"] += bool(phasers.IsFiring())

    def why():
        return "our phasers kill it; asked to fire %d times, %d took; told " \
            "the host of %r; %s" % (tries["asked"], tries["took"],
                                    sorted(rig.match.weapons.held),
                                    _weapons_of(rig)) + " gates=%r" % (
            _refusals(phasers, rig.match.ships.get(victim)),)

    with r.part("kill", "server"):
        rig.until(lambda: "destroyed by" in rig.log(mark[0]), mark, why, 45,
                  each=shoot)
        rig.logged(mark, "Alpha destroyed by phasers from Kirk")
    phasers.StopFiring()
    them.alive = False
    with r.part("kill", "scripted told"):
        rig.until(lambda: rig.they_got(mark, msg.SCORE_CHANGE), mark,
                  "a score change")
        m = Reader(rig.they_got(mark, msg.SCORE_CHANGE)[0][1:])
        killer, kills, _score = m.i32(), m.i32(), m.i32()
        victim_player, deaths = m.i32(), m.i32()
        assert (killer, kills, victim_player, deaths) == (
            rig.match.client.player, 1, them.client.player, 1)
        assert any(msg.parse_exploding(x) and msg.parse_exploding(x)[0] ==
                   victim for x in rig.they_got(mark, msg.PYTHON_EVENT)
                   if len(x) >= 25), rig.seen(mark)
    with r.part("kill", "dauntless ship"):
        rig.until(lambda: victim not in rig.match.ships
                  and (victim_ship.IsDying() or victim_ship.IsDead()),
                  mark, "the other ship is blown up")
    with r.part("kill", "dauntless score"):
        us, them_id = rig.match.client.player, them.client.player
        rig.until(lambda: _score_of(rig, us)[0] == 1
                  and _score_of(rig, them_id)[1] == 1, mark,
                  "one kill for us, one death for them")
    rig.run(8.0)                        # until the wreck has burnt out
    rig.face_off()
    mark = rig.mark()
    them.create()
    with r.part("kill", "scripted comes back"):
        rig.until(lambda: rig.theirs() is not None, mark,
                  "Dauntless has the new ship")
        rig.theirs().SetRadius(RADIUS)
        rig.run(1.0)


def _match_of(rig):
    """What Dauntless keeps of the match (match_flow's state(client))."""
    match = getattr(rig.match.client, "match", None)
    assert match is not None, "Dauntless keeps no score or round state"
    return match


def _score_of(rig, player):
    """(kills, deaths) as Dauntless has them."""
    score = _match_of(rig).scores.get(player)
    return (score.kills, score.deaths) if score else (0, 0)


def _warp(rig, r):
    them = rig.them
    _need_their_ship(rig)
    rig.face_off()
    for out, region in (("out", "Multi2"), ("back", "Multi1")):
        mark = rig.mark()
        them.send(start_warp(them.object_id, region, THEIR_AT))
        them.speed = 699.78             # as a warping ship tells
        rig.run(1.0)
        them.speed = 0.0
        with r.part("warp", "scripted %s: server" % out):
            rig.logged(mark, "warps to " + region)
            rig.logged(mark, "out of warp in " + region)
            rig.until(lambda: rig.us_got(mark, ENTER_SET)
                      and rig.they_got(mark, ENTER_SET), mark,
                      "both are told it has arrived")
        them.region = region
        with r.part("warp", "scripted %s: dauntless" % out):
            def there():
                ship = rig.theirs()
                if region == "Multi1":
                    return ship is not None and _region_of(ship) == "Multi1"
                return ship is None or _region_of(ship) != "Multi1"
            rig.until(there, mark, "the other ship is %s; it is in %r" %
                      (out, _region_of(rig.theirs())))
        rig.run(2.0)

    for out, region in (("out", "Multi2"), ("back", "Multi1")):
        mark = rig.mark()
        with r.part("warp", "dauntless " + out):
            _engage_warp(rig, region)
            rig.logged(mark, "warps to " + region)
            rig.logged(mark, "out of warp in " + region, 20)
            rig.until(lambda: _region_of(rig.ours) == region, mark,
                      "we are in %s, not %r" % (region, _region_of(rig.ours)))
            sent = [m for m in rig.they_got(mark, START_WARP)]
            assert sent and Reader(sent[0][13:]).i32() == rig.match.own_id, \
                rig.seen(mark)
        rig.run(3.0)


def _engage_warp(rig, region):
    """As the helm's warp button does, once it has a course."""
    App.WarpSequence_Create(rig.ours, "Systems.%s.%s" % (region, region),
                            5.0, "Player Start").Play()


def _round_end_and_restart(rig, r):
    them = rig.them
    _need_their_ship(rig)
    ships_before = (rig.match.own_id, them.object_id)
    mark = rig.mark()
    try:
        _engage_warp(rig, "Multi2")
    except Exception:
        traceback.print_exc()           # the warp steps say what is wrong
    them.send(start_warp(them.object_id, "Multi2", THEIR_AT))
    rig.run(1.0)
    with r.part("round end", "server, ships mid-warp"):
        rig.order("end")
        rig.logged(mark, "EndGame: reason=1")
        # The host keeps the end from a ship in warp, until 10 s after it.
        rig.until(lambda: rig.us_got(mark, msg.END_GAME), mark,
                  "Dauntless is told the round is over", 40)
    with r.part("round end", "dauntless"):
        match = _match_of(rig)
        rig.until(lambda: match.over == 1, mark,
                  "Dauntless holds the round over, time up")
    with r.part("round end", "server, ships mid-warp"):
        rig.until(lambda: rig.they_got(mark, msg.END_GAME), mark,
                  "the ship mid-warp is told once it has arrived", 40)
        since = rig.log(mark[0])
        assert -1 < since.find("EndGame") < since.find("out of warp"), \
            rig.seen(mark)

    with r.part("restart", "server"):
        rig.logged(mark, "Next round, 8 seconds", 40)
        rig.until(lambda: rig.us_got(mark, msg.RESTART)
                  and rig.they_got(mark, msg.RESTART), mark,
                  "both are told of the new round", 40)
    end_mark = mark
    them.alive = False
    with r.part("restart", "dauntless clears the round"):
        rig.until(lambda: ships_before[1] not in rig.match.ships, end_mark,
                  "the last round's ship of the other player is gone")
        assert _match_of(rig).over is None, "the round is still held over"
        assert _score_of(rig, rig.match.client.player) == (0, 0)
    them.create()
    with r.part("restart", "dauntless flies again"):
        rig.until(lambda: rig.match.own_id != ships_before[0]
                  and rig.match.own_id in them.client.ships, end_mark,
                  "a new ship of ours reaches the other player", 20)
        assert _region_of(rig.ours) == "Multi1", _region_of(rig.ours)
    with r.part("restart", "scripted flies again"):
        rig.logged(end_mark, "Alpha spawned object")
        rig.until(lambda: rig.theirs() is not None, end_mark,
                  "Dauntless has the other's new ship")


def _fly(tmp):
    root = Path(SERVER_DIR)
    binary = next(root.glob("build*/openbc-server.exe" if os.name == "nt"
                            else "build*/openbc-server"))
    log, orders, said = tmp / "s.log", tmp / "orders.txt", tmp / "out.txt"
    orders.write_text("")
    r = Results()
    loop = GameLoop()       # first: it readies the engine's native parts
    patch = pytest.MonkeyPatch()
    patch.setattr(mission, "Client", Tap)
    patch.setenv("DAUNTLESS_JOIN", "127.0.0.1:%d" % PORT)
    patch.setenv("DAUNTLESS_PLAYER_NAME", "Kirk")
    patch.setenv("DAUNTLESS_SHIP", "Vorcha")
    patch.delenv("DAUNTLESS_PASSWORD", raising=False)
    game, episode = Game(), Episode()
    episode.SetCurrentMission(Mission())
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    with said.open("w") as out:
        proc = subprocess.Popen(
            [str(binary), "-p", str(PORT), "--bind", "127.0.0.1",
             "--no-master", "--no-lan", "--manifest",
             "manifests/vanilla-1.1.json", "--data", "data/vanilla-1.1",
             "--all-maps", "--restart-after", "8", "--lab-orders", str(orders),
             "--log-level", "debug", "--log-file", str(log)],
            cwd=root, stdout=out, stderr=subprocess.STDOUT)
        rig = Rig(PORT, log, orders)
        rig.loop = loop
        try:
            time.sleep(0.5)
            assert proc.poll() is None, said.read_text(errors="replace")
            _join(rig, r, PORT)
            for step in (_chat, _cloak, _collision, _kill, _warp,
                         _round_end_and_restart):
                try:
                    step(rig, r)
                except Exception:
                    # What the step had not yet judged fails with this.
                    name = step.__name__.strip("_")
                    names = {"round_end_and_restart": ("round end", "restart")}
                    for key in PARTS:
                        if key[0] in names.get(name, (name,)):
                            r.setdefault(key[:2], traceback.format_exc())
        except Exception:
            for key in PARTS:
                r.setdefault(key[:2], traceback.format_exc())
        finally:
            mission.shutdown()
            if rig.them is not None:
                rig.them.client.leave()
            proc.kill()
            proc.wait()
            ship_death.reset()
            # Later tests make their own regions: leave no ship behind.
            App.g_kSetManager.DeleteAllSets()
            _set_current_game(None)
            patch.undo()
    return r


@pytest.fixture(scope="module")
def flown(tmp_path_factory):
    if not SERVER_DIR:
        pytest.skip("DAUNTLESS_TEST_SERVER_DIR not set")
    return _fly(tmp_path_factory.mktemp("full_match"))


@pytest.mark.parametrize(
    "step,part,feature", PARTS,
    ids=["%s - %s" % (step, part) for step, part, _ in PARTS])
def test_match(flown, step, part, feature):
    assert (step, part) in flown, "the match never came to this"
    problem = flown[step, part]
    if problem is None:
        return
    if feature and importlib.util.find_spec(
            "engine.net.features." + feature) is None:
        lines = problem.strip().splitlines()
        seen = next((x for x in lines if "Error:" in x), lines[-1])
        pytest.skip("waits for net/%s; seen: %s" % (feature, seen))
    pytest.fail(problem, pytrace=False)

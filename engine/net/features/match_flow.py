# Written from OpenBC (GPL-3.0-or-later): its round, scoring and departure docs and server code
"""The match itself: its rules, teams, scores, the end of a round, the next
one, and players leaving. The host decides all of it; we keep what it says.

What other parts read: state(client). The client's events gain ("match over",
reason) and ("restart",).

    [35][player limit][system][minutes, 255 none]([end time i32])[limit, 255 none]
    [36][killer i32]([kills][score])[victim][deaths][count u8] count x [player][score]
    [37][player][kills][deaths][score]       [3F] the same, then [team u8]
    [40][team u8][kills][score]              [41][player][team u8]
    [38][reason i32]     [39]

In the starbase mission every player's game says itself that the starbase is
gone, [38][4], once its burning is over (the game's script, Mission5).

The team in a team match is DAUNTLESS_TEAM (1 or 2); without it, the side with
fewer players.
"""

import math
import os
import time
from dataclasses import dataclass

from engine.net.codec import Reader, Writer

SCORE_CHANGE, SCORE, END_GAME, RESTART = 0x36, 0x37, 0x38, 0x39
TEAM_SCORE_INIT, TEAM_TOTALS, TEAM = 0x3F, 0x40, 0x41

_TEAM_MAPS = ("Mission2", "Mission3", "Mission5")
_STARBASE_MAP = "Mission5"      # its limit counts the defenders' kills
_STARBASE_SPECIES, _STARBASE_DEAD = 30, 4
REASONS = {0: "The game is over", 1: "Time expired", 2: "Frag limit reached",
           3: "Score limit reached", 4: "Starbase destroyed",
           5: "Borg destroyed", 6: "Enterprise destroyed"}
NOTICE_S = 8.0
NOTICE_MAX = 4

_clock = time.monotonic


@dataclass
class Score:
    kills: int = 0
    deaths: int = 0
    score: int = 0


class Match:
    """One match as the host has told it. Teams are 0 and 1, None for none."""

    def __init__(self):
        self.player_limit = 0
        self.minutes = None         # the time limit, or None
        self.end_time = None        # game seconds, with a time limit
        self.limit = None           # tens of thousands of points (kills: Mission5)
        self.team_mode = False
        self.mission = ""           # the rules' script, such as Mission3
        self.starbase = False
        self.team = None            # ours
        self.teams = {}             # player number -> team
        self.scores = {}            # player number -> Score
        self.totals = [(0, 0), (0, 0)]      # (kills, score) of each team
        self.over = None            # the reason the round ended, while it has
        self.at_end = set()         # the players there when it did
        self.rounds = 0             # restarts seen
        self._notices = []          # (until, text)
        self._game_start = (0.0, 0.0)       # (game time, our clock then)

    def game_time(self) -> float:
        then, at = self._game_start
        return then + _clock() - at

    def time_left(self):
        """Seconds, or None without a time limit."""
        if self.end_time is None:
            return None
        if self.over is not None:
            return 0.0
        return max(0.0, self.end_time - self.game_time())

    def notice(self, text: str):
        self._notices = (self._notices + [(_clock() + NOTICE_S, text)])[-NOTICE_MAX:]

    def notices(self) -> list:
        now = _clock()
        return [text for until, text in self._notices if until > now]


def state(client) -> Match:
    match = getattr(client, "match", None)
    if match is None:
        match = client.match = Match()
    return match


def name_of(client, player: int) -> str:
    """A player's name, from their introduction, else from their ship."""
    if player == client.player and client.session.name:
        return client.session.name
    name = getattr(client, "players", {}).get(player)
    if name:
        return name
    for ship in client.ships.values():
        if ship.player == player:
            return ship.name
    return "Player %d" % player


def _present(client) -> set:
    gone = getattr(client.session, "gone", set())
    present = set(getattr(client, "players", {})) - gone
    present.update(s.player for s in client.ships.values() if s.player)
    if client.player:
        present.add(client.player)
    return present


def rows(client) -> list:
    """The score table, best first: a dict per player. As the original's
    script, only the players who are there (a score is kept for one who comes
    back). It draws its list no more once the round is over, so whoever was
    there at the end stays on the results."""
    match = state(client)
    present = _present(client)
    listed = present | match.at_end if match.over is not None else present
    out = []
    for player in listed:
        if player < 2:              # 0: nobody; 1: the server
            continue
        score = match.scores.get(player, Score())
        left = player not in present
        out.append({"player": player, "name": name_of(client, player),
                    "team": match.teams.get(player), "kills": score.kills,
                    "deaths": score.deaths, "score": score.score,
                    "me": player == client.player, "left": left})
    out.sort(key=lambda r: (-r["score"], -r["kills"], r["deaths"], r["player"]))
    return out


# -- teams --------------------------------------------------------------------

def team_message(player: int, team: int) -> bytes:
    return Writer().u8(TEAM).i32(player).u8(team).bytes()


def wanted_team():
    """DAUNTLESS_TEAM, as 0 or 1; None when it names no team."""
    value = os.environ.get("DAUNTLESS_TEAM", "").strip()
    return {"1": 0, "2": 1}.get(value)


def choose_team(client, team: int):
    """Take a side and tell the host. Before our ship is made, each round."""
    match = state(client)
    match.team = match.teams[client.player] = team
    client.session.send(team_message(client.player, team))


def _join_a_team(client):
    match = state(client)
    if not match.team_mode:
        return
    team = match.team if match.team is not None else wanted_team()
    if team is None:
        others = [t for p, t in match.teams.items() if p != client.player]
        team = 1 if others.count(1) < others.count(0) else 0
    choose_team(client, team)


# -- the host's messages ------------------------------------------------------

def match_settings(client, m: bytes):
    """The 0x35 the client has just taken."""
    r = Reader(m)
    r.u8()
    match = state(client)
    match.player_limit = r.u8()
    r.u8()                              # the system: client.system_index
    minutes = r.u8()
    match.minutes = match.end_time = None
    if minutes != 255:
        match.minutes, match.end_time = minutes, r.i32()
    limit = r.u8()
    match.limit = None if limit == 255 else limit
    settings = client.settings
    if settings is not None:
        match._game_start = (settings.game_time, _clock())
        mission = settings.map_name.rsplit(".", 1)[-1]
        match.mission = mission
        match.team_mode = mission in _TEAM_MAPS
        match.starbase = mission == _STARBASE_MAP


def _side(value):
    return value if value in (0, 1) else None


def _score(client, m: bytes):
    r = Reader(m)
    opcode = r.u8()
    player = r.i32()
    score = Score(r.i32(), r.i32(), r.i32())
    match = state(client)
    if opcode == TEAM_SCORE_INIT:
        match.team_mode = True
        team = _side(r.u8())
        if team is not None:
            match.teams[player] = team
        else:
            match.teams.pop(player, None)
    match.scores[player] = score


def _totals(client, m: bytes):
    r = Reader(m)
    r.u8()
    team = _side(r.u8())
    totals = (r.i32(), r.i32())
    if team is not None:
        state(client).team_mode = True
        state(client).totals[team] = totals


def _team(client, m: bytes):
    r = Reader(m)
    r.u8()
    player, team = r.i32(), _side(r.u8())
    if team is None:
        return
    match = state(client)
    match.teams[player] = team
    if player == client.player:
        match.team = team


def _score_change(client, m: bytes):
    r = Reader(m)
    r.u8()
    match = state(client)
    killer = r.i32()
    kills = points = 0
    if killer:
        kills, points = r.i32(), r.i32()
    victim, deaths = r.i32(), r.i32()
    others = [(r.i32(), r.i32()) for _ in range(r.u8())]

    def of(player):
        return match.scores.setdefault(player, Score())

    if killer:
        of(killer).kills, of(killer).score = kills, points
    if victim:
        of(victim).deaths = deaths
    for player, total in others:
        if player:
            of(player).score = total

    lost = name_of(client, victim) if victim else "The starbase"
    if killer and killer != victim:
        match.notice("%s destroyed %s" % (name_of(client, killer),
                                          lost if victim else "the starbase"))
    else:
        match.notice("%s was destroyed" % lost)


def _end(client, m: bytes):
    r = Reader(m)
    r.u8()
    reason = r.i32()
    match = state(client)
    if match.over is None:              # the host may say it again
        match.at_end = _present(client)
        client.events.append(("match over", reason))
    match.over = reason


def _restart(client, m: bytes):
    match = state(client)
    match.over = None
    match.rounds += 1
    match.scores.clear()
    match.teams.clear()                 # the host has forgotten them too
    match.totals = [(0, 0), (0, 0)]
    match._notices = []
    if match.minutes is not None:
        match.end_time = int(match.game_time()) + match.minutes * 60
    client.ships.clear()                # every ship of the round is gone
    getattr(client, "wrecks", {}).clear()
    if match.team is not None:
        _join_a_team(client)            # before the new ship is made
    client.events.append(("restart",))


def request_restart(client):
    """The host takes this from the player in the lowest seat only."""
    client.session.send(bytes([RESTART]))


MESSAGES = {SCORE_CHANGE: _score_change, SCORE: _score, END_GAME: _end,
            RESTART: _restart, TEAM_SCORE_INIT: _score, TEAM_TOTALS: _totals,
            TEAM: _team}


# -- in the engine ------------------------------------------------------------

def _clear_the_others(world):
    for object_id in list(world.ships):
        world._remove(object_id)


#: While we have no ship between rounds: (the set the view was told to show,
#: whether keys were taken), to give back.
_held_back = None


def _take_our_ship(world):
    """Our own ship out of the world, as on the original: nothing to fly, aim,
    fire or set until the next round. The region stays on the screen."""
    global _held_back
    import App
    import MissionLib
    from engine.appc import ship_death
    from engine.appc.top_window import TopWindow_GetTopWindow
    from engine.net.features import warp
    warp.abort(world)
    ship = world.player_ship
    pSet = ship.GetContainingSet()
    if pSet is None or _held_back is not None:
        return
    for system in (ship.GetPhaserSystem(), ship.GetPulseWeaponSystem(),
                   ship.GetTractorBeamSystem()):
        if system is not None:
            system.StopFiring()
    ship.SetTarget(None)
    top = TopWindow_GetTopWindow()
    shown = App.g_kSetManager.get_explicit_rendered_set()
    _held_back = (None if shown is None else shown.GetName(),
                  top.IsKeyboardInputAllowed())
    # With no ship the view would follow none: name the region.
    App.g_kSetManager.MakeRenderedSet(pSet.GetName())
    top.AllowKeyboardInput(0)       # chat and the menus read the keys directly
    MissionLib.DetachCrewMenus()    # the next ship's are made afresh
    ship_death.forget(ship)
    pSet.DeleteObjectFromSet(ship.GetName())


def _give_back():
    global _held_back
    if _held_back is None:
        return
    import App
    from engine.appc.top_window import TopWindow_GetTopWindow
    shown, keys = _held_back
    _held_back = None
    if shown is None:
        App.g_kSetManager.ClearRenderedSet()
    else:
        App.g_kSetManager.MakeRenderedSet(shown)
    TopWindow_GetTopWindow().AllowKeyboardInput(keys)


def _over(world, event=None):
    """The round has ended: every ship goes, ours with them, and we stop
    saying where we are, until the next round. A lost ship does not come back."""
    from engine.net import weapons
    _clear_the_others(world)
    weapons.active = None
    world.weapons.held.clear()
    world._back_at = math.inf
    world._burning_until = -math.inf
    # A story's ending is played around our ship; it keeps no round.
    if world.own_id and getattr(world.client, "story", None) is None:
        _take_our_ship(world)


def _new_round(world, event=None):
    """Everybody starts again: a fresh ship for us, now."""
    _clear_the_others(world)
    _give_back()
    world.weapons.held.clear()
    # None: no ship of ours yet (still choosing one), nothing to bring back.
    world._back_at = -math.inf if world.own_id else None


def _exploding(world, event):
    wreck = getattr(world.client, "wrecks", {}).get(event[1])
    if (wreck is not None and wreck.species == _STARBASE_SPECIES
            and state(world.client).starbase):
        # [seconds it burns, when that is over]
        world.starbase_burns = [event[2], None]


def watch(world, now):
    burns = getattr(world, "starbase_burns", None)
    if burns is None:
        return
    if burns[1] is None:
        burns[1] = now + burns[0]
    elif now >= burns[1]:
        world.starbase_burns = None
        world.client.session.send(
            Writer().u8(END_GAME).i32(_STARBASE_DEAD).bytes())


EVENTS = {"match over": _over, "restart": _new_round,
          "exploding": _exploding}


def stopped():
    _give_back()


def started(world, mission):
    client = world.client
    if getattr(client, "match", None) is None:
        return
    _join_a_team(client)
    if client.match.over is not None:
        _over(world)

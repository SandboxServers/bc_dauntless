# Written for OpenBC (GPL-3.0-or-later)
"""The story of a mission that the server runs: what it wants shown.

The server runs the mission's script and says, by name, what each game is to
show from its own files. No words and no sound are sent.

    [0x60][kind u8][count u8] then count x [len u8][latin-1 text]

    LINE         text database, line id, who speaks
    GOAL_ADD     text database of the goals, goal id
    GOAL_DONE    goal id
    CUTSCENE     name of the ship to look at
    CUTSCENE_END
    WORDS        plain words for the subtitle line

A message that comes before the match is set up is kept and shown then.
"""

import App

from engine.net.codec import CodecError, Reader

STORY = 0x60
LINE, GOAL_ADD, GOAL_DONE, CUTSCENE, CUTSCENE_END, WORDS = 1, 2, 3, 4, 5, 6
CAMERA = "StoryCam"
LINE_PRIORITY = 2
WORDS_SHOWN_S = 6.0
CUTSCENE_LIMIT_S = 30.0     # the camera comes back even if the end is never told

_world = None
_cutscene = None            # the name of the set, while one plays
_watched = None             # (the ship looked at, when the camera comes back at the latest)


def parse(m: bytes):
    """(kind, texts)"""
    r = Reader(m[1:])
    kind = r.u8()
    return kind, [r.raw(r.u8()).decode("latin-1") for _ in range(r.u8())]


def _read(client, m: bytes):
    try:
        told = parse(m)
    except CodecError:
        return
    shown = getattr(client, "story", None)
    if shown is None:
        shown = client.story = []
        client.story_waiting = []
    shown.append(told)                  # what was asked of us, in order
    client.story_waiting.append(told)


def _database(path):
    return App.g_kLocalizationManager.Load(path)


def _line(world, database, line_id, speaker):
    from engine.appc import crew_speech
    crew_speech.emit(speaker, _database(database), line_id, LINE_PRIORITY)


def _goal_add(world, database, goal):
    import MissionLib
    episode = App.Game_GetCurrentGame().GetCurrentEpisode()
    if database:                        # else the episode has its own
        episode.SetDatabase(database)
    MissionLib.AddGoal(goal)
    _say_of_goal(world, "New objective", goal)


def _say_of_goal(world, what, goal):
    """The view from outside has no list of objectives, so it is said."""
    database = App.Game_GetCurrentGame().GetCurrentEpisode().GetDatabase()
    text = database.GetString(goal) if database is not None else goal
    _words(world, "%s: %s" % (what, text.GetCString() if hasattr(text, "GetCString") else text))


def _goal_done(world, goal):
    # The game's MissionLib.RemoveGoal gives up without the first officer's
    # menu of objectives; the episode keeps the list either way.
    App.Game_GetCurrentGame().GetCurrentEpisode().RemoveGoal(goal)
    _say_of_goal(world, "Objective complete", goal)


def _cutscene_end(world=None):
    global _cutscene
    if _cutscene is None:
        return
    import Actions.CameraScriptActions as camera
    import MissionLib
    name, _cutscene = _cutscene, None
    camera.CutsceneCameraEnd(None, name, CAMERA)
    MissionLib.EndCutscene(None)


def _cutscene_begin(world, ship):
    global _cutscene, _watched
    import Actions.CameraScriptActions as camera
    import MissionLib
    _cutscene_end()
    name = world.set.GetName()
    if world.set.GetObject(ship) is None:
        print("[net story] no cutscene: there is no %r here to look at" % ship)
        return
    _cutscene, _watched = name, (ship, None)
    MissionLib.StartCutscene(None)
    camera.CutsceneCameraBegin(None, name, CAMERA)
    camera.TargetWatch(None, name, world.player_ship.GetName(), ship)


def _words(world, text):
    import MissionLib
    MissionLib.TextBanner(None, App.TGString(text), 0.5, 0.2, WORDS_SHOWN_S)


SHOW = {LINE: _line, GOAL_ADD: _goal_add, GOAL_DONE: _goal_done,
        CUTSCENE: _cutscene_begin,
        CUTSCENE_END: lambda world: _cutscene_end(), WORDS: _words}

MESSAGES = {STORY: _read}
EVENTS = {"match over": lambda world, event: _cutscene_end()}


def _give_back(world, now):
    """The camera is the player's again once what it looks at is gone, or in time."""
    global _watched
    if _cutscene is None:
        return
    ship, until = _watched
    if until is None:
        _watched = (ship, until) = (ship, now + CUTSCENE_LIMIT_S)
    gone = world.set.GetObject(ship) is None
    if gone or now >= until:
        print("[net story] cutscene ended here: %s" % ("%r is gone" % ship if gone else "no end was told"))
        _cutscene_end()


def watch(world, now):
    """Also after the end: what came with it is still shown."""
    _give_back(world, now)
    waiting = getattr(world.client, "story_waiting", None)
    while waiting:
        kind, texts = waiting.pop(0)
        try:
            SHOW[kind](world, *texts)
        except Exception as error:      # a story that cannot be shown stops no match
            print("[net story] %d %r not shown: %r" % (kind, texts, error))


def started(world, mission):
    global _world
    _world = world


def stopped():
    global _world
    _cutscene_end()
    _world = None

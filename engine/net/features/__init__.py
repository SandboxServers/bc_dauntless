"""One module per part of a match, so each can be written on its own.

A module here may define any of these; all are optional:

    MESSAGES = {opcode: fn(client, message)}   read a message (before the
                                               client's own reading of it);
                                               False: not this part's after all
    EVENTS = {name: fn(world, event)}          show a client event in the engine
    tick(world, now, game_time)                once per tick, while in the game
    watch(world, now)                          every tick, also after the end
                                               and while our ship is lost
    started(world, mission)                    the match has been set up
    stopped()                                  the match has been left
    host_lost(reason)                          the host went away, after stopped
"""

import importlib

NAMES = ("maps", "host_file", "cloak", "collisions", "warp", "chat", "match_flow",
         "screens", "story", "story_pilot", "torpedoes", "late_join",
         "wrecks", "cannons", "repair", "switches", "tractor", "self_destruct", "sensors",
         "missing", "docking")


def _load():
    out = []
    for name in NAMES:
        try:
            out.append(importlib.import_module(__name__ + "." + name))
        except ModuleNotFoundError as error:
            if error.name != __name__ + "." + name:
                raise
    return out


MODULES = _load()


def message(client, m: bytes) -> bool:
    """True where a feature took the message."""
    for module in MODULES:
        read = getattr(module, "MESSAGES", {}).get(m[0])
        if read is not None:
            if read(client, m) is not False:
                return True
    return False


def event(world, item) -> bool:
    taken = False
    for module in MODULES:
        show = getattr(module, "EVENTS", {}).get(item[0])
        if show is not None:
            show(world, item)
            taken = True
    return taken


def call(hook: str, *args):
    for module in MODULES:
        function = getattr(module, hook, None)
        if function is not None:
            function(*args)

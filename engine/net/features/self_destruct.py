# Written from OpenBC (GPL-3.0-or-later): its self-destruct docs and server code
"""Self-destruct in a match: the game's own key (Ctrl+D) asks the host.

The request is the one byte [13]. Nothing is hurt here: the host ends the ship
and says so as for any other, and its explosion takes it from there.
"""

OPCODE = 0x13

_HANDLER = __name__ + ".on_self_destruct"

_world = None
_mission = None


def started(world, mission):
    import App
    global _world, _mission
    stopped()
    _world, _mission = world, mission
    App.g_kEventManager.AddBroadcastPythonFuncHandler(
        App.ET_INPUT_SELF_DESTRUCT, mission, _HANDLER)


def stopped():
    global _world, _mission
    if _mission is not None:
        import App
        App.g_kEventManager.RemoveBroadcastHandler(
            App.ET_INPUT_SELF_DESTRUCT, _mission, _HANDLER)
    _world = _mission = None


def on_self_destruct(pObject, pEvent):
    world = _world
    # No ship to end before ours is made, while it is lost, or after a round.
    if world is None or not world.own_id or world._back_at is not None:
        return
    world.client.session.send(bytes([OPCODE]))

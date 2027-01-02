# Written from OpenBC (GPL-3.0-or-later): its cloak and state update docs, its server code
"""Cloaking in a match.

A cloak crosses the wire as one bit of the ship updates: whether the device is
switched on. Original games never send StartCloak (0x0E) or StopCloak (0x0F),
so neither do we. Each side runs the fade itself, with the engine's own cloak,
which also does what a cloak means: a ship trying to cloak cannot fire, and a
cloaked one is hidden from sensors and sight as in single player.

One thing of our own ship differs from our engine, as the original has it: a
cloak dropped because the reserve ran out fades out.
"""

from engine.net import messages as msg
from engine.net.codec import Writer

SEND_S = 1.0                # our bit again, as with each whole position

_own = None                 # (our ship's id, the bit, when) as last sent
_others = {}                # host object id -> (engine ship's id, the bit)
_world = None
_mission = None
_hidden = None              # our ship's id, last seen wholly cloaked

_HANDLERS = (("ET_DECLOAK_COMPLETED", __name__ + ".on_dropped"),)


def cloak_update(object_id: int, game_time: float, on: bool) -> bytes:
    """A ship update that holds the cloak bit alone."""
    return Writer().u8(msg.STATE_UPDATE).i32(object_id).f32(game_time) \
        .u8(msg.F_CLOAK).bit(on).bytes()


def _cloak(ship):
    return None if ship is None else ship.GetCloakingSubsystem()


def _switch(cloak, on):
    if bool(cloak.IsTryingToCloak()) == on:
        return
    if not on:
        cloak.StopCloaking()
    elif not (cloak.IsDisabled() or cloak.IsDestroyed()):
        cloak.StartCloaking()       # a broken device: once it is repaired


def _told(world, event):
    """("cloaked", object id, bit): the host's word on another's ship."""
    _, object_id, on = event
    ship = world.ships.get(object_id)
    cloak = _cloak(ship)
    if cloak is None:
        return
    first = _others.get(object_id, (None,))[0] != ship.GetObjID()
    _others[object_id] = (ship.GetObjID(), on)
    if first:
        # The host keeps their batteries: ours must not drop their cloak.
        cloak.CLOAK_RESERVE_DRAIN_PER_SECOND = 0.0
    if first and on and not (cloak.IsDisabled() or cloak.IsDestroyed()):
        cloak.InstantCloak()        # it was hidden before we first heard of it
    else:
        _switch(cloak, on)


def _fired(world, event):
    """A shot can arrive ahead of the news that its ship is decloaking."""
    fire = event[1]
    if fire.opcode == msg.STOP_FIRING:
        return
    for object_id, (ship_id, on) in list(_others.items()):
        if on and 0 < fire.weapon - object_id < 0x100:
            _others[object_id] = (ship_id, False)
            cloak = _cloak(world.ships.get(object_id))
            if cloak is not None:
                _switch(cloak, False)


def _ours(event):
    """Our ship and its cloak where `event` is about them, else (None, None)."""
    ship = None if _world is None else _world.player_ship
    about = event.GetDestination()
    if ship is None or about is None or about.GetObjID() != ship.GetObjID():
        return None, None
    return ship, _cloak(ship)


def on_dropped(pObject, pEvent):
    """From wholly cloaked to visible at once: the engine dropped the cloak.
    (An ordered decloak takes seconds, and is seen on the way.) A disabled
    device cannot run a fade in our engine, so that one stays as it is."""
    global _hidden
    ship, cloak = _ours(pEvent)
    if cloak is None or _hidden != ship.GetObjID():
        return
    _hidden = None
    if not (cloak.IsDisabled() or cloak.IsDestroyed() or cloak.IsCloaked()):
        cloak.InstantCloak()
        cloak.StopCloaking()


def tick(world, now, game_time):
    global _own, _hidden
    for object_id, (ship_id, on) in list(_others.items()):
        ship = world.ships.get(object_id)
        if ship is None or ship.GetObjID() != ship_id:
            del _others[object_id]
        else:
            _switch(_cloak(ship), on)
    cloak = _cloak(world.player_ship)
    if cloak is None:
        return
    ship = world.player_ship
    _hidden = ship.GetObjID() if cloak.IsCloaked() else None
    said = (world.own_id, bool(cloak.IsTryingToCloak()))
    if _own is not None and _own[:2] == said and now - _own[2] < SEND_S:
        return
    _own = said + (now,)
    world.client.session.send(cloak_update(said[0], game_time, said[1]),
                              reliable=False)


def stopped():
    global _own, _world, _mission, _hidden
    if _mission is not None:
        import App
        for event, handler in _HANDLERS:
            App.g_kEventManager.RemoveBroadcastHandler(
                getattr(App, event), _mission, handler)
    _own = _world = _mission = _hidden = None
    _others.clear()


def started(world, mission):
    import App
    global _world, _mission
    stopped()
    _world, _mission = world, mission
    for event, handler in _HANDLERS:
        App.g_kEventManager.AddBroadcastPythonFuncHandler(
            getattr(App, event), mission, handler)


EVENTS = {"cloaked": _told, "fire": _fired}

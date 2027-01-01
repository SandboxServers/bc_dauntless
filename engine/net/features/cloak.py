# Written from OpenBC (GPL-3.0-or-later): its cloak and state update docs, its server code
"""Cloaking in a match.

A cloak crosses the wire as one bit of the ship updates: whether the device is
switched on. Original games never send StartCloak (0x0E) or StopCloak (0x0F),
so neither do we. Each side runs the fade itself, with the engine's own cloak,
which also does what a cloak means: a ship trying to cloak cannot fire, and a
cloaked one is hidden from sensors and sight as in single player.
"""

from engine.net import messages as msg
from engine.net.codec import Writer

SEND_S = 1.0                # our bit again, as with each whole position

_own = None                 # (our ship's id, the bit, when) as last sent
_others = {}                # host object id -> (engine ship's id, the bit)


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


def tick(world, now, game_time):
    global _own
    for object_id, (ship_id, on) in list(_others.items()):
        ship = world.ships.get(object_id)
        if ship is None or ship.GetObjID() != ship_id:
            del _others[object_id]
        else:
            _switch(_cloak(ship), on)
    cloak = _cloak(world.player_ship)
    if cloak is None:
        return
    said = (world.own_id, bool(cloak.IsTryingToCloak()))
    if _own is not None and _own[:2] == said and now - _own[2] < SEND_S:
        return
    _own = said + (now,)
    world.client.session.send(cloak_update(said[0], game_time, said[1]),
                              reliable=False)


def stopped():
    global _own
    _own = None
    _others.clear()


def started(world, mission):
    stopped()


EVENTS = {"cloaked": _told, "fire": _fired}

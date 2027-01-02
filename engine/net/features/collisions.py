# Written from OpenBC (GPL-3.0-or-later): its collision docs, server and test bot
"""Our ship's collisions, told to the host, which works out the damage.

The engine finds the contact (engine/appc/collisions.py) and pushes the ships
apart as ever; nothing is hurt here, the ships of a match being unhurtable.
Each client reports for its own ship only:

    [15][class 0x8124][event 0x800050][other object 0][our ship]
    [points u8][point: direction cv3, part of our radius u8][force f32]

The force is twice the reduced mass times the closing speed, as in recorded
games. The engine posts its event where two things close on each other, not
for a slide along one, so a slide is not reported.
"""

import time

from engine.net.codec import Reader, Writer

OPCODE = 0x15
SETTING = 0x16          # [16][bit]: a playing host changed it in its menu
EVENT_CLASS, EVENT_CODE = 0x8124, 0x800050
# A stock client scraping another ship reports about every 0.12 s, and the
# host takes hundreds of hit points for every report that is more than a
# touch: never more often than this about one thing.
AGAIN_S = 0.125

_HANDLER = __name__ + ".on_collision"

_world = None
_mission = None
_last = {}                  # the other thing's object id -> when reported
_clock = time.monotonic


def report(ship_id: int, point, force: float) -> bytes:
    """point: where we were touched, in our ship's own axes (right, forward,
    up), as a part of its radius."""
    from engine.net.messages import _aim
    w = Writer().u8(OPCODE).i32(EVENT_CLASS).i32(EVENT_CODE)
    w.i32(0).i32(ship_id)           # a stock client never names the other
    return _aim(w.u8(1), point).f32(force).bytes()


def _setting(client, m: bytes):
    if client.settings is not None:
        client.settings.collision_damage = Reader(m[1:]).bit()


MESSAGES = {SETTING: _setting}


def started(world, mission):
    import App
    global _world, _mission
    stopped()
    _world, _mission = world, mission
    App.g_kEventManager.AddBroadcastPythonFuncHandler(
        App.ET_OBJECT_COLLISION, mission, _HANDLER)


def stopped():
    global _world, _mission
    if _mission is not None:
        import App
        App.g_kEventManager.RemoveBroadcastHandler(
            App.ET_OBJECT_COLLISION, _mission, _HANDLER)
    _world = _mission = None
    _last.clear()


def on_collision(pObject, pEvent):
    """One of the two events of a contact: ours is the one sent to our ship."""
    world = _world
    if world is None or not world.own_id:
        return
    settings = world.client.settings
    if settings is None or not settings.collision_damage:
        return
    ours, hit = pEvent.GetDestination(), pEvent.GetSource()
    if ours is None or hit is None or not pEvent.GetNumPoints() \
            or ours.GetObjID() != world.player_ship.GetObjID():
        return
    from engine.appc.planet import Planet
    if isinstance(hit, Planet):
        return                      # the host sees to planets and suns itself
    force = _force(ours, hit, pEvent.GetCollisionForce())
    if not force > 0.0:
        return
    now = _clock()
    if now - _last.get(hit.GetObjID(), float("-inf")) < AGAIN_S:
        return
    _last[hit.GetObjID()] = now
    world.client.session.send(report(
        world.own_id, _local(ours, pEvent.GetPoint(0)), force))


def _mass(thing) -> float:
    from engine.appc.collisions import COLLISION_FALLBACK_MASS
    mass = thing.GetMass()
    return mass if mass > 0.0 else COLLISION_FALLBACK_MASS


def _force(ours, hit, impulse: float) -> float:
    """The force the host expects, from the engine's impulse. The engine gets
    that as (1 + bounce) x closing speed / (sum of 1/mass), leaving out a
    thing that cannot move; the original counts both masses."""
    from engine.appc.collisions import COLLISION_RESTITUTION
    mine, its = 1.0 / _mass(ours), 1.0 / _mass(hit)
    engine_sum = sum(share for thing, share in ((ours, mine), (hit, its))
                     if not thing.IsImmobile())
    closing = impulse * engine_sum / (1.0 + COLLISION_RESTITUTION)
    return 2.0 * closing / (mine + its)


def _local(ship, point):
    """A point in the world, seen from the ship, as a part of its radius."""
    at, rotation = ship.GetWorldLocation(), ship.GetWorldRotation()
    d = (point.x - at.x, point.y - at.y, point.z - at.z)
    radius = ship.GetRadius() or 1.0
    return tuple((d[0] * axis.x + d[1] * axis.y + d[2] * axis.z) / radius
                 for axis in (rotation.GetCol(i) for i in range(3)))

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""The tractor beam of a match, as measured in the original's matches.

A beam does two things to the ship it holds. While that ship moves, it brakes
it at MaxDamage / the ship's mass, against its engines. Once it is at rest, it
slides it, its velocity staying zero, to a point 10 units straight out from the
emitter. The ship holding it feels nothing. Each game moves its own player's
ship only; the others' are placed from what they send.

A beam is barred (TractorMatch, tractor_force.h) beyond the emitter's
MaxDamageDistance, with the emitter destroyed, with our main battery all but
empty, and after a ship has been in its way for a while. Arcs are the engine's
own. Pull, push and docking modes were never seen: they are left to the
engine. Single player is not measured and not changed.
"""

import math

from engine.appc import tractor

SLIDE = 0.5115          # x MaxDamage / mass: units a second, at rest
OUT = 10.0              # from the emitter, along its direction
BLOCKED_S = 2.1         # a ship in the way, until the beam drops
CLEAR_S = 0.35          # out of the way, until it takes again
BATTERY_LOW = 875.0     # main battery; it cut out at about 850-900

_world = None
_ways = {}              # (emitter, target) -> [blocked for, clear for, barred]


def started(world, mission):
    import _dauntless_host as _h
    global _world
    stopped()
    _world = world
    _h.combat_tractor_match([])
    tractor.match_step = _step


def stopped():
    global _world
    if _world is not None:
        import _dauntless_host as _h
        _h.combat_tractor_match(None)
        tractor.match_step = None
    _world = None
    _ways.clear()


def _xyz(v):
    return (v.x, v.y, v.z)


def _in_ship(ship, v):
    """A vector in the ship's own axes, as one of the world."""
    axes = [ship.GetWorldRotation().GetCol(i) for i in range(3)]
    return tuple(sum(c * getattr(axis, name) for c, axis in zip(v, axes))
                 for name in "xyz")


def _from_ship(ship, v):
    return tuple(a + b for a, b in
                 zip(_xyz(ship.GetWorldLocation()), _in_ship(ship, v)))


def _off_line(point, start, end):
    """How far a point is from the stretch between two others."""
    along = tuple(b - a for a, b in zip(start, end))
    length = sum(c * c for c in along)
    part = 0.0 if length <= 0.0 else max(0.0, min(1.0, sum(
        (p - a) * c for p, a, c in zip(point, start, along)) / length))
    return math.dist(point, tuple(a + part * c
                                  for a, c in zip(start, along)))


def _in_the_way(ships, holder, target, start):
    end = _xyz(target.GetWorldLocation())
    ends = (holder.GetObjID(), target.GetObjID())
    where = target.GetContainingSet()
    return any(
        other.GetObjID() not in ends
        and other.GetContainingSet() is where
        and _off_line(_xyz(other.GetWorldLocation()), start, end)
        < other.GetRadius()
        for other in ships)


def _barred(ships, holder, emitter, target, dt):
    if emitter.GetCondition() <= 0.0:
        return True
    if holder is _world.player_ship:    # our battery is ours to judge
        power = holder.GetPowerSubsystem()
        if power is not None and power.GetMainBatteryPower() < BATTERY_LOW:
            return True
    if target is None:
        return False
    start = _from_ship(holder, _xyz(emitter.GetPosition()))
    if math.dist(start, _xyz(target.GetWorldLocation())) \
            > emitter.GetMaxDamageDistance():
        return True
    way = _ways.setdefault((emitter.GetObjID(), target.GetObjID()),
                           [0.0, 0.0, False])
    if _in_the_way(ships, holder, target, start):
        way[0], way[1] = way[0] + dt, 0.0
        # A beam already on stays for a while; none is taken through a ship.
        way[2] = way[2] or not emitter.IsFiring() or way[0] >= BLOCKED_S
    else:
        way[0], way[1] = 0.0, way[1] + dt
        way[2] = way[2] and way[1] < CLEAR_S
    return way[2]


def _move(ship, by):
    at = ship.GetTranslate()
    ship.SetTranslateXYZ(at.x + by[0], at.y + by[1], at.z + by[2])
    ship.UpdateNodeOnly()


def _hold(held, holder, emitter, dt):
    import _dauntless_host as _h
    mass = held.GetMass()
    if mass <= 0.0:
        return
    rate = emitter.GetMaxDamage() / mass
    if _h.combat_tractor_brake(_h.handle_of(held), rate * dt, dt):
        return                          # still moving: no slide yet
    out = _xyz(emitter.GetDirection())
    goal = _from_ship(holder, tuple(
        p + OUT * f for p, f in zip(_xyz(emitter.GetPosition()), out)))
    to_go = tuple(g - a for g, a in zip(goal, _xyz(held.GetWorldLocation())))
    far = math.sqrt(sum(c * c for c in to_go))
    if far > 0.0:
        part = min(1.0, SLIDE * rate * dt / far)
        _move(held, tuple(c * part for c in to_go))


def _step(dt):
    """The motion stage's tractor step while the match is on."""
    import _dauntless_host as _h
    from engine.appc import native_combat
    ours = _world.player_ship
    ships = [ours, *_world.ships.values()]
    barred, beams = [], []
    for holder in ships:
        system = holder.GetTractorBeamSystem()
        if system is None:
            continue
        target = system.GetTarget() or holder.GetTarget()
        on = None
        for i in range(system.GetNumChildSubsystems()):
            emitter = system.GetChildSubsystem(i)
            if _barred(ships, holder, emitter, target, dt):
                barred.append(_h.handle_of(emitter))
            elif on is None and emitter.IsFiring():
                on = emitter
        if on is not None and target is not None:
            beams.append((holder, system, on, target))
    _h.combat_tractor_match(barred)
    for holder, system, emitter, target in beams:
        if system.GetMode() not in (system.TBS_HOLD, system.TBS_TOW):
            native_combat.tractor_force_step([_h.handle_of(holder)], dt)
        elif target.GetObjID() == ours.GetObjID() and holder is not ours:
            _hold(ours, holder, emitter, dt)

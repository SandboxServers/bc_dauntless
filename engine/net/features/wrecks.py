# Written from OpenBC (GPL-3.0-or-later): its ship death docs and recorded games
"""A destroyed ship's hull moves on as the host tells, and goes when the host says its burning is over, at the
end of a round at the latest, and before its captain's next ship arrives.

Single player keeps dead hulls as scenery (engine.appc.ship_death); in a match
they are gone, or the next ship of that name could not have it. Our own hull
is the game's to remove, when it makes our next ship.
"""


def _take(pShip):
    """One wreck out of the world, its locks and its death sequence with it."""
    from engine.appc import ship_death
    if pShip.IsDead():
        ship_death._remove(pShip)
    else:
        ship_death.retire(pShip)        # still burning here
    ship_death.forget(pShip)


def _clear(world, event=None, name=None):
    """Remove the wrecks, or only those called `name`."""
    kept = []
    for wreck in getattr(world, "wrecks", []):
        if name is None or wreck[0].GetName() == name:
            _take(wreck[0])
        else:
            kept.append(wreck)
    world.wrecks = kept


def _exploding(world, event):
    # Asked before the world drops the ship from those the host tells of.
    pShip = world.ships.get(event[1])
    if pShip is not None:       # [ship, seconds, when it goes, host's id]
        world.wrecks = getattr(world, "wrecks", []) \
            + [[pShip, event[2], None, event[1]]]


def _moved(world, event):
    """Its captain goes on saying where it is, and how it turns, while it
    burns."""
    for wreck in getattr(world, "wrecks", []):
        if wreck[3] == event[1].object_id:
            world._place(wreck[0], event[1])


def _ship(world, event):
    if event[1].object_id != world.own_id:
        _clear(world, name=event[1].name)


def watch(world, now):
    for wreck in list(getattr(world, "wrecks", [])):
        pShip, seconds, until = wreck[:3]
        if until is None:
            wreck[2] = now + seconds
        elif now >= until:
            world.wrecks.remove(wreck)
            _take(pShip)


EVENTS = {"exploding": _exploding, "moved": _moved, "ship": _ship,
          "match over": _clear, "restart": _clear}

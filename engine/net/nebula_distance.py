# Written from OpenBC (GPL-3.0-or-later): its server's sensor distance in nebulae
"""How far a ship is from another to the original game's sensors.

A nebula adds (its sensor density - 1) times the part of the way it counts to
the true distance, and a sensor range is held against the result. The count has
a fault of the original's: where the way goes through a ball, the second figure
is measured from the far end, so the part can be less than nothing. A ship in a
nebula is so lost at about half range, while one watching from inside it may
see much farther.
"""

import math

import App


def _crossing(start, end, centre, radius):
    """Where the way goes in and out of a ball, as parts of it; None if its
    line misses."""
    way = [b - a for a, b in zip(start, end)]
    off = [a - c for a, c in zip(start, centre)]
    a = sum(v * v for v in way)
    c = sum(v * v for v in off) - radius * radius
    if a <= 0.0:
        return None
    half = sum(o * w for o, w in zip(off, way))
    root = half * half - a * c
    if root < 0.0:
        return None
    root = math.sqrt(root)
    return (-half - root) / a, (-half + root) / a


def _counted(spheres, start, end, length) -> float:
    """The parts of the way that a nebula's spheres count, added up."""
    parts = []
    for x, y, z, radius in spheres:
        centre = (x, y, z)
        crossing = _crossing(start, end, centre, radius)
        enters = crossing is not None and 0.0 <= crossing[0] <= 1.0
        leaves = crossing is not None and 0.0 <= crossing[1] <= 1.0
        from_start = math.dist(start, centre)
        from_end = math.dist(end, centre)
        if enters and leaves:
            parts.append([crossing[0], 1.0 - crossing[1]])
        elif enters or leaves:
            at = crossing[0] if enters else crossing[1]
            parts.append([0.0, at] if from_start < from_end else [at, 1.0])
        elif from_start < radius and from_end < radius:
            parts.append([0.0, 1.0])
            break
    total, i = 0.0, 0
    while i < len(parts):
        one, k = parts[i], i + 1
        while k < len(parts):       # joined in this order of the cases
            other = parts[k]
            if other[0] <= one[0] and other[1] >= one[1]:
                one[:] = other
            elif one[0] <= other[0] and one[1] >= other[1]:
                pass
            elif other[0] <= one[1]:
                one[1] = other[1]
            elif other[1] >= one[0]:
                one[0] = other[0]
            else:
                k += 1
                continue
            del parts[k]
        total += (one[1] - one[0]) * length
        i += 1
    return total


def seen(start, end, nebulae) -> float:
    """The distance from start to end; nebulae: (spheres, sensor density)."""
    length = math.dist(start, end)
    return length + sum((density - 1.0) * _counted(spheres, start, end, length)
                        for spheres, density in nebulae if density != 1.0)


def nebulae_of(pSet) -> list:
    found = (App.MetaNebula_Cast(o)
             for o in pSet.GetClassObjectList(App.CT_NEBULA))
    return [n for n in found if n is not None]


def between(watcher, target):
    """The sensors' distance between two ships of a set, where a nebula makes
    it another than the true one; else None."""
    pSet = watcher.GetContainingSet()
    if pSet is None:
        return None
    nebulae = nebulae_of(pSet)
    if not nebulae:
        return None
    a, b = watcher.GetWorldLocation(), target.GetWorldLocation()
    start, end = (a.x, a.y, a.z), (b.x, b.y, b.z)
    bent = seen(start, end, [([tuple(s) for s in n.GetNebulaSpheres()],
                              n.GetSensorDensity()) for n in nebulae])
    return None if abs(bent - math.dist(start, end)) < 1e-6 else bent


def inside(ship) -> bool:
    pSet = ship.GetContainingSet()
    return pSet is not None and any(n.IsObjectInNebula(ship)
                                    for n in nebulae_of(pSet))

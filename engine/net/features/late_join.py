# Written from OpenBC (GPL-3.0-or-later): its protocol docs, server code and recorded games
"""What a host tells only a player who joins a match already going: the
torpedoes and bolts in flight, and the holes already in the hulls."""
import math

from engine.net import messages as msg
from engine.net.codec import CodecError, Reader

TORPEDO_CLASS = 0x8009
DAMAGE_VOLUME = 0x29
_UNITS = 100.0                  # a hole is told in model units


def _torpedo(client, m: bytes):
    """[02][seat][0x8009][id][kind][position 3f][rotation 4f][heading 3]
    [speed f][len][name][len][system][shooter][target][number][homing s]
    [point aimed at 3][its distance, as a part of the target's radius]"""
    r = Reader(m[1:])
    r.u8()
    if r.i32() != TORPEDO_CLASS:
        return False            # a ship: the client reads it
    r.i32()
    kind = r.u8()
    position = (r.f32(), r.f32(), r.f32())
    for _ in range(4):
        r.f32()
    heading = r.cv3()
    speed = r.f32()
    r.raw(r.u8())
    r.raw(r.u8())
    shooter, target = r.i32(), r.i32()
    r.u8()
    r.u8()
    aim = r.cv3()
    far = r.u8() / 255.0
    if not all(math.isfinite(v) for v in position + (speed,)):
        raise CodecError("a torpedo with a number that is none")
    length = math.sqrt(sum(c * c for c in heading)) or 1.0
    velocity = tuple(c / length * speed for c in heading)
    client.events.append(("torpedo", kind, position, velocity, shooter, target,
                          tuple(c * far for c in aim)))


def _hole(client, m: bytes):
    """[29][ship][point cv4][radius cf16][strength cf16]"""
    r = Reader(m[1:])
    ship = r.i32()
    point = r.cv4()
    client.events.append(("hole", ship, point, r.cf16(), r.cf16()))


MESSAGES = {msg.CREATE: _torpedo, DAMAGE_VOLUME: _hole}


def _fly(world, event):
    """A torpedo already under way: the type's own script makes it, then it is
    put where the host has it."""
    import App
    import _dauntless_host as host
    from engine.appc import projectiles
    from Multiplayer import SpeciesToTorp

    _, kind, position, velocity, shooter, target, aim = event
    script = SpeciesToTorp.GetScriptFromSpecies(kind) if 0 < kind else None
    if script is None:
        return
    torpedo = projectiles.Torpedo()
    torpedo.SetTranslateXYZ(*position)
    module = __import__("Tactical.Projectiles." + script, fromlist=[script])
    module.Create(torpedo)
    torpedo.SetVelocity(App.TGPoint3(*velocity))
    members = {}
    if world._ship(shooter) is not None:
        members["_source_ship"] = world._ship(shooter)
    aimed_at = world._ship(target)
    if aimed_at is not None:
        members["_target_ship"] = aimed_at
        radius = aimed_at.GetRadius()
        torpedo.SetTargetOffset(App.TGPoint3(*(c * radius for c in aim)))
    if members:
        host.torpedo_set_members(torpedo, **members)
    projectiles.register(torpedo, world.set)


def _pierce(world, event):
    _, object_id, point, radius, strength = event
    ship = world._ship(object_id)
    if ship is not None:
        ship.AddObjectDamageVolume(*(c / _UNITS for c in point),
                                   radius / _UNITS, strength)


EVENTS = {"torpedo": _fly, "hole": _pierce}

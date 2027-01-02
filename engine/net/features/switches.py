# Written from OpenBC (GPL-3.0-or-later): its event message and power docs, its server code
"""Systems switched on and off in a match, told to the host; and what the
others have set, put on their ships.

The alert level takes the shields and beams down and up again, and a power
slider at nothing switches a system off. The host takes a new ship to have
everything on, and goes on letting a lowered shield absorb until it is told:

    [0A][class 0x104][event 0x8000DD][source 0][system][on u8]

The system is named by our ship's id plus its part number. Recorded original
clients say nothing of the torpedo system at an alert level, so neither do we.
A cloak is told by the ship updates (cloak.py).

Another player's choice of torpedo is passed on by the host:

    [1B][class][event][tube system][tube system][place in its ammunition u8]
"""

from engine.net import health, ship_state, weapons
from engine.net.codec import Reader, Writer

OPCODE = 0x0A
TORPEDO_TYPE = 0x1B
EVENT_CLASS, EVENT_CODE = 0x104, 0x8000DD

_NEVER_TOLD = ("hull", "power", "torpedo", "cloak")

_ship_id = None             # the ship the rest is about
_systems = ()               # (name, part number) of those that can be told
_told = {}                  # name -> on, as the host has it


def switch(system_id: int, on: bool) -> bytes:
    return Writer().u8(OPCODE).i32(EVENT_CLASS).i32(EVENT_CODE).i32(0) \
        .i32(system_id).u8(int(on)).bytes()


def _torpedo_type(client, m: bytes):
    r = Reader(m[9:])
    r.i32()
    client.events.append(("torpedo type", r.i32(), r.u8()))


def _part(ship, number):
    """The subsystem of a ship with that part number, or None."""
    for name, n in weapons.part_numbers(ship).items():
        if n == number:
            return health.subsystems(ship).get(name)
    return None


def _named(world, system_id):
    """Another's (ship, subsystem) that a wire id names, or None."""
    for object_id, ship in world.ships.items():
        if 0 < system_id - object_id < 0x100:
            part = _part(ship, system_id - object_id)
            return None if part is None else (ship, part)
    return None


def _load(world, event):
    """Their tubes are reloaded at once: when to shoot is their own say."""
    _, system_id, slot = event
    found = _named(world, system_id)
    if found is not None and hasattr(found[1], "SetAmmoType"):
        found[1].SetAmmoType(slot, 0)


MESSAGES = {TORPEDO_TYPE: _torpedo_type}
EVENTS = {"torpedo type": _load}


def watch(world, now):
    """Before the tick's shots, so that beams are on at the host when they
    start."""
    global _ship_id, _systems
    if not world.own_id or world._back_at is not None:
        return
    ship = world.player_ship
    if _ship_id != world.own_id:
        _ship_id = world.own_id
        numbers = weapons.part_numbers(ship)
        _systems = tuple(
            (name, numbers[name]) for kind, name, _ in ship_state.shape(ship)
            if kind not in _NEVER_TOLD and name in numbers)
        _told.clear()
    have = health.subsystems(ship)
    for name, number in _systems:
        system = have.get(name)
        if system is None or not hasattr(system, "IsOn"):
            continue
        on = bool(system.IsOn())
        if _told.get(name, True) != on:
            _told[name] = on
            world.client.session.send(switch(_ship_id + number, on))


def stopped():
    global _ship_id, _systems
    _ship_id, _systems = None, ()
    _told.clear()


def started(world, mission):
    stopped()

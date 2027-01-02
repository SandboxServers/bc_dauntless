# Written from OpenBC (GPL-3.0-or-later): its event message and power docs, its server code
"""Systems switched on and off in a match, told to the host.

The alert level takes the shields and beams down and up again, and a power
slider at nothing switches a system off. The host takes a new ship to have
everything on, and goes on letting a lowered shield absorb until it is told:

    [0A][class 0x104][event 0x8000DD][source 0][system][on u8]

The system is named by our ship's id plus its part number. Recorded original
clients say nothing of the torpedo system at an alert level, so neither do we.
A cloak is told by the ship updates (cloak.py).
"""

from engine.net import health, ship_state, weapons
from engine.net.codec import Writer

OPCODE = 0x0A
EVENT_CLASS, EVENT_CODE = 0x104, 0x8000DD

_NEVER_TOLD = ("hull", "power", "torpedo", "cloak")

_ship_id = None             # the ship the rest is about
_systems = ()               # (name, part number) of those that can be told
_told = {}                  # name -> on, as the host has it


def switch(system_id: int, on: bool) -> bytes:
    return Writer().u8(OPCODE).i32(EVENT_CLASS).i32(EVENT_CODE).i32(0) \
        .i32(system_id).u8(int(on)).bytes()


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

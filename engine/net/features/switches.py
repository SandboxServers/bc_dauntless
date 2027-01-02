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

The host passes the others' switches on in the same form, and says some to one
player alone, about that player's own ship. They are kept on the client, as
they may come before the match is shown, and put on the ship again where the
engine would turn its systems on.

What was set before we saw a ship is in its create message (made).

Another player's choices of torpedo and phaser level are passed on too:

    [12][class][event][0][phaser system][0 low, 1 medium, 2 high]
    [1B][class][event][tube system][tube system][place in its ammunition u8]
"""

from engine.net import health, ship_state, weapons
from engine.net.codec import CodecError, Reader, Writer
from engine.net.messages import CREATE, CREATE_PLAYER, parse_create

OPCODE = 0x0A
PHASER_LEVEL, TORPEDO_TYPE = 0x12, 0x1B
EVENT_CLASS, EVENT_CODE = 0x104, 0x8000DD

_NEVER_TOLD = ("hull", "power", "torpedo", "cloak")

_ship_id = None             # the ship the rest is about
_systems = ()               # (name, part number) of those that can be told
_told = {}                  # name -> on, as the host has it
_shown = set()              # the others' engine ships that have had theirs put


def switch(system_id: int, on: bool) -> bytes:
    return Writer().u8(OPCODE).i32(EVENT_CLASS).i32(EVENT_CODE).i32(0) \
        .i32(system_id).u8(int(on)).bytes()


def _torpedo_type(client, m: bytes):
    r = Reader(m[9:])
    r.i32()
    client.events.append(("torpedo type", r.i32(), r.u8()))


def _switched(client) -> dict:
    """system id -> on, as the host has said."""
    out = getattr(client, "switched", None)
    if out is None:
        out = client.switched = {}
    return out


def _switch(client, m: bytes):
    r = Reader(m[13:])
    system_id, on = r.i32(), bool(r.u8())
    _switched(client)[system_id] = on
    client.events.append(("switch", system_id, on))


def _new_ship(client, m: bytes):
    """A ship made anew has everything on, whatever had its number before."""
    try:
        ship = parse_create(m)
    except CodecError:
        ship = None                 # the client's to judge
    if ship is not None:
        for system_id in list(_switched(client)):
            if 0 < system_id - ship.object_id < 0x100:
                del _switched(client)[system_id]
    return False                    # the client reads it


def made(world, object_id, ship, block):
    """What a ship's create message says is set on it. One who joins late, or
    is given a ship again, hears of it nowhere else."""
    try:
        states = ship_state.read_systems(ship_state.shape(ship), block)
    except CodecError:
        return                      # another install's ship: as it was made
    numbers = weapons.part_numbers(ship)
    have = health.subsystems(ship)
    for kind, name, on, setting in states:
        system = have.get(name)
        if system is None:
            continue
        if kind == "phaser" and setting <= 2:
            system.SetPowerLevel(setting)
        elif kind == "torpedo" and setting < system.GetNumAmmoTypes():
            system.SetAmmoType(setting, 0)
        if not on and kind not in _NEVER_TOLD and name in numbers:
            # A switch told since the create has the last word.
            if not _switched(world.client).setdefault(
                    object_id + numbers[name], False):
                _turn(system, False)


def _turn(system, on):
    if hasattr(system, "TurnOn"):
        system.TurnOn() if on else system.TurnOff()


def put(world, system_id, on):
    """The host's word on a switch, on the ship it names."""
    number = system_id - world.own_id
    if world.own_id and 0 < number < 0x100 and world._back_at is None:
        part = _part(world.player_ship, number)
        if part is not None:
            _told[part.GetName()] = on      # its own word: not told back
            _turn(part, on)
        return
    found = _named(world, system_id)
    if found is not None:
        _turn(found[1], on)


def again(world, ship):
    """Put another's switched-off systems off again: for a ship just made, and
    after an alert level has turned everything on."""
    for object_id, other in world.ships.items():
        if other is ship:
            for system_id, on in _switched(world.client).items():
                if 0 < system_id - object_id < 0x100 and not on:
                    put(world, system_id, on)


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


def _phaser_level(client, m: bytes):
    r = Reader(m[13:])
    client.events.append(("phaser level", r.i32(), r.u8()))


def _set_level(world, event):
    _, system_id, level = event
    found = _named(world, system_id)
    if found is not None and hasattr(found[1], "SetPowerLevel"):
        found[1].SetPowerLevel(level)


MESSAGES = {OPCODE: _switch, TORPEDO_TYPE: _torpedo_type,
            PHASER_LEVEL: _phaser_level,
            CREATE: _new_ship, CREATE_PLAYER: _new_ship}
EVENTS = {"torpedo type": _load, "phaser level": _set_level,
          "switch": lambda world, event: put(world, event[1], event[2])}


def watch(world, now):
    """Before the tick's shots, so that beams are on at the host when they
    start."""
    global _ship_id, _systems
    for ship in getattr(world, "ships", {}).values():
        if ship.GetObjID() not in _shown:
            _shown.add(ship.GetObjID())
            again(world, ship)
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
    _shown.clear()


def started(world, mission):
    stopped()

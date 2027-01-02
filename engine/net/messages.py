# Written from OpenBC (GPL-3.0-or-later): its protocol docs and game event code
"""The game messages a client reads and writes, as far as this client goes.

The first byte of a message is its opcode. Layouts: each function's docstring.
"""

import math
from dataclasses import dataclass

from engine.net.codec import CodecError, Reader, Writer

CHAT, TEAM_CHAT = 0x2C, 0x2D
SETTINGS, GAME_INIT = 0x00, 0x01
CREATE, CREATE_PLAYER = 0x02, 0x03
DELETE_OBJECT, PLAYER_LEFT = 0x14, 0x18
STATE_UPDATE = 0x1C
START_FIRING, STOP_FIRING, TORPEDO, PULSE = 0x07, 0x08, 0x19, 0x1A
PYTHON_EVENT = 0x06
FILE_CHECK, VERSION_REFUSED, FILE_REFUSED = 0x20, 0x23, 0x22
READY = 0x2A
MATCH_SETTINGS, SCORE_CHANGE, SCORE, END_GAME, RESTART = 0x35, 0x36, 0x37, 0x38, 0x39

# System numbers in a 0x35 that are no map: the single-player systems, and the
# two with stations.
SINGLE_SYSTEMS, STATION_SYSTEMS = 0, 250
NOT_MAPS = (SINGLE_SYSTEMS, STATION_SYSTEMS)
TEAM = 0x41

SHIP_CLASS = 0x8008

# State update flags; CLOAK is written before HEALTH.
F_POSITION, F_OFFSET, F_FORWARD, F_UP, F_SPEED = 0x01, 0x02, 0x04, 0x08, 0x10
F_HEALTH = 0x20
F_HEALTH, F_CLOAK, F_POWER = 0x20, 0x40, 0x80

# Our third byte of "ready": a server may read it; openbc-server knows only 'B'
# (a test bot) and ignores any other.
CLIENT_MARK = b"D"


@dataclass
class Settings:
    game_time: float
    collision_damage: bool
    seat: int                   # from 0, as sent
    map_name: str
    new_name: str = ""


def parse_settings(m: bytes) -> Settings:
    """[00][time f32][collisions bit][slow bit][seat-1][len u16][map][renamed
    bit]([len i32][name utf-16])"""
    r = Reader(m)
    r.u8()
    game_time = r.f32()
    collisions = r.bit()
    r.bit()
    seat = r.u8()
    map_name = r.raw(r.u16()).decode("latin-1")
    out = Settings(game_time, collisions, seat, map_name)
    if r.bit():
        out.new_name = r.raw(2 * r.i32()).decode("utf-16-le")
    return out


def ready() -> bytes:
    """[2A][bit: on a modem]"""
    return bytes([READY, 0x20]) + CLIENT_MARK


SEAT_IDS = 0x40000          # the ids of one seat's ships and objects


def first_ship_id(seat: int) -> int:
    return 0x3FFFFFFF + seat * SEAT_IDS


def chat(player: int, text: str, team: bool = False) -> bytes:
    """[2C][player i32][len u16][text]"""
    data = text.encode("latin-1", "replace")
    return Writer().u8(TEAM_CHAT if team else CHAT).i32(player) \
        .u16(len(data)).raw(data).bytes()


def parse_chat(m: bytes):
    r = Reader(m)
    r.u8()
    player = r.i32()
    return player, r.raw(r.u16()).decode("latin-1")


def quaternion(forward, up):
    """(w, x, y, z) of the matrix whose columns are right, forward, up."""
    fx, fy, fz = forward
    ux, uy, uz = up
    rx, ry, rz = fy * uz - fz * uy, fz * ux - fx * uz, fx * uy - fy * ux
    m = ((rx, fx, ux), (ry, fy, uy), (rz, fz, uz))
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        return (s / 4, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s,
                (m[1][0] - m[0][1]) / s)
    i = max(range(3), key=lambda k: m[k][k])
    j, k = (i + 1) % 3, (i + 2) % 3
    s = math.sqrt(1.0 + m[i][i] - m[j][j] - m[k][k]) * 2
    q = [(m[k][j] - m[j][k]) / s, 0.0, 0.0, 0.0]
    q[1 + i] = s / 4
    q[1 + j] = (m[j][i] + m[i][j]) / s
    q[1 + k] = (m[k][i] + m[i][k]) / s
    return tuple(q)


def axes(q):
    """(forward, up) of a quaternion: columns 1 and 2 of its matrix."""
    w, x, y, z = q
    forward = (2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x))
    up = (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y))
    return forward, up


@dataclass
class ShipCreate:
    object_id: int
    species: int
    position: tuple
    rotation: tuple             # (w, x, y, z)
    speed: float
    name: str
    system: str
    seat: int = 0
    player: int = None          # None: nobody's (the starbase)
    systems: bytes = b""        # the systems block, as it came


def parse_create(m: bytes):
    """A ship, or None for another kind of object (a torpedo).
    [03][seat][player] or [02][seat], then [0x8008][id][species][pos 3f]
    [quat 4f][heading 3][speed f][len][name][len][system][systems]"""
    r = Reader(m)
    opcode = r.u8()
    seat = r.u8()
    player = r.u8() if opcode == CREATE_PLAYER else None
    if r.i32() != SHIP_CLASS:
        return None
    object_id = r.i32()
    species = r.u8()
    position = (r.f32(), r.f32(), r.f32())
    rotation = (r.f32(), r.f32(), r.f32(), r.f32())
    r.raw(3)
    speed = r.f32()
    name = r.raw(r.u8()).decode("latin-1")
    system = r.raw(r.u8()).decode("latin-1")
    if not all(math.isfinite(v) for v in position + rotation + (speed,)):
        raise CodecError("a ship with a number that is none")
    return ShipCreate(object_id, species, position, rotation, speed, name,
                      system, seat, player, r.raw(r.left()))


def create_ship(ship: ShipCreate) -> bytes:
    w = Writer().u8(CREATE_PLAYER).u8(ship.seat).u8(ship.player or 0)
    w.i32(SHIP_CLASS).i32(ship.object_id).u8(ship.species)
    for v in ship.position + ship.rotation:
        w.f32(v)
    w.raw(b"\0\0\0").f32(ship.speed)
    for text in (ship.name, ship.system):
        data = text.encode("latin-1", "replace")[:255]
        w.u8(len(data)).raw(data)
    return w.raw(ship.systems).bytes()


@dataclass
class StateUpdate:
    object_id: int
    game_time: float
    position: tuple = None      # whole
    offset: tuple = None        # from the last whole position
    forward: tuple = None
    up: tuple = None
    speed: float = None
    cloaked: bool = None
    health: Reader = None       # at the health block, for parse_health


def parse_state(m: bytes) -> StateUpdate:
    """[1C][id][time][flags] then the fields the flags name."""
    r = Reader(m)
    r.u8()
    out = StateUpdate(r.i32(), r.f32())
    flags = r.u8()
    if flags & F_POSITION:
        out.position = (r.f32(), r.f32(), r.f32())
        if r.bit():
            r.u16()
    if flags & F_OFFSET:
        out.offset = r.cv4()
    if flags & F_FORWARD:
        out.forward = r.cv3()
    if flags & F_UP:
        out.up = r.cv3()
    if flags & F_SPEED:
        out.speed = r.cf16()
    if flags & F_CLOAK:
        out.cloaked = r.bit()
    if flags & F_HEALTH:
        out.health = r
    return out


def state(object_id: int, game_time: float, forward, up, speed: float,
          position=None, offset=None, power=()) -> bytes:
    """A client's own movement: a whole position, or an offset from the last.
    power: up to three (system's place, setting byte) pairs of sliders that
    moved; they are written last, to the end of the message."""
    flags = F_FORWARD | F_UP | F_SPEED | (F_POWER if power else 0)
    flags |= F_POSITION if position is not None else F_OFFSET
    w = Writer().u8(STATE_UPDATE).i32(object_id).f32(game_time).u8(flags)
    if position is not None:
        for v in position:
            w.f32(v)
        w.bit(False)            # no ship-data checksum follows
    else:
        w.cv4(*offset)
    w.cv3(*forward).cv3(*up).cf16(speed)
    for place, setting in power:
        w.u8(place).u8(setting)
    return w.bytes()


#: The event class of a one-byte setting, and the two events.
_ONE_BYTE_EVENT, _PHASER_LEVEL_EVENT = 0x105, 0x008000E0
_TORPEDO_TYPE_EVENT = 0x008000FE


def phaser_level(system_id: int, level: int) -> bytes:
    """[12][class][event][0][phaser system][0 low, 1 medium, 2 high]"""
    return (Writer().u8(0x12).i32(_ONE_BYTE_EVENT).i32(_PHASER_LEVEL_EVENT)
            .i32(0).i32(system_id).u8(level).bytes())


def torpedo_type(system_id: int, slot: int) -> bytes:
    """[1B][class][event][tube system][tube system][place in its ammunition]"""
    return (Writer().u8(0x1B).i32(_ONE_BYTE_EVENT).i32(_TORPEDO_TYPE_EVENT)
            .i32(system_id).i32(system_id).u8(slot).bytes())


def target_changed(ship_id: int, previous_id: int) -> bytes:
    """[0D][class 0x10C][event 0x800058][source 0][our ship][the target
    before, 0 none]. The new target is not said."""
    return (Writer().u8(0x0D).i32(0x10C).i32(0x800058).i32(0).i32(ship_id)
            .i32(previous_id).bytes())


def _aim(w: Writer, point):
    """A point on a ship: direction from its centre and distance as a part of
    its radius, in four bytes."""
    x, y, z = point
    far = math.sqrt(x * x + y * y + z * z)
    return w.cv3(x, y, z).u8(min(255, int(far * 255)))


def _read_aim(r: Reader):
    x, y, z = r.cv3()
    far = r.u8() / 255.0
    return (x * far, y * far, z * far)


@dataclass
class Fire:
    """One weapon message. weapon: a system (held) or a tube/cannon (a shot)."""
    opcode: int
    weapon: int
    target: int = 0             # 0: none
    aim: tuple = (0.0, 0.0, 0.0)
    direction: tuple = None


def start_firing(system_id: int, target_id: int, aim=(0.0, 0.0, 0.0)) -> bytes:
    """[07][class 0x8128][event 0x8000D8][source 0][system][target][aim]"""
    w = Writer().u8(START_FIRING).i32(0x8128).i32(0x8000D8).i32(0)
    return _aim(w.i32(system_id).i32(target_id), aim).bytes()


def stop_firing(system_id: int) -> bytes:
    """[08][class 0x101][event 0x8000DA][source 0][system]"""
    return Writer().u8(STOP_FIRING).i32(0x101).i32(0x8000DA).i32(0) \
        .i32(system_id).bytes()


def torpedo(tube_id: int, player: int, direction, target_id: int = 0,
            aim=(0.0, 0.0, 0.0)) -> bytes:
    """[19][tube][player][flags][direction] and, unless flags & 4, [target][aim]"""
    w = Writer().u8(TORPEDO).i32(tube_id).u8(player)
    w.u8(0x01 if target_id else 0x05).cv3(*direction)
    if target_id:
        _aim(w.i32(target_id), aim)
    return w.bytes()


def pulse(weapon_id: int, player: int, direction, target_id: int = 0) -> bytes:
    """[1A][weapon][player][direction][flags: 1 sound, 2 target]([target])"""
    w = Writer().u8(PULSE).i32(weapon_id).u8(player).cv3(*direction)
    w.u8(0x03 if target_id else 0x01)
    if target_id:
        w.i32(target_id)
    return w.bytes()


def parse_fire(m: bytes) -> Fire:
    r = Reader(m)
    opcode = r.u8()
    if opcode in (START_FIRING, STOP_FIRING):
        r.raw(12)
        out = Fire(opcode, r.i32())
        if opcode == START_FIRING:
            out.target, out.aim = r.i32(), _read_aim(r)
        return out
    out = Fire(opcode, r.i32())
    r.u8()
    if opcode == TORPEDO:
        flags = r.u8()
        out.direction = r.cv3()
        if not flags & 0x04:
            out.target, out.aim = r.i32(), _read_aim(r)
    else:
        out.direction = r.cv3()
        if r.u8() & 0x02:
            out.target = r.i32()
    return out


@dataclass
class Health:
    """One system's state, as the host tells it. Shares are 0.0 to 1.0."""
    index: int                  # its place in the ship's system list
    condition: float
    children: list
    power: float = None         # asked for; only told of others' ships
    batteries: tuple = None     # (main, backup)
    shields: tuple = None       # front, rear, top, bottom, left, right


def parse_health(r: Reader, shape) -> list:
    """[first index u8] then systems in list order, round, until the end.
    shape: [(kind, name, [child names])] of the ship the update is of."""
    index = r.u8()
    if index >= len(shape):
        raise CodecError("health of a system this ship has not")
    out = []
    while r.left():
        kind, _, children = shape[index]
        one = Health(index, r.u8() / 255.0, [r.u8() / 255.0 for _ in children])
        if kind == "power":
            one.batteries = (r.u8() / 255.0, r.u8() / 255.0)
        elif kind != "hull":
            if r.bit():
                one.power = r.u8() / 100.0
            if kind == "shield":
                one.shields = tuple(r.u8() / 255.0 for _ in range(6))
        out.append(one)
        index = (index + 1) % len(shape)
    return out


def parse_exploding(m: bytes):
    """[06][class 0x8129][event 0x4E][source][ship][killer][seconds f32]:
    (ship id, seconds it burns), or None for another event."""
    r = Reader(m)
    r.u8()
    if r.i32() != 0x8129 or r.i32() != 0x0080004E:
        return None
    r.i32()
    ship_id = r.i32()
    r.i32()
    return ship_id, r.f32()

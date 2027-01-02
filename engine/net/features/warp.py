# Written from OpenBC (GPL-3.0-or-later): its protocol docs, server code and recordings
"""Warp in a match.

Our own ship: the engine flies the warp as it does anywhere (tunnel or dash).
Once the ship has left at warp the host is told where to and for how long
(0x10), also where that is the region we are in, as the original's game does.
Any other change of region is told the same way, with no time, so the host's
idea of where we are cannot stay wrong.

The others: a ship that warps is seen to fly off for a few seconds, as its
updates tell, and is then out of sight until 0x1F (the host's, when the warp is
over) puts it in its region. A ship is kept in the engine's set of the region
it is in, so one somewhere else is not shown and cannot be targeted.

Where a warp comes out is the warper's game's to draw, as the original's does
in a match (WarpSequence.py): each coordinate within 100 of the middle, drawn
again until the place is empty, whatever the region's own arrival point says.
A sun counts with its glow, as on the warp line.

A planet or a sun in the way: the original's helm looks 4000 units along the
warp line and turns away before it warps, and from inside a sun's glow it does
not warp at all (AI/PlainAI/Warp.py; recorded games). The same here: another
line, or no warp.

Ships, a station and asteroids among them, and nebulae are in the way too, as
the original's helm counts them (MissionLib.GrabWarpObstaclesFromSet). One
whose sphere we are already inside (a starbase's reaches past where ships
arrive) counts only if the line meets its model.

A station has the original's size here, for the line and for where a warp comes
out. The engine takes the corners of the box around the model (296 for
Starbase 12, not 181): no place about it then counts as empty, and a ship came
out wherever the last try fell, in the hull too.

0x10: [10][class 0x812A][event 0x8000EC][source 0][ship][len u8]
      [region module][x f32][y f32][z f32][warp time f32]
0x1F: [1F][ship][len i32][region name, its end counted][00]
"""

import contextlib
import logging
import math
import random

from engine.net import messages as msg
from engine.net.features import docking, host_file, maps
from engine.net.codec import CodecError, Reader, Writer

START_WARP, ENTER_SET = 0x10, 0x1F

# The warp time the original's game tells for a warp (recorded games).
WARP_TIME_S = 5.0
# The host lets a ship out of warp this long after the warp time it was told
# (openbc-server, as measured of the original's).
HOST_BESIDES_S = 3.55
# For a dash, which the original has none of. Late is harmless (our positions
# place us); early would have the host put us in the region before we are there.
LATE_S = 1.0
DASH_FLIGHT_S = 10.0        # the engine's in-system flight, about

LOOK_AHEAD = 4000.0         # how far the helm looks along the line (Warp.py)

# How long another's ship stays in view after its warp begins. The original's
# warper says so at the button, stands about a second, then streaks about 1000
# units, and its watchers see all of it (3 to 4 s in recorded games).
DEPART_S = 3.5

ELSEWHERE = "NetWarp"       # our set for ships between places
TRANSIT = "warp"            # the engine's set for our own ship in the tunnel
# The maps of several regions, by the game's system script.
REGIONS = {"Albirea": ("Albirea1", "Albirea2", "Albirea3"),
           "Poseidon": ("Poseidon1", "Poseidon2")}
ARRIVAL = "Player Start"
EXIT_RANGE = 100            # units either side of the middle
# The original draws until the place is empty; by Multi7's sun one in 30 is,
# for a large ship. Then take what we have.
EXIT_TRIES = 5000
# The original's size of a station (openbc-server's ship data, off the game).
STATION_SIZES = {"ships.FedStarbase": 181.0623}

# A host with the single-player systems numbers its map's system 0 to players
# who kept its file, which then loads these: (folder, menu module, first region).
SINGLE = tuple(
    ("DryDock", "DryDockSystem", "DryDock") if s == "DryDock" else (s, s, s + "1")
    for s in ("Alioth", "Artrus", "Ascella", "Beol", "Biranu", "Chambana",
              "DryDock", "Geble", "Itari", "Nepenthe", "OmegaDraconis", "Ona",
              "Prendel", "Riha", "Savoy", "Serris", "Tevron", "Tezle",
              "Voltair", "XiEntrades", "Yiles"))
# ... and 250 to those a host with stations in two of them expects there.
WITH_STATIONS = (("Starbase12", "Starbase", "Starbase12"),
                 ("Vesuvi", "Vesuvi", "Vesuvi4"))
STATION_REGIONS = {"Starbase12": ("Starbase12",),
                   "Vesuvi": ("Vesuvi5", "Vesuvi6")}

_log = logging.getLogger(__name__)
_aimed = None               # our warp (dash or sequence) whose exit is drawn
_drawn = set()              # regions whose arrival point we have drawn
_leaving = {}               # object id -> when it is gone from view (None: new)


# -- the messages ------------------------------------------------------------

def start_warp(ship_id: int, module: str, point, seconds: float) -> bytes:
    name = module.encode("latin-1")[:127]
    w = Writer().u8(START_WARP).i32(0x812A).i32(0x8000EC).i32(0).i32(ship_id)
    w.u8(len(name)).raw(name)
    for v in point:
        w.f32(v)
    return w.f32(seconds).bytes()


def parse_start_warp(m: bytes):
    """(ship id, region name, arrival point, warp time)"""
    r = Reader(m)
    r.raw(13)
    ship_id = r.i32()
    module = r.raw(r.u8()).decode("latin-1")
    point = (r.f32(), r.f32(), r.f32())
    seconds = r.f32()
    if not all(math.isfinite(v) for v in point + (seconds,)):
        raise CodecError("a warp with a number that is none")
    return ship_id, module.rsplit(".", 1)[-1], point, seconds


def parse_enter_set(m: bytes):
    """(ship id, region name)"""
    r = Reader(m)
    r.u8()
    ship_id = r.i32()
    name = r.raw(r.i32()).split(b"\0")[0].decode("latin-1")
    return ship_id, name


def _read_warp(client, m):
    ship_id, _, point, seconds = parse_start_warp(m)
    told = client.ships.get(ship_id)
    if told is not None:
        told.system, told.warp_point = "", point     # "": between places
        told.warp_time = seconds
        client.events.append(("warp_out", ship_id))


def _read_arrival(client, m):
    ship_id, region = parse_enter_set(m)
    told = client.ships.get(ship_id)
    if told is not None and region:
        told.system = region
        client.events.append(("arrived", ship_id))


MESSAGES = {START_WARP: _read_warp, ENTER_SET: _read_arrival}


# -- the match ---------------------------------------------------------------

_ship = None            # our ship, as last looked at
_believed = ""          # the region the host has us in
_told = None            # the warp of ours the host has been told of
_menus = None           # the map the course menus were built for


def started(world, mission):
    global _ship, _believed, _menus, _aimed, _told
    _ship, _believed, _menus, _aimed, _told = None, "", None, None, None
    _leaving.clear()
    _drawn.clear()
    _watch_restarts(world.client)
    _fly_at_match_pace()
    _mind_the_way()
    _no_shuttles()
    _offer_courses(world)


def stopped():
    global _ship, _believed, _menus, _aimed, _told
    _ship, _believed, _menus, _aimed, _told = None, "", None, None, None
    _drawn.clear()
    _leaving.clear()
    _fly_at_our_own_pace()
    _mind_no_more()
    _shuttles_again()


# The streak's least, most, base and per-distance seconds in a match. The
# original's games are out of warp 8.6 s after going in, wherever they go (204
# warps on openbc-server), which is a tunnel of 5 s. Dauntless's own, longer
# ones left a player in it for half a minute while the others flew.
MATCH_PACE = {"_T_MIN": WARP_TIME_S, "_T_MAX": WARP_TIME_S,
              "_T_BASE": WARP_TIME_S, "_K": 0.0}
_own_pace = {}


def _fly_at_match_pace():
    from engine.appc import warp
    for name, value in MATCH_PACE.items():
        _own_pace.setdefault(name, getattr(warp, name))
        setattr(warp, name, value)


def _fly_at_our_own_pace():
    from engine.appc import warp
    for name, value in _own_pace.items():
        setattr(warp, name, value)
    _own_pace.clear()


# -- the way out -------------------------------------------------------------

_own_way = {}           # what we stand in front of, to put back


def _in_the_way(pShip):
    """[(centre, reach)] of the planets and suns around pShip: reach is how
    close its centre may come to theirs."""
    import App
    pSet = pShip.GetContainingSet()
    out = []
    for body in pSet.GetClassObjectList(App.CT_PLANET) if pSet else ():
        out.append((_xyz(body.GetWorldLocation()),
                    _size(body) + pShip.GetRadius()))
    return out


def _inside(pShip) -> bool:
    here = _xyz(pShip.GetWorldLocation())
    return any(math.dist(here, at) < reach for at, reach in _in_the_way(pShip))


def _nebulae(pShip):
    """[(centre, radius)] of the spheres of the nebulae around pShip."""
    import App
    pSet = pShip.GetContainingSet()
    out = []
    for thing in pSet.GetClassObjectList(App.CT_NEBULA) if pSet else ():
        nebula = App.MetaNebula_Cast(thing)
        for x, y, z, radius in nebula.GetNebulaSpheres() if nebula else ():
            out.append(((x, y, z), radius))
    return out


def _ships(pShip):
    """[(ship, centre, reach)] of everything else that is a ship there: other
    players, a station, asteroids."""
    import App
    pSet = pShip.GetContainingSet()
    return [(other, _xyz(other.GetWorldLocation()),
             _size(other) + pShip.GetRadius())
            for other in (pSet.GetClassObjectList(App.CT_SHIP) if pSet else ())
            if other is not pShip]


def _size(thing) -> float:
    """How large the original takes a ship, a planet or a sun to be."""
    from engine.appc.planet import Sun
    if isinstance(thing, Sun):              # its glow is part of it
        return maps._size_in_the_way(thing)
    script = getattr(thing, "GetScript", None)
    return STATION_SIZES.get(script() if script else None) or thing.GetRadius()


def _meets(here, way, at, reach) -> bool:
    off = [b - a for a, b in zip(here, at)]
    along = max(0.0, min(LOOK_AHEAD, sum(a * b for a, b in zip(off, way))))
    return math.dist(off, [w * along for w in way]) < reach


def _model_in_way(other, here, way) -> bool:
    """Whether the line itself meets other's model, from either end. The engine
    can only tell of a drawn one (LineCollides asks a ball); without, no."""
    from engine.appc import warp_gates
    hits = warp_gates._ray_collide_hook
    if hits is None:
        return False
    end = tuple(h + w * LOOK_AHEAD for h, w in zip(here, way))
    return bool(hits(other, here, end) or hits(other, end, here))


def _clear(pShip, way) -> bool:
    """Whether the original's helm would warp along way."""
    here, mine = _xyz(pShip.GetWorldLocation()), pShip.GetRadius()
    if any(_meets(here, way, at, reach) for at, reach in _in_the_way(pShip)):
        return False
    for at, radius in _nebulae(pShip):
        off = [b - a for a, b in zip(here, at)]
        along = sum(a * b for a, b in zip(off, way))
        if math.hypot(*off) >= mine and along > 0.0 \
                and math.dist(off, [w * along for w in way]) < mine + radius:
            return False
    for other, at, reach in _ships(pShip):
        if math.dist(here, at) <= reach:
            if _model_in_way(other, here, way):
                return False
        elif _meets(here, way, at, reach):
            return False
    return True


def clear_heading(pShip, heading):
    """heading if nothing is in its way, else one near it that is free, picked
    as the original's helm picks (a random one leaning to where it was going);
    None if it finds none."""
    if _clear(pShip, heading):
        return heading
    for _ in range(200):
        while True:
            way = [random.uniform(-1.0, 1.0) for _ in range(3)]
            if 0.01 < math.hypot(*way) <= 1.0:
                break
        size = math.hypot(*way)
        way = [1.5 * w / size + h for w, h in zip(way, heading)]
        size = math.hypot(*way)
        if size > 0.01:
            way = tuple(w / size for w in way)
            if _clear(pShip, way):
                return way
    return None


def _mind_the_way():
    from engine.appc import dash, warp, warp_button
    if _own_way:
        return
    heading_of = _own_way["heading"] = warp._warp_heading
    engage = _own_way["engage"] = warp_button.engage

    def heading(source, destination):
        way = heading_of(source, destination)
        if _ship is None or _ship.GetContainingSet() is None:
            return way
        return clear_heading(_ship, way) or way

    def unless_in_a_glow(button):
        course = button.GetDestination() if button else None
        if course and not warp_button._heading_press and _ship is not None \
                and not warp_button.is_warp_active(_ship) and _inside(_ship) \
                and not dash.is_same_system_dash(
                    _ship, course, button.get_mission_name(),
                    button.get_episode_name()):
            _log.info("no warp from inside a sun's glow")
            return
        engage(button)

    warp._warp_heading, warp_button.engage = heading, unless_in_a_glow


def _mind_no_more():
    from engine.appc import warp, warp_button
    if _own_way:
        warp._warp_heading = _own_way.pop("heading")
        warp_button.engage = _own_way.pop("engage")


# Starbase 12's shuttles are traffic each game runs for itself: in a match every
# player would have their own, to target and bump into, that nobody else sees.
_shuttles_were_on = None


def _no_shuttles():
    global _shuttles_were_on
    from engine.systems import shuttle_service
    if _shuttles_were_on is None:
        _shuttles_were_on = shuttle_service.enabled()
    shuttle_service.set_enabled(False)


def _shuttles_again():
    global _shuttles_were_on
    from engine.systems import shuttle_service
    if _shuttles_were_on is not None:
        shuttle_service.set_enabled(_shuttles_were_on)
    _shuttles_were_on = None


def _watch_restarts(client):
    """A restart is another part's message to read; we only need to know of it,
    ahead of what that part does."""
    read = client._handle

    def handle(m):
        if m[:1] == bytes([msg.RESTART]):
            client.events.append(("warp_restart",))
        read(m)

    client._handle = handle


def match_settings(client, m: bytes):
    """A host with every map at once names each; we offer a course to all."""
    client.__dict__.setdefault("maps", set()).add(m[2])


def _maps(client):
    return set(getattr(client, "maps", ())) | {client.system_index}


def _offer_courses(world):
    """The Set Course menu, and the regions of every system the host has."""
    global _menus
    import importlib
    import App
    from engine.net import world as net_world

    client = world.client
    _menus = client.system_index
    had = {s.GetName() for s in App.g_kSetManager.GetAllSets()}
    for index in sorted(_maps(client)):
        listed = {msg.SINGLE_SYSTEMS: SINGLE,
                  msg.STATION_SYSTEMS: WITH_STATIONS}.get(index)
        if listed is None:
            system = _system_script(index)
            if system is None:
                continue
            listed = ((system, system, None),)
        if index == msg.STATION_SYSTEMS:
            with _without_their_own_ships():
                _courses(index, listed)
            docking.offer(host_file.docks())
        else:
            _courses(index, listed)
    for pSet in App.g_kSetManager.GetAllSets():
        if pSet.GetName() not in had:
            _draw_exit(pSet, ARRIVAL, world.player_ship)


def _courses(index, listed):
    import importlib
    from engine.net import world as net_world

    for folder, menu, first in listed:
        try:
            module = importlib.import_module("Systems.%s.%s" % (folder, menu))
            course = module.CreateMenus()
            if index in msg.NOT_MAPS:
                course.InitializeAllSets()
                if index == msg.STATION_SYSTEMS:
                    for name in STATION_REGIONS[folder]:
                        net_world.load_region(name)
            else:
                for name in REGIONS.get(folder, (folder,)):
                    net_world.load_region(name)
        except Exception:
            _log.exception("no course menu for %s", menu)


@contextlib.contextmanager
def _without_their_own_ships():
    """The host brings the stations there; the regions' scripts would make
    their own beside them."""
    import loadspacehelper
    made = loadspacehelper.CreateShip
    loadspacehelper.CreateShip = lambda *args, **kwargs: None
    try:
        yield
    finally:
        loadspacehelper.CreateShip = made


def _system_script(index):
    import Multiplayer.SpeciesToSystem as species_to_system
    if index and 0 < index < species_to_system.MAX_SYSTEMS:
        return species_to_system.kSpeciesTuple[index][1]
    return None


def _empty(pSet, at, radius, mover):
    """Whether nothing in the region reaches into a ball there (the engine's
    own IsLocationEmptyTG says yes to everything)."""
    import App
    for kind in (App.CT_SHIP, App.CT_PLANET):
        for other in pSet.GetClassObjectList(kind):
            if other is not mover and math.dist(
                    at, _xyz(other.GetWorldLocation())) <= radius + _size(other):
                return False
    return True


def _draw_exit(pSet, placement, mover):
    """Put an arrival point where the original would bring the ship out, so that
    two who warp there do not come out in one another."""
    radius = mover.GetRadius() * 1.25
    for _ in range(EXIT_TRIES):
        at = tuple(float(random.randrange(2 * EXIT_RANGE) - EXIT_RANGE)
                   for _ in range(3))
        if _empty(pSet, at, radius, mover):
            break
    _waypoint(pSet, placement, at)
    _drawn.add(pSet.GetName())


def _waypoint(pSet, name, at):
    import App
    point = App.Waypoint_Cast(pSet.GetObject(name))
    if point is None:
        point = App.Waypoint_Create(name, pSet.GetName(), None)
        point.SetStatic(1)
        point.SetNavPoint(0)
    point.SetTranslateXYZ(*at)
    point.Update(0)
    return point


def _set_name(pShip):
    pSet = pShip.GetContainingSet()
    return pSet.GetName() if pSet is not None else ""


def _region(name):
    """The engine set of a region; the set for nowhere for ""."""
    import App
    from engine.net import world as net_world
    if name:
        return net_world.load_region(name)
    pSet = App.g_kSetManager.GetSet(ELSEWHERE)
    if pSet is None:
        pSet = App.SetClass_Create()
        App.g_kSetManager.AddSet(pSet, ELSEWHERE)
    return pSet


def _move(pShip, pSet):
    old = pShip.GetContainingSet()
    if old is None or old is pSet:
        return
    name, again = pShip.GetName(), 1
    base = name
    while pSet.GetObject(name) is not None:
        again += 1
        name = "%s %d" % (base, again)
    old.RemoveObjectFromSet(base)
    pSet.AddObjectToSet(pShip, name)


# -- the others ----------------------------------------------------------------

def _warp_out(world, event):
    from engine.appc import warp
    pShip = world.ships.get(event[1])
    if pShip is None:
        return
    warp._flash_npc_departure(pShip)        # where we can see it go
    # With no warp time it has changed region already: it has no flight to show.
    if getattr(world.client.ships.get(event[1]), "warp_time", 0.0) > 0.0:
        _leaving[event[1]] = None
    else:
        _move(pShip, _region(""))


def watch(world, now):
    """Take out of view those whose flight away is over; also while our own
    ship is lost."""
    for object_id, until in list(_leaving.items()):
        pShip = world.ships.get(object_id)
        if pShip is None:
            del _leaving[object_id]
        elif until is None:
            _leaving[object_id] = now + DEPART_S
        elif now >= until:
            del _leaving[object_id]
            _move(pShip, _region(""))


def _arrived(world, event):
    from engine.appc import warp
    _leaving.pop(event[1], None)
    pShip = world.ships.get(event[1])
    told = world.client.ships.get(event[1])
    point = getattr(told, "warp_point", None)
    if pShip is None or point is None:
        return                      # tick() puts it where it is said to be
    try:
        pSet = _region(told.system)
    except Exception:
        _log.exception("no region %r", told.system)
        return
    told.position, told.speed, told.warp_point = point, 0.0, None
    world.client._whole[told.object_id] = point
    _move(pShip, pSet)
    forward, up = msg.axes(told.rotation)
    name = "net arrival %x" % told.object_id
    mark = _waypoint(pSet, name, point)
    mark.AlignToVectors(_point(forward), _point(up))
    mark.Update(0)
    pShip.PlaceObjectByName(name)
    pShip.SetVelocity(_point((0.0, 0.0, 0.0)))
    pShip.UpdateNodeOnly()
    warp._begin_npc_arrival(pShip, pSet, name)      # slides in, with a flash


def _point(v):
    import App
    p = App.TGPoint3()
    p.SetXYZ(*v)
    return p


def _keep_places(world):
    """Every other ship in the set of the region it is said to be in: those who
    joined us elsewhere, and those made anew."""
    for object_id, pShip in world.ships.items():
        told = world.client.ships.get(object_id)
        if told is None or object_id in _leaving:
            continue
        here = _set_name(pShip)
        want = told.system or ELSEWHERE
        if not here or here == want:
            continue
        try:
            _move(pShip, _region(told.system))
        except Exception:
            _log.exception("no region %r", told.system)
            continue
        if told.system:
            world._place(pShip, told)


# -- us -----------------------------------------------------------------------

def _sequence(pShip):
    engine = pShip.GetWarpEngineSubsystem()
    return engine.GetWarpSequence() if engine is not None else None


def _departure(player):
    """(region name, module, arrival point, warp time to tell) once our ship
    has left at warp for a region, else None."""
    from engine.appc import warp_state
    from engine.appc.subsystems import WarpEngineSubsystem
    dash = player.__dict__.get("_dash")
    if dash is not None:
        dest = dash.__dict__.get("dest_set")
        mark = dash.__dict__.get("waypoint")
        if dest is None or mark is None \
                or warp_state.get_state(player) != WarpEngineSubsystem.WES_WARPING:
            return None
        return (dest.GetName(), dest.GetRegionModule(),
                _xyz(mark.GetWorldLocation()),
                DASH_FLIGHT_S + LATE_S - HOST_BESIDES_S)

    seq = _sequence(player)
    if seq is None or _set_name(player) != TRANSIT:
        return None
    dest = seq.GetDestinationSet()
    module = seq.GetDestination()
    if not module:
        return None
    from engine.systems import arrival_points
    point, name = (0.0, 0.0, 0.0), module.rsplit(".", 1)[-1]
    if dest is not None:
        mark = dest.GetObject(
            arrival_points.placement_in(dest, seq.GetPlacementName()))
        if mark is not None:
            point = _xyz(mark.GetWorldLocation())
    return name, module, point, WARP_TIME_S


def _xyz(v):
    return (v.x, v.y, v.z)


def _aim(world):
    """Draw where our warp comes out, as soon as we see it under way: before the
    ship is put there and before the host is told."""
    global _aimed
    from engine.systems import arrival_points
    player = world.player_ship
    dash = player.__dict__.get("_dash")
    warping = dash if dash is not None else _sequence(player)
    if warping is None or warping is _aimed:
        _aimed = warping
        return
    _aimed = warping
    try:
        if dash is not None:
            pSet = dash.__dict__.get("dest_set")
            placement = dash.__dict__.get("placement")
            if pSet is None or not placement:
                return                  # a dash at a heading, to no place
            # The dash's path is planned already: move its end only if we must.
            mark = pSet.GetObject(placement)
            if pSet.GetName() in _drawn and mark is not None and _empty(
                    pSet, _xyz(mark.GetWorldLocation()),
                    player.GetRadius() * 1.25, player):
                return
        else:
            module = warping.GetDestination()
            if not module:
                return
            pSet = warping.GetDestinationSet() or _region(module.rsplit(".", 1)[-1])
            placement = arrival_points.placement_in(pSet, warping.GetPlacementName())
        _draw_exit(pSet, placement, player)
    except Exception:
        _log.exception("no place drawn to come out of warp")


def _tell_host(world, module, point, seconds):
    world.client.session.send(start_warp(world.own_id, module, point, seconds))


def _own(world):
    global _believed, _told
    from engine.appc import dash
    player = world.player_ship
    here = _set_name(player)
    leaving = _departure(player)
    if leaving is not None:
        name, module, point, seconds = leaving
        # A warp sequence is told once, wherever it goes. A dash is the
        # engine's own way of flying: told only where it changes region.
        warping = _sequence(player)
        if warping is not _told if warping is not None else name != _believed:
            _tell_host(world, module, point, seconds)
            _believed, _told = name, warping
        return
    # Between places, or on the way to leaving: nothing to tell yet.
    if not here or here == TRANSIT or here == _believed \
            or dash.is_dashing(player) or _sequence(player) is not None:
        return
    pSet = player.GetContainingSet()
    module = pSet.GetRegionModule()
    if module:
        _tell_host(world, module, _xyz(player.GetWorldLocation()), 0.0)
        _believed = here
        _draw_exit(pSet, ARRIVAL, player)


def _render(pSet):
    import App
    from engine.appc import warp
    if App.g_kSetManager.get_explicit_rendered_set() is pSet:
        return
    App.g_kSetManager.MakeRenderedSet(pSet.GetName())
    if warp._realize_hook is not None:
        warp._realize_hook(pSet)


def abort(world):
    """Call off our warp, wherever it has got to: the ship is lost, or the
    round is being started again. A ship caught in the tunnel is put back in
    the match's first region."""
    from engine.appc import dash, warp_state
    player = _ship
    if player is None:
        return
    seq = _sequence(player)
    if seq is None and not dash.is_dashing(player) \
            and _set_name(player) != TRANSIT:
        return
    if dash.is_dashing(player):
        dash.abandon(player)
    if seq is not None:
        from engine import warp_vfx
        seq.Abort()
        warp_vfx.get().stop()
        warp_state.end_flythrough(player)
    if _set_name(player) == TRANSIT:
        _move(player, world.set)
    if player.GetContainingSet() is not None:
        _render(player.GetContainingSet())
    try:
        from engine.bridge_officers import enable_helm_menu
        enable_helm_menu()
        import MissionLib
        MissionLib.ReturnControl()
    except Exception:
        _log.exception("controls not given back after a warp was called off")


def _new_ship(world):
    """Our first ship, or the next: the host has it where it was made."""
    global _ship, _believed
    abort(world)
    again = _ship is not None
    _ship = world.player_ship
    _believed = _set_name(_ship)
    if again and _ship.GetContainingSet() is not None:
        _render(_ship.GetContainingSet())


def tick(world, now, game_time):
    if world.client.settings is None:
        return
    if _menus is not None and getattr(world.client, "system_index", _menus) != _menus:
        _offer_courses(world)       # another map
    if world.player_ship is not _ship:
        _new_ship(world)
    _aim(world)
    _own(world)
    _keep_places(world)


def _exploding(world, event):
    if event[1] == world.own_id:
        abort(world)


def _restart(world, event):
    global _believed
    _leaving.clear()
    abort(world)
    if _ship is not None:       # the host forgets every warp with the round
        _believed = _set_name(_ship)


EVENTS = {"warp_out": _warp_out, "arrived": _arrived,
          "exploding": _exploding, "warp_restart": _restart}

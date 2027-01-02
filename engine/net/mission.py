"""A mission that is a match on somebody's server.

DAUNTLESS_JOIN=host[:port] boots it (see host_loop.run). DAUNTLESS_PLAYER_NAME,
DAUNTLESS_SHIP (a ship script name such as Galaxy) and DAUNTLESS_PASSWORD are
optional.
"""

import logging
import os
import time
import weakref

import App

from engine import paths
from engine.net import features, name_hash
from engine.net.client import Client
from engine.net.session import Session

MODULE = "engine.net.mission"
DEFAULT_PORT = 22101
JOIN_LIMIT_S = 45.6         # the original's wait

_world = None
_prepared = None    # (client, ship script) the join screen got in with
_clients = weakref.WeakSet()    # every connection we have opened


def wanted() -> str:
    return os.environ.get("DAUNTLESS_JOIN", "").strip()


def running() -> bool:
    """In a match: the world there does not wait for us."""
    return _world is not None


def connect(address: str, name: str, password: str = "") -> Client:
    """Start connecting; the caller pumps update() until "in game"."""
    host, _, port = address.partition(":")
    client = Client(Session(host, int(port or DEFAULT_PORT), name, password),
                    paths.game_root(), paths.cache_dir() / "net-name-tables.json")
    try:
        client.open()
    except name_hash.TablesNotFound as error:
        raise RuntimeError("could not join %s: %s" % (address, error))
    _clients.add(client)
    return client


def join(address: str, name: str, password: str = "") -> Client:
    """Connect and pass the host's checks; raises with the host's reason."""
    client = connect(address, name, password)
    until = time.monotonic() + JOIN_LIMIT_S
    while client.state != "in game":
        client.events = client.update()     # kept for the world
        if client.state == "closed":
            raise RuntimeError("could not join %s: %s" % (address, client.reason))
        if time.monotonic() > until:
            client.leave()
            raise RuntimeError("could not join %s: timed out" % address)
        time.sleep(0.01)
    return client


def prepare(client: Client, script: str):
    """The next Initialize takes this client, not the environment's."""
    global _prepared
    _prepared = (client, script)


def species_of(script: str) -> int:
    import Multiplayer.SpeciesToShip as species_to_ship
    for i in range(1, species_to_ship.MAX_FLYABLE_SHIPS):
        if species_to_ship.GetScriptFromSpecies(i).lower() == script.lower():
            return i
    raise ValueError("no ship players can fly is called %r" % script)


def Initialize(pMission):
    global _world, _prepared
    import LoadBridge
    import MissionLib
    from engine.net import weapons, world

    shutdown()
    prepared, _prepared = _prepared, None
    if prepared:
        client, script = prepared
        species = species_of(script)
    else:
        script = os.environ.get("DAUNTLESS_SHIP", "Galaxy").strip()
        species = species_of(script)
        client = join(wanted(),
                      os.environ.get("DAUNTLESS_PLAYER_NAME", "Player").strip(),
                      os.environ.get("DAUNTLESS_PASSWORD", ""))
    pSet = world.load_region(world.region_name(client.system_index))
    LoadBridge.Load("SovereignBridge" if script == "Sovereign" else "GalaxyBridge")
    _world = world.World(client, pSet, new_ship(pSet, script), species,
                         lambda: new_ship(pSet, script))
    weapons.active = _world.weapons
    weapons.listen(pMission)
    features.call("started", _world, pMission)


def new_ship(pSet, script):
    """The player's ship, a fresh one if there was one before."""
    import MissionLib
    from engine.appc import ship_death

    old = App.Game_GetCurrentGame().GetPlayer()
    if old is not None:
        # The game's script keeps a player who is not dead yet: our engine
        # may still be burning the ship the host has already given up.
        ship_death.forget(old)
        old.SetDead()
    ship = MissionLib.CreatePlayerShip(script, pSet, "Player", "")
    # That single-player function ends at green alert. The original's
    # multiplayer scripts leave a new ship at red: shields up, weapons on.
    ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    _without_plasma(ship)
    return ship


def _without_plasma(ship):
    """The game's multiplayer menus, which a match here does not run, take
    phased plasma out of every new player's ship."""
    tubes = ship.GetTorpedoSystem()
    if tubes is None:
        return
    for slot in range(tubes.GetNumAmmoTypes()):
        kind = tubes.GetAmmoType(slot)
        if kind is not None and kind.GetAmmoName() == "Phased":
            tubes.RemoveAmmoType(slot)


def tick():
    """Once per game tick; nothing when no match is on."""
    if _world is None:
        return
    _world.tick(time.monotonic())
    if _world is not None and _world.client.state == "closed":
        _host_lost()


def _host_lost():
    """The host is gone: the original leaves the round at once. The others'
    ships go with it, and the player is told why."""
    world, reason = _world, _world.client.reason
    for object_id in list(world.ships):
        world._remove(object_id)
    shutdown()
    features.call("host_lost", reason)


def shutdown():
    """Leave the match, if in one."""
    global _world
    from engine.net import weapons
    weapons.active = None
    if _world is not None:
        features.call("stopped")
        _world.client.leave()
        _world = None


def leave_for_good():
    """The program is ending: say goodbye on every connection, or the server
    keeps our ship until it gives up on us. That is the match's, and also one
    the join screen is still making or has not yet handed to the match."""
    global _prepared
    _prepared = None
    # The goodbyes first: what a match has to put back can fail on the way
    # out of an exception, and must not keep them from being said.
    for client in list(_clients):
        if client.state != "closed":
            try:
                client.leave()
            except Exception:
                logging.getLogger(__name__).exception("leaving the server")
    try:
        shutdown()
    except Exception:
        logging.getLogger(__name__).exception("leaving the match")

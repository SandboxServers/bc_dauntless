# Written from OpenBC (GPL-3.0-or-later): its recorded games
"""The player's sensors in a match, as the original game has them.

The engine's sensor rules are single player's. For the length of a match this
adds what the recordings of the original show where they differ, and takes it
away again when the match is left.

- A ship that has been identified is kept, and stays the target, while the
  sensors have no power.
- An identification that has started is finished, wherever the ship has gone
  by then.
- A fully cloaked ship is detected by nobody, however close: it stops being
  the target, and is taken back when it comes out of cloak. (The engine's
  contest of sensors against cloak is its own; single player keeps it.)
- A nebula does not hide a ship, withhold its identity or shorten the reported
  range. It changes the distance that the range is held against
  (nebula_distance.py).
- A probe we launch is announced to the host as the original game announces
  one, a ship of no player's: [02][seat] and then a ship's create.
  openbc-server as it is drops it, so only an original host shows it to others.
"""

import math
from dataclasses import replace

import _dauntless_host as _h

from engine.appc import (native_combat, perception, sensor_contacts,
                         sensor_detection, sensor_dials, sensor_media)
from engine.net import messages as msg, nebula_distance, ship_state

_saved = []                 # (module, name, what it held before the match)
_started = set()            # ids of the ships whose identification we hold
_probes = {}                # our probe's engine id -> its number on the wire
_probes_of = 0              # our ship's number, which theirs follow

PROBE_NUMBERS = 0x40        # past our own parts, short of the next ship's
PROBE_STEP = 6              # a probe and its parts


def _mine(observer) -> bool:
    player = sensor_contacts.current_player()
    return (player is not None and observer is not None
            and observer.GetObjID() == player.GetObjID())


def _comparable(player, target) -> bool:
    """A ship in the player's set, out of cloak."""
    if not hasattr(target, "GetSensorSubsystem"):
        return False
    pSet, other = player.GetContainingSet(), target.GetContainingSet()
    return (pSet is not None and other is not None
            and pSet.GetName() == other.GetName()
            and not sensor_detection.is_hidden_by_cloak(target))


def _within(player, target, fraction) -> bool:
    """Whether the ship, or a probe of ours, has the target within that
    fraction of its range, by a nebula's distance."""
    for watcher in [player] + list(player.GetSensorSubsystem().probes()):
        if not _comparable(watcher, target):
            continue
        reach = sensor_detection.effective_sensor_range(watcher)
        distance = nebula_distance.between(watcher, target)
        if distance is None:
            at, to = watcher.GetWorldLocation(), target.GetWorldLocation()
            distance = math.dist((at.x, at.y, at.z), (to.x, to.y, to.z))
        if reach > 0.0 and distance <= reach * fraction:
            return True
    return False


def _detects(player, target):
    """True or False where a match's answer is not the engine's, else None."""
    sensors = player.GetSensorSubsystem()
    if (sensors is None or sensors.IsDisabled() or sensors.IsDestroyed()
            or not _comparable(player, target)):
        return None
    known = sensor_contacts.player_knows(target)
    if nebula_distance.between(player, target) is None:
        powerless = sensor_detection.effective_sensor_range(player) <= 0.0
        return True if powerless and known else None
    if _within(player, target, 1.0):
        return True
    # A known ship is held beyond range, but not in or out of a nebula.
    return bool(known) and not (nebula_distance.inside(player)
                                or nebula_distance.inside(target))


def _set(module, name, value):
    _saved.append((module, name, getattr(module, name)))
    setattr(module, name, value)


def _install():
    can_detect = sensor_detection.can_detect
    perceived_by = perception.perceived_by
    medium_unknown = sensor_media.medium_unknown

    def detect(observer, target, **more):
        if _mine(observer):
            seen = _detects(observer, target)
            if seen is not None:
                return seen
        return can_detect(observer, target, **more)

    def medium(ship, **more):
        """Near by the true distance is not near: until the match's own rule
        identifies it (tick), a ship a nebula lies between stays unknown."""
        player = sensor_contacts.current_player()
        if (player is not None and hasattr(ship, "GetSensorSubsystem")
                and nebula_distance.between(player, ship) is not None
                and not sensor_contacts.player_knows(ship)):
            return True
        return medium_unknown(ship, concealment=0.0)    # asteroid fields

    def perceive(observer, *more, **and_more):
        contacts = perceived_by(observer, *more, **and_more)
        if not _mine(observer):
            return contacts
        out = []
        for contact in contacts:
            seen = _detects(observer, contact.ship)
            if seen is not None:
                contact = replace(
                    contact, perceivable=seen, targetable=seen
                    and (contact.targetable
                         or bool(contact.ship.IsTargetable())))
            out.append(contact)
        return tuple(out)

    _set(sensor_detection, "can_detect", detect)
    _set(perception, "perceived_by", perceive)
    _set(sensor_media, "medium_unknown", medium)
    _set(sensor_detection, "ENHANCED_SENSOR_CONTEST", False)
    _set(sensor_detection, "CONCEAL_K", 0.0)        # a nebula's thick parts
    _set(sensor_detection, "LOCK_BREAK_T", 2.0)     # hide nobody
    native_combat.push_globals()        # the native rule reads them from there


def _identify(world):
    """The engine drops an identification when its ship leaves the near band
    before it is due; a scan's it does not, so ours becomes one. Where a nebula
    lies between, the engine starts none, so ours are started here."""
    player = world.player_ship
    sensors = player.GetSensorSubsystem()
    if sensors is None:
        return
    near = sensor_dials.get("near_fraction")
    for ship in world.ships.values():
        number = ship.GetObjID()
        if _h.sensor_contacts_is_pending(ship):
            if (number in _started or not sensors.IsObjectNear(ship)
                    or not _comparable(player, ship)):
                continue
        else:
            _started.discard(number)
            if (sensors.IsObjectKnown(ship)
                    or nebula_distance.between(player, ship) is None
                    or not _within(player, ship, near)):
                continue
        _started.add(number)
        sensor_contacts.schedule_scan(ship, sensors.GetIdentificationTime())


def probe_create(seat, number, probe) -> bytes:
    """The probe as the original tells it: at rest where it left the ship."""
    import Multiplayer.SpeciesToShip as species_to_ship
    at = probe.GetWorldLocation()
    rotation = probe.GetWorldRotation()
    forward, up = rotation.GetCol(1), rotation.GetCol(2)
    created = msg.create_ship(msg.ShipCreate(
        number, species_to_ship.PROBE, (at.x, at.y, at.z),
        msg.quaternion((forward.x, forward.y, forward.z), (up.x, up.y, up.z)),
        0.0, probe.GetName(), probe.GetContainingSet().GetName(),
        systems=ship_state.fresh_systems(probe)))
    return bytes((msg.CREATE, seat)) + created[3:]      # no player's number


def _tell_probes(world):
    global _probes_of
    if not world.own_id:
        return
    if _probes_of != world.own_id:
        _probes_of = world.own_id
        _probes.clear()
    sensors = world.player_ship.GetSensorSubsystem()
    if sensors is None:
        return
    for probe in sensors.probes():
        identity = probe.GetObjID()
        if identity in _probes:
            continue
        _probes[identity] = (world.own_id + PROBE_NUMBERS
                             + PROBE_STEP * len(_probes))
        world.client.session.send(probe_create(
            world.client.settings.seat, _probes[identity], probe))


def tick(world, now, game_time):
    # The engine shortens a ship's range inside a nebula; the original does not.
    _h.nebula_sensor_restore(world.player_ship)
    _identify(world)
    _tell_probes(world)


def stopped():
    global _probes_of
    if _saved:
        while _saved:
            module, name, value = _saved.pop()
            setattr(module, name, value)
        native_combat.push_globals()
    _started.clear()
    _probes.clear()
    _probes_of = 0


def started(world, mission):
    stopped()
    _install()

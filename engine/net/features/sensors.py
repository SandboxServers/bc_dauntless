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
"""

from dataclasses import replace

import _dauntless_host as _h

from engine.appc import (native_combat, perception, sensor_contacts,
                         sensor_detection)

_saved = []                 # (module, name, what it held before the match)
_started = set()            # ids of the ships whose identification we hold


def _mine(observer) -> bool:
    player = sensor_contacts.current_player()
    return (player is not None and observer is not None
            and observer.GetObjID() == player.GetObjID())


def _detects(player, target):
    """True or False where a match's answer is not the engine's, else None."""
    if not hasattr(target, "GetSensorSubsystem"):
        return None
    sensors = player.GetSensorSubsystem()
    if sensors is None or sensors.IsDisabled() or sensors.IsDestroyed():
        return None
    pSet = player.GetContainingSet()
    other = target.GetContainingSet()
    if (pSet is None or other is None or pSet.GetName() != other.GetName()
            or sensor_detection.is_hidden_by_cloak(target)):
        return None
    if (sensor_detection.effective_sensor_range(player) <= 0.0
            and sensor_contacts.player_knows(target)):
        return True
    return None


def _set(module, name, value):
    _saved.append((module, name, getattr(module, name)))
    setattr(module, name, value)


def _install():
    can_detect = sensor_detection.can_detect
    perceived_by = perception.perceived_by

    def detect(observer, target, **more):
        if _mine(observer) and _detects(observer, target):
            return True
        return can_detect(observer, target, **more)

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
    _set(sensor_detection, "ENHANCED_SENSOR_CONTEST", False)
    native_combat.push_globals()        # the native rule reads them from there


def _finish_identifications(world):
    """The engine drops an identification when its ship leaves the near band
    before it is due; a scan's it does not, so ours becomes one."""
    player = world.player_ship
    sensors = player.GetSensorSubsystem()
    if sensors is None:
        return
    for ship in world.ships.values():
        number = ship.GetObjID()
        if not _h.sensor_contacts_is_pending(ship):
            _started.discard(number)
        elif (number not in _started and sensors.IsObjectNear(ship)
                and not sensor_detection.is_hidden_by_cloak(ship)):
            _started.add(number)
            sensor_contacts.schedule_scan(ship, sensors.GetIdentificationTime())


def tick(world, now, game_time):
    _finish_identifications(world)


def stopped():
    if _saved:
        while _saved:
            module, name, value = _saved.pop()
            setattr(module, name, value)
        native_combat.push_globals()
    _started.clear()


def started(world, mission):
    stopped()
    _install()

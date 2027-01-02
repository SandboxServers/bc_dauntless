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
- "Launch Probe" is greyed out, as the original has it in multiplayer.
"""

import math
from dataclasses import replace

import App
import _dauntless_host as _h

from engine.appc import (native_combat, perception, sensor_contacts,
                         sensor_detection, sensor_dials, sensor_media)
from engine.net import nebula_distance

_saved = []                 # (module, name, what it held before the match)
_started = set()            # ids of the ships whose identification we hold
_greyed = []                # the Launch Probe buttons we have switched off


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
    """Whether we have the target within that fraction of our range, by a
    nebula's distance."""
    reach = sensor_detection.effective_sensor_range(player)
    distance = nebula_distance.between(player, target)
    if distance is None:
        at, to = player.GetWorldLocation(), target.GetWorldLocation()
        distance = math.dist((at.x, at.y, at.z), (to.x, to.y, to.z))
    return reach > 0.0 and distance <= reach * fraction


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


def _probe_button():
    menu = App.TacticalControlWindow_GetTacticalControlWindow()
    if menu is None:
        return None
    database = App.g_kLocalizationManager.Load("data/TGL/Bridge Menus.tgl")
    science = menu.FindMenu(database.GetString("Science"))
    button = (science.GetButtonW(database.GetString("Launch Probe"))
              if science else None)
    App.g_kLocalizationManager.Unload(database)
    return button


def _grey_probe_button():
    button = _probe_button()
    if button is not None and button.IsEnabled():
        button.SetDisabled()
        _greyed.append(button)


def watch(world, now):
    # Again each tick: the menu is made anew with a bridge, and the game's
    # scripts switch the button on after an in-system warp.
    if _saved:
        _grey_probe_button()


def tick(world, now, game_time):
    # The engine shortens a ship's range inside a nebula; the original does not.
    _h.nebula_sensor_restore(world.player_ship)
    _identify(world)


def stopped():
    if _saved:
        while _saved:
            module, name, value = _saved.pop()
            setattr(module, name, value)
        native_combat.push_globals()
    _started.clear()
    while _greyed:
        _greyed.pop().SetEnabled()


def started(world, mission):
    stopped()
    _install()
    _grey_probe_button()

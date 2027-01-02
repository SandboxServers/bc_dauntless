# Written from OpenBC (GPL-3.0-or-later): its weapon message docs and server code
"""Shots in a match: ours told to the host, the others' fired on their ships.

A weapon is named on the wire by its ship's id plus its part number: its place,
from 1, in the list the ship's hardpoint file loaded. Phasers and tractors are
held (start and stop); torpedoes and pulse bolts are single shots. Damage is the
host's business: ships here are not hurtable.
"""

import math

import App

from engine.appc import projectiles
from engine.appc.weapon_subsystems import _emitter_world_direction
from engine.net import aim_points, messages as msg, ship_state

_HELD = ("GetPhaserSystem", "GetTractorBeamSystem")
_SHOOTING = ("GetTorpedoSystem", "GetPulseWeaponSystem")

#: The radius the original and the host measure an aim point by, of each ship
#: players can fly (openbc-server's ship data). Ours, from the model's box, is
#: up to a third larger.
_RADIUS = {
    "akira": 2.7568, "ambassador": 3.3439, "galaxy": 4.3665, "nebula": 3.2013,
    "sovereign": 3.9295, "birdofprey": 1.3488, "vorcha": 3.2368,
    "warbird": 7.5483, "marauder": 2.5753, "galor": 1.8502, "keldon": 2.4849,
    "cardhybrid": 4.597, "kessokheavy": 6.1742, "kessoklight": 2.6195,
    "shuttle": 0.1506,
}

def aim_radius(ship) -> float:
    """A ship's radius as the original measures it."""
    script = ship.GetScript().rsplit(".", 1)[-1].lower()
    return _RADIUS.get(script) or ship.GetRadius()


#: Where the fired events of the engine go while a match is on.
active = None


def listen(pMission):
    """Hear our shots. ET_WEAPON_FIRED only: a torpedo launch also posts
    ET_TORPEDO_FIRED (every shot would be told twice), and so does unloading
    a tube for another torpedo type, which launches nothing."""
    App.g_kEventManager.AddBroadcastPythonFuncHandler(
        App.ET_WEAPON_FIRED, pMission, "engine.net.weapons.on_fired")


def on_fired(listener, event):
    """Broadcast handler for ET_WEAPON_FIRED."""
    if active is not None:
        active.fired(event)


def part_numbers(ship) -> dict:
    """Name to number, as the host counts: the subsystems in the order the
    hardpoints added them. Emitters, viewpoints and the ship's own entry take
    no number."""
    return {prop.GetName(): number for number, prop in
            enumerate(filter(ship_state.is_part,
                             ship_state.ship_properties(ship)), 1)}


def _each(ship, getters):
    """(system, [its emitters]) for those of the getters' systems it has."""
    for getter in getters:
        system = getattr(ship, getter)()
        if system is not None:
            yield system, [system.GetChildSubsystem(i)
                           for i in range(system.GetNumChildSubsystems())]


def _launch(tube, target):
    """A torpedo its owner has already launched: our copy of the tube launches
    it too. Our own loading, firing gaps and aiming cone do not get a say, as
    lag would turn each against it."""
    import _dauntless_host as host
    if tube.GetNumReady() < 1:
        tube.SetNumReady(1)
    # No wait since the last shot of this tube, or of any (half a second).
    host.subsystem_set_members(tube, _last_fire_time=-1000.0)
    host.subsystem_set_members(tube.GetParentSubsystem(),
                               _last_system_fire_time=-1000.0)
    before = {t.GetObjID() for t in projectiles._active}

    def launched():
        return [t for t in projectiles._active if t.GetObjID() not in before]

    if target is not None:
        tube.Fire(target)
        if launched():
            return
    tube.FireDumb()                 # no cone; given its target afterwards
    if target is not None:
        for torpedo in launched():
            host.torpedo_set_members(torpedo, _target_ship=target)


def _unit(v):
    n = math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z) or 1.0
    return (v.x / n, v.y / n, v.z / n)


class Weapons:
    def __init__(self, world):
        self.world = world
        self.held = {}              # system id we told the host we hold: our target then
        self._aimed_part = {}       # and the part of it we were aiming at then
        self._parts = part_numbers(world.player_ship)
        self._targeted = (None, 0)  # our target: engine id, host's id
        self._seen = {}             # engine id -> (host's id, ship), wrecks too
        # A new ship's phasers are on medium in the original, and the host
        # takes that until it is told of a change. The engine's are on high.
        phasers = world.player_ship.GetPhaserSystem()
        if phasers is not None:
            phasers.SetPowerLevel(App.PhaserSystem.PP_MEDIUM)
        self._level, self._ammo = self._settings()  # as the ship was made

    def _settings(self):
        """Our phaser level and torpedo type, each with its system, or None."""
        ship = self.world.player_ship
        phasers = ship.GetPhaserSystem()
        tubes = ship.GetTorpedoSystem()
        return (None if phasers is None else (phasers, phasers.GetPowerLevel()),
                None if tubes is None
                else (tubes, tubes.GetCurrentAmmoTypeNumber()))

    def _tell_settings(self):
        """A changed phaser level or torpedo type: the host rules damage and
        reloading by what it was last told."""
        session = self.world.client.session
        level, ammo = self._settings()
        if level and self._level and level[1] != self._level[1]:
            number = self._parts.get(level[0].GetName())
            if number:
                session.send(msg.phaser_level(
                    self.world.own_id + number, level[1]))
        if ammo and self._ammo and ammo[1] != self._ammo[1]:
            number = self._parts.get(ammo[0].GetName())
            if number:
                session.send(msg.torpedo_type(
                    self.world.own_id + number, ammo[1]))
        self._level, self._ammo = level, ammo

    # -- ours -----------------------------------------------------------------

    def _wire_id_of(self, ship):
        """The host's id of one of the match's ships, or 0."""
        if ship is None:
            return 0
        for object_id, other in self.world.ships.items():
            if other.GetObjID() == ship.GetObjID():
                return object_id
        return 0

    def _aim(self, target):
        """Where on the target we aim, as a part of its radius: at the locked
        part, or where Manual Aim points. The ship's middle for neither, and
        for a ship we do not have targeted."""
        ship = self.world.player_ship
        ours = ship.GetTarget()
        if target is None or ours is None or ours.GetObjID() != target.GetObjID():
            return (0.0, 0.0, 0.0)
        offset = ship.GetTargetOffsetTG()
        script = target.GetScript().rsplit(".", 1)[-1].lower()
        radius = aim_radius(target)
        if offset is None or radius <= 0.0:
            return (0.0, 0.0, 0.0)
        point = (offset.x, offset.y, offset.z)
        for place, aimed in aim_points.POINTS.get(script, ()):
            if math.dist(point, place) < 0.002:     # this part is locked
                point = aimed
                break
        return tuple(c / radius for c in point)

    def _burning(self, host_id):
        """A lost ship the host still counts and we still see."""
        return host_id in getattr(self.world.client, "wrecks", {}) and any(
            known == host_id and ship.GetContainingSet() is not None
            for known, ship in self._seen.values())

    def _tell_target(self):
        """Each change of target, as the original tells it: by the one before,
        a burning wreck too. A target that is gone from the match took itself
        away: nothing is said of that."""
        for host_id, ship in self.world.ships.items():
            self._seen[ship.GetObjID()] = (host_id, ship)
        target = self.world.player_ship.GetTarget()
        objid = None if target is None else target.GetObjID()
        before, before_id = self._targeted
        if objid == before:
            return
        self._targeted = (objid, self._seen.get(objid, (0, None))[0])
        if (before_id and before_id not in self.world.ships
                and not self._burning(before_id)):
            if objid is None:
                return
            before_id = 0
        self.world.client.session.send(msg.target_changed(
            self.world.own_id, before_id))

    def tell(self):
        """Once a tick: our target, what we have started or stopped holding,
        and what we have set."""
        self._tell_settings()
        session = self.world.client.session
        target_now = self._wire_id_of(self.world.player_ship.GetTarget())
        self._tell_target()
        self._stop_on_new_target(target_now)
        firing = {}
        for system, _ in _each(self.world.player_ship, _HELD):
            number = self._parts.get(system.GetName())
            if number and system.IsFiring():
                firing[self.world.own_id + number] = system
        part = self.world.player_ship.GetTargetSubsystem()
        part = None if part is None else part.GetObjID()
        for system_id, system in firing.items():
            # Said again when we aim at another part while holding.
            if system_id not in self.held or self._aimed_part.get(system_id) != part:
                target = system.GetTarget()
                if target is None:
                    target = self.world.player_ship.GetTarget()
                session.send(msg.start_firing(
                    system_id, self._wire_id_of(target), self._aim(target)))
                self._aimed_part[system_id] = part
        for system_id in set(self.held) - set(firing):
            session.send(msg.stop_firing(system_id))
        self.held = {i: self.held.get(i, target_now) for i in firing}

    def _stop_on_new_target(self, target_now):
        """The original stops its phasers when the target is changed while the
        trigger is held, and waits for the next press. The engine would turn
        them on the new target, which the host is never told."""
        phasers = self.world.player_ship.GetPhaserSystem()
        if phasers is None:
            return
        system_id = self.world.own_id + self._parts.get(phasers.GetName(), 0)
        if self.held.get(system_id, target_now) != target_now:
            phasers.StopFiring()

    def fired(self, event):
        """A torpedo or bolt left one of our weapons: tell the host."""
        for weapon in (event.GetSource(), event.GetDestination()):
            found = self._own_shooter(weapon)
            if found:
                break
        else:
            return
        system, emitter = found
        target = self.world.player_ship.GetTarget()
        target_id = self._wire_id_of(target)
        direction = (self._facing(emitter) if system == "GetTorpedoSystem"
                     else self._bearing(emitter, target))
        weapon_id = self.world.own_id + self._parts[emitter.GetName()]
        build = msg.torpedo if system == "GetTorpedoSystem" else msg.pulse
        aim = (self._aim(target),) if build is msg.torpedo else ()
        self.world.client.session.send(
            build(weapon_id, self.world.client.player, direction, target_id, *aim))

    def _facing(self, tube):
        """The way a tube points: the original tells a torpedo's launch by
        that, not by where the target is."""
        return _unit(_emitter_world_direction(tube, self.world.player_ship))

    def _bearing(self, emitter, target):
        """A bolt's way: at the target, or straight ahead without one."""
        ship = self.world.player_ship
        if target is None:
            return _unit(ship.GetWorldRotation().GetCol(1))
        at, here = target.GetWorldLocation(), emitter.GetWorldLocation() \
            if hasattr(emitter, "GetWorldLocation") \
            else ship.GetWorldLocation()
        return _unit(App.TGPoint3(at.x - here.x, at.y - here.y,
                                  at.z - here.z))

    def _own_shooter(self, weapon):
        if weapon is None:
            return None
        for getter in _SHOOTING:
            for _, emitters in _each(self.world.player_ship, (getter,)):
                for emitter in emitters:
                    if emitter.GetObjID() == weapon.GetObjID():
                        return getter, emitter
        return None

    # -- theirs ---------------------------------------------------------------

    def _find(self, weapon_id):
        """(ship, system, emitter or None) a wire id names, or None."""
        for object_id, ship in self.world.ships.items():
            number = weapon_id - object_id
            if not 0 < number < 0x100:
                continue
            names = {n: name for name, n in part_numbers(ship).items()}
            name = names.get(number)
            for system, emitters in _each(ship, _HELD + _SHOOTING):
                if system.GetName() == name:
                    return ship, system, None
                for emitter in emitters:
                    if emitter.GetName() == name:
                        return ship, system, emitter
        return None

    def heard(self, fire: msg.Fire):
        found = self._find(fire.weapon)
        if found is None:
            return
        ship, system, emitter = found
        target = self.world.ships.get(fire.target)
        if fire.target == self.world.own_id:
            target = self.world.player_ship
        if fire.opcode == msg.STOP_FIRING:
            system.StopFiring()
            return
        if ship.GetAlertLevel() != App.ShipClass.RED_ALERT:
            ship.SetAlertLevel(App.ShipClass.RED_ALERT)     # weapons on
            from engine.net.features import switches
            switches.again(self.world, ship)            # but not what is off
        if fire.opcode == msg.START_FIRING and target is not None:
            ship.SetTarget(target.GetName())
            system.StartFiring(target)
        elif emitter is not None and fire.opcode == msg.TORPEDO:
            _launch(emitter, target)
        elif emitter is not None:
            emitter.Fire(target) if target is not None else emitter.FireDumb()

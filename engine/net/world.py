"""The match, shown in the engine: our ship told to the host, the others made
and moved as the host tells of them.

The host decides damage, health and score. Nothing here applies a hit: ships
of a match are not hurtable locally. Call tick() once per game tick.
"""

import math
import random
import sys

import App

from engine.net import messages as msg, ship_state, weapons

SEND_S = 0.1                # a client's own movement, ten times a second
WHOLE_S = 1.0               # with a whole position once a second
SPAWN_RANGE = 60.0          # game units either side of the region's middle


def _xyz(v):
    return (v.x, v.y, v.z)


def _point(v):
    p = App.TGPoint3()
    p.SetXYZ(*v)
    return p


def region_name(system_index: int) -> str:
    """The match's region, as the game's own scripts number them."""
    import Multiplayer.SpeciesToSystem as species_to_system
    if 0 < system_index < species_to_system.MAX_SYSTEMS:
        return species_to_system.kSpeciesTuple[system_index][1]
    return "Multi1"


def load_region(name: str):
    """The region's set, made by its own script."""
    pSet = App.g_kSetManager.GetSet(name)
    if pSet is None:
        # Multi1's script is in its own folder, Albirea3's in Albirea's.
        folder = name if name.startswith("Multi") else name.rstrip("0123456789")
        module = "Systems.%s.%s" % (folder, name)
        __import__(module)
        sys.modules[module].Initialize()
        pSet = App.g_kSetManager.GetSet(name)
    return pSet


class World:
    def __init__(self, client, pSet, player_ship, species: int):
        self.client = client
        self.set = pSet
        self.player_ship = player_ship
        self.species = species
        self.ships = {}             # host object id -> engine ship
        self.own_id = 0
        self._sent = self._whole_sent = float("-inf")
        self._host_clock = None     # host game time minus our clock
        self._whole = None
        player_ship.SetHurtable(0)
        self.weapons = weapons.Weapons(self)
        for told in client.ships.values():      # those already there
            self._make(told)
        client.events.clear()

    # -- the others ---------------------------------------------------------

    def _make(self, told: msg.ShipCreate):
        import Multiplayer.SpeciesToShip as species_to_ship
        self._remove(told.object_id)
        pShip = species_to_ship.CreateShip(told.species)
        if pShip is None:
            return                  # a class this install does not have
        name = "%s (%d)" % (told.name, told.object_id & 0xFFFFFF)
        self.set.AddObjectToSet(pShip, name)
        pShip.SetHurtable(0)
        self.ships[told.object_id] = pShip
        self._place(pShip, told)

    def _place(self, pShip, told: msg.ShipCreate):
        forward, up = msg.axes(told.rotation)
        pShip.SetTranslateXYZ(*told.position)
        pShip.AlignToVectors(_point(forward), _point(up))
        # Between updates the engine carries it on at what it was last told.
        pShip.SetVelocity(_point(tuple(c * told.speed for c in forward)))
        pShip.UpdateNodeOnly()

    def _remove(self, object_id):
        pShip = self.ships.pop(object_id, None)
        if pShip is not None:
            self.set.DeleteObjectFromSet(pShip.GetName())

    # -- us -------------------------------------------------------------------

    def _pose(self):
        rotation = self.player_ship.GetWorldRotation()
        position = _xyz(self.player_ship.GetWorldLocation())
        forward = _xyz(rotation.GetCol(1))
        up = _xyz(rotation.GetCol(2))
        velocity = _xyz(self.player_ship.GetVelocityTG())
        speed = math.copysign(math.sqrt(sum(v * v for v in velocity)),
                              sum(a * b for a, b in zip(velocity, forward)) or 1.0)
        return position, forward, up, speed

    def _spawn(self):
        """Enter the match: a place in the region, and tell the host."""
        where = tuple(random.uniform(-SPAWN_RANGE, SPAWN_RANGE) for _ in range(3))
        self.player_ship.SetTranslateXYZ(*where)
        self.player_ship.UpdateNodeOnly()
        position, forward, up, speed = self._pose()
        seat = self.client.settings.seat
        self.own_id = msg.first_ship_id(seat)
        self.client.session.send(msg.create_ship(msg.ShipCreate(
            self.own_id, self.species, position,
            msg.quaternion(forward, up), speed, self.client.session.name,
            self.set.GetName(), seat=seat, player=self.client.player,
            systems=ship_state.fresh_systems(self.player_ship))))

    def _tell(self, now, game_time):
        if now - self._sent < SEND_S:
            return
        self._sent = now
        position, forward, up, speed = self._pose()
        if now - self._whole_sent >= WHOLE_S or self._whole is None:
            self._whole_sent, self._whole = now, position
            update = msg.state(self.own_id, game_time, forward, up, speed,
                               position=position)
        else:
            offset = tuple(a - b for a, b in zip(position, self._whole))
            update = msg.state(self.own_id, game_time, forward, up, speed,
                               offset=offset)
        self.client.session.send(update, reliable=False)

    # -- the tick ---------------------------------------------------------------

    def tick(self, now: float):
        """Take in what the host said, then say where we are."""
        events = self.client.update()
        if self._host_clock is None and self.client.settings is not None:
            self._host_clock = self.client.settings.game_time - now
        for event in events:
            if event[0] == "ship":
                if event[1].object_id != self.own_id:
                    self._make(event[1])
            elif event[0] == "moved":
                pShip = self.ships.get(event[1].object_id)
                if pShip is not None:
                    self._place(pShip, event[1])
            elif event[0] == "fire":
                self.weapons.heard(event[1])
            elif event[0] == "gone":
                self._remove(event[1])
        if self.client.state != "in game":
            return
        # The host's clock: its settings' time, carried on by ours.
        game_time = now + self._host_clock
        if not self.own_id:
            self._spawn()
        self._tell(now, game_time)
        self.weapons.tell()

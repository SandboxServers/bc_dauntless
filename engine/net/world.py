"""The match, shown in the engine: our ship told to the host, the others made
and moved as the host tells of them.

The host decides damage, health and score. Nothing here applies a hit: ships
of a match are not hurtable locally. Call tick() once per game tick.
"""

import math
import sys

import App

from engine.net import features, health, messages as msg, ship_state, weapons
from engine.net.codec import CodecError
from engine.net.features import maps, switches

SEND_S = 0.1                # a client's own movement, ten times a second
WHOLE_S = 1.0               # with a whole position once a second
BACK_AFTER_S = 0.1          # past the end of the burning, as recorded games have it
NUMBER_STEP = 0x80          # a next ship's id, past the parts of the last
STARBASE = 30               # the Fed Starbase's class in a create message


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
        name = species_to_system.kSpeciesTuple[system_index][1]
        # A system of several regions starts in its own default one.
        return {"Albirea": "Albirea3", "Poseidon": "Poseidon2"}.get(name, name)
    return "Multi1"


def load_region(name: str):
    """The region's set, made by its own script."""
    pSet = App.g_kSetManager.GetSet(name)
    if pSet is None:
        # Multi1's script is in its own folder, Albirea3's in Albirea's.
        whole = name.startswith("Multi") or name == "Starbase12"
        folder = name if whole else name.rstrip("0123456789")
        module = "Systems.%s.%s" % (folder, name)
        with maps.making(name):
            __import__(module)
            sys.modules[module].Initialize()
        pSet = App.g_kSetManager.GetSet(name)
    return pSet


def _no_shields(pShip):
    """The engine gives the Fed Starbase shields, which the game's hardpoint
    file does not. The host goes by that file and tells them as empty, which
    only those near it hear: in a match it has none for anybody."""
    shields = pShip.GetShields()
    if shields is not None:
        for face in range(6):
            shields.SetMaxShields(face, 0.0)
            shields.SetCurShields(face, 0.0)


class World:
    def __init__(self, client, pSet, player_ship, species: int, new_ship=None):
        """new_ship: makes the player's next ship after this one is lost."""
        self.client = client
        self.set = pSet
        self.player_ship = player_ship
        self.species = species
        self.new_ship = new_ship
        self._back_at = None        # when we return, while we are lost
        self._burning_until = float("-inf")     # our lost ship, until then
        self.may_return = None      # a screen may hold us back a while
        self.may_enter = None       # ... and before our first ship
        self._shapes = {}           # host object id -> ship_state.shape()
        self.ships = {}             # host object id -> engine ship
        self.own_id = 0
        self._sent = self._whole_sent = float("-inf")
        self._sliders_of, self._sliders = None, {}  # ship, sliders as told
        self._host_clock = None     # host game time minus our clock
        self._whole = None
        player_ship.SetHurtable(0)
        self.weapons = weapons.Weapons(self)
        for told in client.ships.values():      # those already there
            self._make(told)
        self._keep_what_is_news()

    def _keep_what_is_news(self):
        """What came while we got in is for the first tick: torpedoes in
        flight, holes, health. Not what is made above, nor a round that was
        over before we arrived."""
        events = self.client.events
        past = max((i + 1 for i, e in enumerate(events) if e[0] == "restart"),
                   default=0)
        events[:] = [e for e in events[past:] if not (
            e[0] == "ship" and e[1].object_id in self.client.ships)]

    # -- the others ---------------------------------------------------------

    def _make(self, told: msg.ShipCreate):
        import Multiplayer.SpeciesToShip as species_to_ship
        self._remove(told.object_id)
        pShip = species_to_ship.CreateShip(told.species)
        if pShip is None:
            return                  # a class this install does not have
        pSet = self._set_of(told)
        name, again = told.name, 1
        while not App.IsNull(pSet.GetObject(name)):
            again += 1              # a wreck or a namesake still has it
            name = "%s %d" % (told.name, again)
        pSet.AddObjectToSet(pShip, name)
        pShip.SetHurtable(0)
        # Made on medium, as the original makes it: its player says nothing
        # of the level until it is changed. The engine's start on high.
        phasers = pShip.GetPhaserSystem()
        if phasers is not None:
            phasers.SetPowerLevel(App.PhaserSystem.PP_MEDIUM)
        if told.species == STARBASE:
            _no_shields(pShip)
        self.ships[told.object_id] = pShip
        switches.made(self, told.object_id, pShip, told.systems)
        self._damaged(pShip, told.systems)
        self._place(pShip, told)

    def _set_of(self, told):
        """The set of the region a ship is said to be in, else the one for
        between places: put in ours, one warping out as we join would be seen
        there. A region not loaded yet is left to warp.py, which loads it as
        it must (a station's script would make a station of its own) and
        moves the ship there."""
        if told.system == self.set.GetName():
            return self.set
        from engine.net.features import warp
        there = App.g_kSetManager.GetSet(told.system) if told.system else None
        return there or warp._region("")

    def _damaged(self, pShip, block):
        """The damage a ship already has when we first hear of it."""
        try:
            shape = ship_state.shape(pShip)
            health.apply(pShip, shape, ship_state.read_health(shape, block))
        except CodecError:
            pass                    # another install's ship: as it was made

    def _place(self, pShip, told: msg.ShipCreate):
        forward, up = msg.axes(told.rotation)
        pShip.SetTranslateXYZ(*told.position)
        pShip.AlignToVectors(_point(forward), _point(up))
        # Between updates the engine carries it on at what it was last told.
        pShip.SetVelocity(_point(tuple(c * told.speed for c in forward)))
        pShip.UpdateNodeOnly()

    def _remove(self, object_id):
        self._shapes.pop(object_id, None)
        pShip = self.ships.pop(object_id, None)
        if pShip is not None:
            pSet = pShip.GetContainingSet() or self.set    # it may have warped
            pSet.DeleteObjectFromSet(pShip.GetName())

    # -- damage and death -----------------------------------------------------

    def _ship(self, object_id):
        if object_id == self.own_id and self._back_at is None:
            return self.player_ship
        return self.ships.get(object_id)

    def _health(self, object_id, block):
        pShip = self._ship(object_id)
        if pShip is None:
            return
        shape = self._shapes.get(object_id)
        if shape is None:
            shape = self._shapes[object_id] = ship_state.shape(pShip)
        try:
            health.apply(pShip, shape, msg.parse_health(block, shape))
        except CodecError:
            pass                    # a block we cannot read changes nothing

    def _explode(self, object_id, seconds, now):
        from engine.appc import ship_death
        pShip = self._ship(object_id)
        if pShip is None:
            return
        ship_death.begin(pShip)
        if object_id == self.own_id:
            self._back_at = now + seconds + BACK_AFTER_S
            self._burning_until = now + seconds
            self.weapons.held.clear()
        else:                       # the engine takes it away when burnt out
            self.ships.pop(object_id)
            self._shapes.pop(object_id, None)

    def _come_back(self):
        self._shapes.pop(self.own_id, None)
        self.player_ship = self.new_ship()
        self.player_ship.SetHurtable(0)
        self._back_at, self._whole = None, None
        self._burning_until = float("-inf")
        self.weapons = weapons.Weapons(self)
        weapons.active = self.weapons
        self._spawn(self.own_id + NUMBER_STEP)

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

    def _spawn(self, ship_id=0):
        """Enter the match: a place in the region, and tell the host."""
        ship = self.player_ship
        radius = weapons.aim_radius(ship) * 1.25
        ship.RandomOrientation()
        ship.SetTranslateXYZ(*maps.free_place(self.set, radius, ship))
        self.player_ship.UpdateNodeOnly()
        position, forward, up, speed = self._pose()
        seat = self.client.settings.seat
        self.own_id = ship_id or msg.first_ship_id(seat)
        # Past all we were told of in our range, as the original numbers:
        # the starbase has the first player's first number.
        told = getattr(self.client, "highest", {}).get(seat)
        if told is not None and told >= self.own_id:
            self.own_id = told + NUMBER_STEP
        self.client.session.send(msg.create_ship(msg.ShipCreate(
            self.own_id, self.species, position,
            msg.quaternion(forward, up), speed, self.client.session.name,
            self.set.GetName(), seat=seat, player=self.client.player,
            systems=ship_state.fresh_systems(self.player_ship))))

    def _moved_sliders(self) -> list:
        """The power sliders the host has not been told of, three at most in
        one update. A new ship's are all news."""
        if self._sliders_of != self.own_id:
            self._sliders_of, self._sliders = self.own_id, {}
        have = health.subsystems(self.player_ship)
        now = ship_state.power_settings(self.player_ship, have)
        moved = [(place, byte) for place, byte in now.items()
                 if self._sliders.get(place) != byte][:3]
        self._sliders.update(moved)
        return moved

    def _tell(self, now, game_time):
        if now - self._sent < SEND_S:
            return
        self._sent = now
        position, forward, up, speed = self._pose()
        power = self._moved_sliders()
        if now - self._whole_sent >= WHOLE_S or self._whole is None:
            self._whole_sent, self._whole = now, position
            update = msg.state(self.own_id, game_time, forward, up, speed,
                               position=position, power=power)
        else:
            offset = tuple(a - b for a, b in zip(position, self._whole))
            update = msg.state(self.own_id, game_time, forward, up, speed,
                               offset=offset, power=power)
        self.client.session.send(update, reliable=False)

    # -- the tick ---------------------------------------------------------------

    def tick(self, now: float):
        """Take in what the host said, then say where we are."""
        events = self.client.update()
        if self._host_clock is None and self.client.settings is not None:
            self._host_clock = self.client.settings.game_time - now
        for event in events:
            features.event(self, event)
            if event[0] == "ship":
                if (event[1].object_id == self.own_id
                        and event[1].player is None):
                    # The host's own ship, heard of after we took its number:
                    # the host dropped ours, which goes in again.
                    self._spawn(self.own_id)
                if event[1].object_id != self.own_id:
                    self._make(event[1])
            elif event[0] == "moved":
                pShip = self.ships.get(event[1].object_id)
                if pShip is not None:
                    self._place(pShip, event[1])
            elif event[0] == "fire":
                self.weapons.heard(event[1])
            elif event[0] == "health":
                self._health(event[1], event[2])
            elif event[0] == "exploding":
                self._explode(event[1], event[2], now)
            elif event[0] == "gone":
                self._remove(event[1])
        if self.client.state != "in game":
            return
        # The host's clock: its settings' time, carried on by ours.
        game_time = now + self._host_clock
        # Runs on while our ship is lost or the round is over.
        features.call("watch", self, now)
        if not self.own_id:
            if self.may_enter is not None and not self.may_enter():
                return
            self._spawn()
        if self._back_at is not None:
            if (now >= self._back_at and self.new_ship is not None
                    and (self.may_return is None or self.may_return())):
                self._come_back()
            elif now < self._burning_until:
                self._tell(now, game_time)  # it drifts on, and is still seen
            return
        self._tell(now, game_time)
        self.weapons.tell()
        features.call("tick", self, now, game_time)

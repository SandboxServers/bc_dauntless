# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Held cannons in a match, as recorded games of the original have them.

With no target they fire straight ahead for as long as the button is down (the
engine holds nothing without a target). A change of target stops them until the
next press (the engine would go on, at the new one).
"""

#: [the ship that pressed, its target then], while the button is down.
_press = None
_saved = {}         # method name -> what the class itself held, or None
_player = None      # () -> the match's own ship


def _id(thing):
    return None if thing is None else thing.GetObjID()


def _pressing(method):
    def StartFiring(self, *args, **kwargs):
        global _press
        ship = self.GetParentShip()
        if ship is not None:
            _press = [ship.GetObjID(), _id(ship.GetTarget())]
        return method(self, *args, **kwargs)
    return StartFiring


def _letting_go(method):
    def StopFiring(self, *args, **kwargs):
        global _press
        ship = self.GetParentShip()
        if _press and ship is not None and ship.GetObjID() == _press[0]:
            _press = None
        return method(self, *args, **kwargs)
    return StopFiring


def started(world, mission):
    from engine.appc.weapon_subsystems import PulseWeaponSystem
    stopped()                           # asked of the class: never twice over
    for name, wrap in (("StartFiring", _pressing), ("StopFiring", _letting_go)):
        _saved[name] = PulseWeaponSystem.__dict__.get(name)
        setattr(PulseWeaponSystem, name, wrap(getattr(PulseWeaponSystem, name)))


def stopped():
    global _press
    from engine.appc.weapon_subsystems import PulseWeaponSystem
    for name, own in list(_saved.items()):
        if own is None:
            delattr(PulseWeaponSystem, name)
        else:
            setattr(PulseWeaponSystem, name, own)
    _saved.clear()
    _press = None


def tick(world, now, game_time):
    ship = world.player_ship
    if not _press or _press[0] != ship.GetObjID():
        return
    cannons = ship.GetPulseWeaponSystem()
    if _id(ship.GetTarget()) != _press[1]:
        cannons.StopFiring()
        return
    if _press[1] is not None:
        return                          # the engine fires at a target
    cloak = ship.GetCloakingSubsystem()
    if not cannons.IsOn() or (cloak is not None and cloak.IsTryingToCloak()):
        return
    for number in range(cannons.GetNumChildSubsystems()):
        cannon = cannons.GetChildSubsystem(number)
        if cannon.CanFire():
            cannon.Fire(None, None)

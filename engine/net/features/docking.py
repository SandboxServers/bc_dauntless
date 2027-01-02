# Written from OpenBC (GPL-3.0-or-later): its server's dock and the players' file
"""Docking at a host's Starbase 12.

Our own server repairs a ship that is stopped at the station's docking point,
and says so in the file it sends its players. Where that file has docking, the
game's own docking runs, as it does for the original's players:

* the flight in, Graff's greeting and the flight out are the game's;
* its repair is off: the health the host tells us is what repairs;
* torpedoes and probes are filled and the visible damage is taken off, which
  each game does for itself;
* the screen is not faded, and a ship lost on the way ends the cutscene.

Anywhere else the Dock button stays off at a host's starbase: docking would
repair us in our game alone.
"""

import logging

_log = logging.getLogger(__name__)
_replaced = {}          # (module, name) -> the game's own function
_docking = None         # (ship, set name) while the docking has the ship
_loads = {}             # ammunition number -> the starbase's stock before


def offer(repairs: bool):
    """The host's Starbase 12 is on the course menu. repairs: it repairs a
    ship at its dock."""
    import Actions.ShipScriptActions as actions
    import AI.Compound.DockWithStarbase as flight
    import Systems.Starbase12.Starbase12_S as starbase

    if not repairs:
        _replace(starbase, "SetupGraffSet", lambda game: _no_button)
        _replace(starbase, "ExitSet", lambda game: lambda *args: None)
        return
    _replace(starbase, "DockStarbase", lambda game: lambda: _dock(starbase, game))
    _replace(actions, "ReloadShip", _filled)
    _replace(flight, "SetupCutscene", _begun)
    _replace(flight, "FinishedUndocking", _ended)


def stopped():
    import App
    _let_go()
    for (module, name), function in _replaced.items():
        setattr(module, name, function)
    _replaced.clear()
    for number, load in _loads.items():
        App.g_kUtopiaModule.SetCurrentStarbaseTorpedoLoad(number, load)
    _loads.clear()


def tick(world, now, game_time):
    if _docking is not None and (world.player_ship is not _docking[0]
                                 or _docking[0].IsDying()):
        _let_go()


def _exploding(world, event):
    if event[1] == world.own_id:
        _let_go()


EVENTS = {"exploding": _exploding}


def _replace(module, name, ours):
    """ours: makes the replacement from the game's own function."""
    if (module, name) not in _replaced:
        _replaced[module, name] = getattr(module, name)
        setattr(module, name, ours(_replaced[module, name]))


def _no_button():
    import Bridge.BridgeUtils
    button = Bridge.BridgeUtils.GetDockButton()
    if button:
        button.SetDisabled()


def _dock(starbase, game):
    import App
    import MissionLib
    player = MissionLib.GetPlayer()
    tubes = player.GetTorpedoSystem() if player is not None else None
    if tubes is not None:               # the starbase has all we can carry
        stock = App.g_kUtopiaModule
        for number in range(tubes.GetNumAmmoTypes()):
            _loads.setdefault(number, stock.GetCurrentStarbaseTorpedoLoad(number))
            stock.SetCurrentStarbaseTorpedoLoad(number, -1)
    before = dict(vars(starbase))
    starbase.StarbaseRepairsEnabled(0)
    starbase.g_bFadeGraffEnd = 0
    try:
        game()
    finally:
        starbase.StarbaseRepairsEnabled(before.get("g_bRepairsEnabled", 1))
        if "g_bFadeGraffEnd" in before:
            starbase.g_bFadeGraffEnd = before["g_bFadeGraffEnd"]
        else:
            del starbase.g_bFadeGraffEnd


def _filled(game):
    def ReloadShip(action, ship_id):
        import App
        ship = App.ShipClass_Cast(App.TGObject_GetTGObjectPtr(ship_id))
        if ship is None:
            return 0                    # lost while Graff spoke
        ship.RemoveVisibleDamage()
        sensors = ship.GetSensorSubsystem()
        if sensors is not None and sensors.GetProperty() is not None:
            sensors.SetNumProbes(sensors.GetProperty().GetMaxProbes())
        game(action, ship_id)
        return 0
    return ReloadShip


def _begun(game):
    def SetupCutscene(ship, station):
        global _docking
        pSet = ship.GetContainingSet()
        _docking = (ship, pSet.GetName() if pSet is not None else "", station)
        return game(ship, station)
    return SetupCutscene


def _ended(game):
    def FinishedUndocking(ship, station, bridge, tactical):
        global _docking
        if _docking is None or _docking[0] is not ship:
            return None                 # already let go
        _docking = None
        return game(ship, station, bridge, tactical)
    return FinishedUndocking


def _let_go():
    """The docking will not finish: give back what it took."""
    global _docking
    if _docking is None:
        return
    import App
    import MissionLib
    import AI.Compound.DockWithStarbase as flight
    ship, set_name, station = _docking
    _docking = None
    try:
        for object_id, place in flight.g_kRestoreTranslateDict.pop(
                ship.GetObjID(), {}).items():
            body = App.ObjectClass_GetObjectByID(None, object_id)
            if body is not None:
                body.SetTranslate(place)
        scale = flight.g_dRestoreScaleDict.pop(ship.GetObjID(), None)
        if scale is not None:
            ship.SetScale(scale)
        MissionLib.EndCutscene(None)
        pSet = App.g_kSetManager.GetSet(set_name)
        if pSet is not None:
            if App.g_kSetManager.GetRenderedSet() is not pSet:
                App.g_kSetManager.MakeRenderedSet(set_name)
            if pSet.GetCamera("DockingCam"):
                pSet.DeleteCameraFromSet("DockingCam")
    except Exception:
        _log.exception("the docking's cutscene was not ended")

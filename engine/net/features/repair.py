# Written from OpenBC (GPL-3.0-or-later): its repair and event message docs, its server code
"""A repair order in a match: the click in the repair pane, told to the host.

The host repairs our ship, from its own list, so a click has to reach it:

    [11][class 0x10C][event 0x800076][source 0][our repair system][clicked]

Each system is named by our ship's id plus its part number. The host moves it
to the front of its list, or from under a team to the back; the engine does the
same to its own list for the pane.
"""

from engine.net import weapons
from engine.net.codec import Writer

OPCODE = 0x11
EVENT_CLASS, EVENT_CODE = 0x10C, 0x800076

_HANDLER = __name__ + ".on_priority"

_world = None
_mission = None


def priority(bay_id: int, system_id: int) -> bytes:
    return Writer().u8(OPCODE).i32(EVENT_CLASS).i32(EVENT_CODE).i32(0) \
        .i32(bay_id).i32(system_id).bytes()


def started(world, mission):
    import App
    global _world, _mission
    stopped()
    _world, _mission = world, mission
    App.g_kEventManager.AddBroadcastPythonFuncHandler(
        App.ET_REPAIR_INCREASE_PRIORITY, mission, _HANDLER)


def stopped():
    global _world, _mission
    if _mission is not None:
        import App
        App.g_kEventManager.RemoveBroadcastHandler(
            App.ET_REPAIR_INCREASE_PRIORITY, _mission, _HANDLER)
    _world = _mission = None


def on_priority(pObject, pEvent):
    world = _world
    if world is None or not world.own_id:
        return
    ship = world.player_ship
    ours, bay = ship.GetRepairSubsystem(), pEvent.GetDestination()
    clicked = pEvent.GetObjPtr()
    if ours is None or bay is None or clicked is None \
            or bay.GetObjID() != ours.GetObjID():
        return
    numbers = weapons.part_numbers(ship)
    at, of = numbers.get(ours.GetName()), numbers.get(clicked.GetName())
    if at and of:
        world.client.session.send(
            priority(world.own_id + at, world.own_id + of))

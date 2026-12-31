# Written from OpenBC (GPL-3.0-or-later): its health and death protocol docs
"""The host's word on a ship's systems, put on the engine's ship.

Only the host damages a ship of a match, so this is the one place its
condition, shields and batteries change for the worse.
"""

import App

#: A hull the host has not yet blown up stays above nothing: the engine would
#: otherwise start the death by itself.
_LAST_OF_A_HULL = 0.001


def subsystems(ship) -> dict:
    """name -> subsystem, the systems and everything under them."""
    out = {}

    def take(sub):
        out[sub.GetName()] = sub
        for i in range(sub.GetNumChildSubsystems()):
            take(sub.GetChildSubsystem(i))

    listed = ship.StartGetSubsystemMatch(App.CT_SHIP_SUBSYSTEM)
    while True:
        sub = ship.GetNextSubsystemMatch(listed)
        if sub is None:
            break
        take(sub)
    ship.EndGetSubsystemMatch(listed)
    return out


def apply(ship, shape, told):
    """shape: ship_state.shape(ship); told: messages.parse_health()."""
    have = subsystems(ship)
    hull = ship.GetHull()
    for one in told:
        kind, name, children = shape[one.index]
        for each, share in zip([name] + children,
                               [one.condition] + one.children):
            sub = have.get(each)
            if sub is None:
                continue
            if hull is not None and each == hull.GetName():
                share = max(share, _LAST_OF_A_HULL)
            if abs(sub.GetConditionPercentage() - share) > 1.0 / 255:
                sub.SetConditionPercentage(share)
        sub = have.get(name)
        if one.shields is not None:
            shields = ship.GetShields()
            for face, share in enumerate(one.shields):
                shields.SetCurShields(face, share * shields.GetMaxShields(face))
        if one.batteries is not None and sub is not None:
            sub.SetMainBatteryPower(one.batteries[0] * sub.GetMainBatteryLimit())
            sub.SetBackupBatteryPower(
                one.batteries[1] * sub.GetBackupBatteryLimit())
        if one.power is not None and hasattr(sub, "SetPowerPercentageWanted"):
            sub.SetPowerPercentageWanted(one.power)

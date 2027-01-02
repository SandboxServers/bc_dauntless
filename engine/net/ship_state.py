# Written from OpenBC (GPL-3.0-or-later): its ship scraper's rule
"""The systems block of a ship's create message, from the ship's own hardpoints.

A host checks this block against its data for the ship's class, so the order
and shape come from what the ship's hardpoint file put in its property set,
in the order LoadPropertySet added it: the top-level systems, each with its
emitters, tubes, beams or engines under it.
"""

from engine.appc import properties as p
from engine.net.codec import CodecError, Reader, Writer
from engine.net.messages import Health

_CHILDREN = (p.PhaserProperty, p.PulseWeaponProperty, p.TorpedoTubeProperty,
             p.EngineProperty)          # tractor beams are phasers by class
_TOP = (p.HullProperty, p.ShieldProperty, p.PowerProperty,
        p.RepairSubsystemProperty, p.SensorProperty, p.ImpulseEngineProperty,
        p.WarpEngineProperty, p.WeaponSystemProperty,
        p.CloakingSubsystemProperty)


def is_part(prop) -> bool:
    """Whether a property is a subsystem of the ship."""
    return isinstance(prop, _TOP + _CHILDREN)


def _kind(prop) -> str:
    for cls, kind in ((p.TractorBeamProperty, "tractor"),
                      (p.PhaserProperty, "phaser"),
                      (p.PulseWeaponProperty, "pulse"),
                      (p.TorpedoTubeProperty, "torpedo"),
                      (p.EngineProperty, "engine"),
                      (p.ShieldProperty, "shield"),
                      (p.PowerProperty, "power"),
                      (p.HullProperty, "hull"),
                      (p.CloakingSubsystemProperty, "cloak"),
                      (p.WeaponSystemProperty, "weapons"),
                      (p.ImpulseEngineProperty, "impulse"),
                      (p.WarpEngineProperty, "warp")):
        if isinstance(prop, cls):
            return kind
    return "powered"


def _parent_of(prop):
    """Which system an emitter, tube or engine belongs to."""
    if isinstance(prop, p.TractorBeamProperty):
        return p.WeaponSystemProperty.WST_TRACTOR
    if isinstance(prop, p.PhaserProperty):
        return p.WeaponSystemProperty.WST_PHASER
    if isinstance(prop, p.PulseWeaponProperty):
        return p.WeaponSystemProperty.WST_PULSE
    if isinstance(prop, p.TorpedoTubeProperty):
        return p.WeaponSystemProperty.WST_TORPEDO
    return "warp" if prop.GetEngineType() == p.EngineProperty.EP_WARP else "impulse"


def system_list(properties):
    """[(property, [child properties])] in the order the host expects."""
    tops, by_key, children = [], {}, []
    for prop in properties:
        if isinstance(prop, _CHILDREN):
            children.append(prop)
        elif isinstance(prop, _TOP):
            entry = (prop, [])
            tops.append(entry)
            if isinstance(prop, p.TorpedoSystemProperty):
                by_key[p.WeaponSystemProperty.WST_TORPEDO] = entry
            elif isinstance(prop, p.WeaponSystemProperty):
                by_key[prop.GetWeaponSystemType()] = entry
            elif isinstance(prop, p.ImpulseEngineProperty):
                by_key["impulse"] = entry
            elif isinstance(prop, p.WarpEngineProperty):
                by_key["warp"] = entry
    for prop in children:
        entry = by_key.get(_parent_of(prop))
        if entry:
            entry[1].append(prop)
    return tops


def ship_properties(ship):
    listed = ship.GetPropertySet().GetPropertyList()
    listed.TGBeginIteration()
    out = [listed.TGGetNext().GetProperty() for _ in range(listed.TGGetNumItems())]
    listed.TGDoneIterating()
    return out


def _kind_of(prop, children) -> str:
    """A system's wire form. A weapon system's is that of what it holds."""
    kind = _kind(prop)
    return _kind(children[0]) if children and kind == "weapons" else kind


def shape(ship):
    """[(kind, name, [child names])] in the order health is told in."""
    return [(_kind_of(prop, children), prop.GetName(),
             [c.GetName() for c in children])
            for prop, children in system_list(ship_properties(ship))]


def power_settings(ship, subsystems) -> dict:
    """{system's place: setting byte} of the systems that have a power slider.
    A byte is the setting over 125%: 204 is 100%, 255 is 125%.

    A system the alert level has taken down is left out: the engine also puts
    its slider at nothing, where the original only switches it off and leaves
    the slider, and the host has that from switches.py."""
    out = {}
    level = ship.GetAlertLevel()
    down = () if level == 2 else ("phaser", "torpedo", "pulse")
    if level == 0:
        down += ("shield",)
    for place, (kind, name, _) in enumerate(shape(ship)):
        system = subsystems.get(name)
        if kind in ("hull", "power") or not hasattr(system,
                                                    "GetPowerPercentageWanted"):
            continue
        wanted = system.GetPowerPercentageWanted()
        if kind in down and not wanted and not system.IsOn():
            continue
        share = wanted / 1.25
        out[place] = max(0, min(255, int(share * 255 + 0.5)))
    return out


def _systems(ship_shape, block: bytes):
    """A create message's systems block, one system at a time: (place, kind,
    name, condition bytes, battery bytes, shield face bytes, on, setting)."""
    r = Reader(block)
    for place, (kind, name, children) in enumerate(ship_shape):
        condition = r.raw(1 + len(children))
        on, setting, batteries, shields = True, None, None, None
        if kind == "power":
            batteries = r.raw(2)
        elif kind != "hull":
            on = r.u8() < 128
        if kind == "shield":
            shields = r.raw(6)
        elif kind in ("torpedo", "phaser", "tractor"):
            r.bit()
            setting = r.u8()
        elif kind in ("pulse", "cloak"):
            r.bit()
        yield place, kind, name, condition, batteries, shields, on, setting
    if r.left():
        raise CodecError("a systems block of some other ship")


def read_systems(ship_shape, block: bytes) -> list:
    """[(kind, name, on, setting)] of a create message's systems block.
    ship_shape: shape(ship). setting: the phaser level, the torpedo slot or
    the tractor mode, None for the rest. A system that is off tells its slider
    as a negative."""
    return [(kind, name, on, setting) for _, kind, name, _, _, _, on, setting
            in _systems(ship_shape, block)]


def read_health(ship_shape, block: bytes) -> list:
    """The damage a create message tells, as [messages.Health]: conditions,
    batteries and shield faces."""
    def shares(raw):
        return None if raw is None else tuple(b / 255.0 for b in raw)

    return [Health(place, condition[0] / 255.0, list(shares(condition[1:])),
                   batteries=shares(batteries), shields=shares(shields))
            for place, _, _, condition, batteries, shields, _, _
            in _systems(ship_shape, block)]


def fresh_systems(ship) -> bytes:
    """The block for a ship that has just been made: everything whole, sliders
    at 100%, cloak off, first torpedo kind, phasers on their normal setting."""
    w = Writer()
    for prop, children in system_list(ship_properties(ship)):
        for _ in range(1 + len(children)):
            w.u8(0xFF)
        kind = _kind_of(prop, children)
        if kind == "power":
            w.u8(0xFF).u8(0xFF)                 # both batteries full
            continue
        percent = -100 if kind == "cloak" else 100
        if kind not in ("hull", "shield"):
            w.u8(percent & 0xFF)
        if kind == "shield":
            w.u8(percent)
            for _ in range(6):
                w.u8(0xFF)
        elif kind == "torpedo":
            w.bit(False).u8(0)
        elif kind == "phaser":
            w.bit(False).u8(1)
        elif kind == "tractor":
            w.bit(False).u8(1)
        elif kind in ("pulse", "cloak"):
            w.bit(False)
    return w.bytes()

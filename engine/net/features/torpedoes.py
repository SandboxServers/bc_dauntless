"""Torpedoes turn as they do in the original's matches.

Measured on two original games and an original host, which writes down where
every torpedo is (photon, Cardassian and Klingon torpedoes): a torpedo turns
at most 1.5 x its script's MaxAngularAccel at launch, falling in a straight
line to nothing at 1.25 x its script's GuidanceLifetime. The engine's own rule
has the same shape with both factors 1, so a match scales the two numbers each
torpedo's script gives it. Single player is not measured and not changed.
"""

TURN = 1.5          # x MaxAngularAccel
GUIDANCE = 1.25     # x GuidanceLifetime
_SCALED = (("SetMaxAngularAccel", TURN), ("SetGuidanceLifetime", GUIDANCE))
_saved = {}         # method name -> what the class itself held, or None


def _scaled(method, factor):
    def set_scaled(self, value):
        return method(self, float(value) * factor)
    return set_scaled


def started(world, mission):
    from engine.appc.projectiles import Torpedo
    if _saved:
        return
    for name, factor in _SCALED:
        _saved[name] = Torpedo.__dict__.get(name)
        setattr(Torpedo, name, _scaled(getattr(Torpedo, name), factor))


def stopped():
    from engine.appc.projectiles import Torpedo
    for name, own in list(_saved.items()):
        if own is None:
            delattr(Torpedo, name)
        else:
            setattr(Torpedo, name, own)
    _saved.clear()

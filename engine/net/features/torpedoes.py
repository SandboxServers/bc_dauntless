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
    set_scaled.torpedoes_of_a_match = True
    return set_scaled


def _is_ours(method):
    return getattr(method, "torpedoes_of_a_match", False)


def started(world, mission):
    from engine.appc.projectiles import Torpedo
    for name, factor in _SCALED:
        method = getattr(Torpedo, name)
        if not _is_ours(method):        # asked of the class: never twice over
            _saved[name] = Torpedo.__dict__.get(name)
            setattr(Torpedo, name, _scaled(method, factor))


def stopped():
    from engine.appc.projectiles import Torpedo
    for name, own in list(_saved.items()):
        if _is_ours(getattr(Torpedo, name)):
            if own is None:
                delattr(Torpedo, name)
            else:
                setattr(Torpedo, name, own)
    _saved.clear()

"""A match's regions, laid out as everyone else has them.

A region is made by running its script, on every machine for itself, and the
others and the host have exactly what the script places. So while a match
makes one:

* the script's "random" numbers are those of the original game, which starts
  the same sequence from the script's seed on every machine;
* a free place is looked for as the original looks for it;
* nothing of the single-player system map is put on top.

And our own ship starts where the original's menus would put it (free_place).
"""
import contextlib
import math
import random
import struct

# What the original draws from the sequence while it turns a planet or an
# asteroid, and while it makes a sun (balls turned at random and spinning).
TURN_NUMBERS = 4
SUN_NUMBERS = 21
# A sun's size, for finding a free place, takes in its atmosphere and glow.
ATMOSPHERE = 125.0
SUN_SHELL = 1.0101633
# The size of the stock asteroid at scale 1: the ball around its whole model.
ASTEROID_BOUND = 0.74148


class Generator:
    """The original's random numbers (its C library's rand)."""
    state = 1

    def SetRandomSeed(self, seed):
        self.state = int(seed)

    def number(self):
        self.state = (self.state * 214013 + 2531011) & 0xFFFFFFFF
        return (self.state >> 16) & 0x7FFF

    def GetRandomNumber(self, limit):
        return self.number() % int(limit) if limit > 0 else 0

    def skip(self, count):
        for _ in range(count):
            self.number()

    def __getattr__(self, name):
        import App
        return getattr(_game_wrapper or App.g_kSystemWrapper, name)


_game_wrapper = None


def making(name):
    """What to make the region of this name inside: the multiplayer maps, and
    the single-player systems and Starbase 12 that a host may have too."""
    return as_the_original()


_warps_own = None       # the warp's change of set, as the engine has it


def started(world, mission):
    """A warp makes the region it goes to without asking us."""
    global _warps_own
    from engine.appc import warp
    if _warps_own is None:
        _warps_own = own = warp.ChangeRenderedSetAction._swap

        def swap(action):
            with as_the_original():
                own(action)
        warp.ChangeRenderedSetAction._swap = swap


def stopped():
    global _warps_own
    if _warps_own is not None:
        from engine.appc import warp
        warp.ChangeRenderedSetAction._swap = _warps_own
        _warps_own = None


def _size_in_the_way(body):
    """How far a body reaches, for finding a free place; 0: not in the way."""
    from engine.appc.objects import DamageableObject
    from engine.appc.planet import Planet, Sun
    if isinstance(body, Sun):
        return ((body.GetRadius() + (body.GetAtmosphereRadius() or ATMOSPHERE))
                * SUN_SHELL)
    if isinstance(body, (Planet, DamageableObject)):
        return body.GetRadius()
    return 0.0


def free_place(pSet, radius, but):
    """A place for a ship of this radius, as the game's own script finds one
    (MissionMenusShared.FindGoodLocation): up to 100 either side of the
    middle, and from the last of 50 tries on in one direction until free.
    but: the ship itself."""
    taken = []
    for body in list(pSet._objects.values()):
        size = 0.0 if body is but else _size_in_the_way(body)
        if size > 0.0:
            where = body.GetWorldLocation()
            taken.append(((where.x, where.y, where.z), size))

    def free(point):
        return all(math.dist(point, there) - size > radius
                   for there, size in taken)

    def anywhere():
        return tuple(float(random.randrange(-100, 100)) for _ in range(3))

    for _ in range(50):
        place = anywhere()
        if free(place):
            return place
    step = (0.0, 0.0, 0.0)
    while math.hypot(*step) <= 1.0:
        step = tuple(c / 10.0 for c in anywhere())
    while not free(place):
        place = tuple(a + b for a, b in zip(place, step))
    return place


def _single(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


@contextlib.contextmanager
def as_the_original():
    """Run region scripts inside this."""
    global _game_wrapper
    import App
    from engine.appc.sets import SetClass
    from engine.systems import region_hooks

    if _game_wrapper is not None:       # already inside
        yield
        return
    generator = Generator()
    sizes = {}                          # id(body) -> the size it takes up
    asteroids = []

    planet_create, sun_create = App.Planet_Create, App.Sun_Create
    rock_create = App.DamageableObject_Create
    empty_test = SetClass.IsLocationEmptyTG

    def turns(body):
        turn = body.RandomOrientation

        def random_orientation(*args):
            generator.skip(TURN_NUMBERS)
            return turn(*args)
        body.RandomOrientation = random_orientation

    def planet(*args):
        body = planet_create(*args)
        sizes[id(body)] = body.GetRadius()
        turns(body)
        return body

    def sun(radius, atmosphere=0.0, *args):
        body = sun_create(radius, atmosphere, *args)
        sizes[id(body)] = (radius + (atmosphere or ATMOSPHERE)) * SUN_SHELL
        generator.skip(SUN_NUMBERS)
        return body

    def asteroid(model):
        body = rock_create(model)
        if str(model) != "Asteroid":
            return body
        scale, set_scale = [1.0], body.SetScale

        def scaled(value):
            scale[0] = _single(value)
            set_scale(value)
        body.SetScale = scaled
        # The script looks for a free place before the original has worked
        # out the new size, so it looks for one that fits the unscaled rock.
        body.GetRadius = lambda: ASTEROID_BOUND
        sizes[id(body)] = lambda: scale[0] * ASTEROID_BOUND
        turns(body)
        asteroids.append(body)
        return body

    def is_empty(pSet, point, radius, flag=1):
        """Near in all three directions, and near as a ball."""
        here = (point.x, point.y, point.z)
        for body in pSet._objects.values():
            size = sizes.get(id(body))
            if size is None:
                continue
            if callable(size):
                size = size()
            where = body.GetWorldLocation()
            there = (where.x, where.y, where.z)
            if (max(max(abs(a - b) - size, 0.0)
                    for a, b in zip(here, there)) < radius
                    and math.dist(here, there) - size <= radius):
                return 0
        return 1

    _game_wrapper = App.g_kSystemWrapper
    try:
        App.g_kSystemWrapper = generator
        App.Planet_Create, App.Sun_Create = planet, sun
        App.DamageableObject_Create = asteroid
        SetClass.IsLocationEmptyTG = is_empty
        with region_hooks.as_shipped():
            yield
    finally:
        App.g_kSystemWrapper = _game_wrapper
        _game_wrapper = None
        App.Planet_Create, App.Sun_Create = planet_create, sun_create
        App.DamageableObject_Create = rock_create
        SetClass.IsLocationEmptyTG = empty_test
        for body in asteroids:          # their own size again
            body.__dict__.pop("GetRadius", None)
            body.__dict__.pop("SetScale", None)
            body.__dict__.pop("RandomOrientation", None)

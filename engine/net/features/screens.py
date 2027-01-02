"""The multiplayer screens: joining a server from the menu, and choosing the
ship for the next life. The screens themselves are panels in engine/ui; this
module ties them to the match.

Without a page to draw them on (tests, headless) no panel is registered and a
lost ship comes back in the same class, as before.
"""

import json

# Names a player reads, where the script's own name is not one.
_LABELS = {"BirdOfPrey": "Bird of Prey", "Vorcha": "Vor'cha",
           "CardHybrid": "Cardassian Hybrid", "KessokHeavy": "Kessok Heavy",
           "KessokLight": "Kessok Light"}

_choice = None          # the ship choice panel, once the page has one
_menu = None            # (join panel, pause menu), once there is a page


def flyable() -> list:
    """[(script name, label)] of the ships players can fly."""
    import Multiplayer.SpeciesToShip as species_to_ship
    scripts = [species_to_ship.GetScriptFromSpecies(i)
               for i in range(1, species_to_ship.MAX_FLYABLE_SHIPS)]
    return [(s, _LABELS.get(s, s)) for s in scripts]


def _remembered_file():
    from engine import paths
    return paths.cache_dir() / "net-join.json"


def remembered() -> dict:
    """What the join screen starts with: the last join, under what the
    environment says."""
    import os
    out = {"address": "127.0.0.1:22101", "name": "Player", "ship": "Galaxy"}
    try:
        stored = json.loads(_remembered_file().read_text(encoding="utf-8"))
        out.update({k: str(stored[k]) for k in out if stored.get(k)})
    except (OSError, ValueError, AttributeError):
        pass
    for key, variable in (("address", "DAUNTLESS_JOIN"),
                          ("name", "DAUNTLESS_PLAYER_NAME"),
                          ("ship", "DAUNTLESS_SHIP")):
        value = os.environ.get(variable, "").strip()
        if value:
            out[key] = value
    out["password"] = os.environ.get("DAUNTLESS_PASSWORD", "")
    return out


def remember(fields: dict):
    """Never the password."""
    kept = {k: fields[k] for k in ("address", "name", "ship")}
    try:
        path = _remembered_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept), encoding="utf-8")
    except OSError:
        pass                # a join must not fail for want of a memory


def register(registry, controller, pause):
    """Put both screens on the page. Returns (join panel, ship choice panel)."""
    global _choice, _menu
    from engine.net import browser, mission
    from engine.ui.join_server_panel import JoinServerPanel
    from engine.ui.ship_choice_panel import ShipChoicePanel

    def joined(client, script):
        mission.prepare(client, script)
        controller.swap_mission(mission.MODULE)
        pause.close()

    join = JoinServerPanel(connect=mission.connect, on_joined=joined,
                           ships=flyable, initial=remembered,
                           remember=remember, search=browser.Search)
    _choice = ShipChoicePanel(ships=flyable)
    registry.register(join)
    registry.register(_choice)
    _menu = (join, pause)
    return join, _choice


def host_lost(reason: str):
    """Out of the match and back to the join screen, saying why."""
    if _menu is None:
        return              # no page to say it on
    from engine.ui.join_server_panel import words
    join, pause = _menu
    if not pause.is_open:
        pause.toggle()
    join.open("Lost the connection to the server. " + words(reason))


# -- the next life ------------------------------------------------------------

def _script_of(species: int) -> str:
    import Multiplayer.SpeciesToShip as species_to_ship
    return species_to_ship.GetScriptFromSpecies(species)


def _lost(world, event):
    """("exploding", object id, seconds): ours, the first time we hear it."""
    if (_choice is not None and event[1] == world.own_id
            and world._back_at is None):
        _choice.open(_script_of(world.species))


EVENTS = {"exploding": _lost}


def _next_ship(pSet, script):
    import LoadBridge
    from engine.net import mission
    LoadBridge.Load("SovereignBridge" if script == "Sovereign"
                    else "GalaxyBridge")
    return mission.new_ship(pSet, script)


def _may_return(world) -> bool:
    """False while the player is still choosing; then the choice is taken."""
    if _choice is None:
        return True
    if _choice.is_open():
        return False
    script = _choice.take()
    if script:
        from engine.net import mission
        world.species = mission.species_of(script)
        world.new_ship = lambda: _next_ship(world.set, script)
    return True


def started(world, pMission):
    if _choice is not None:
        _choice.close()
    world.may_return = lambda: _may_return(world)


def stopped():
    if _choice is not None:
        _choice.close()

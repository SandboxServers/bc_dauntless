"""The multiplayer screens: joining a server from the menu, choosing side and
ship on entering a team match, and choosing them again for the next life. The screens themselves are panels in engine/ui; this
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
_asks = False           # the match was joined from the screen: ask for a side
_controller = None      # the host loop's, to change missions with
_before = None          # the mission the player was in before joining
HOME = "QuickBattle"    # where the game starts

# The team modes' sides, in the host's order (team 0, team 1).
_SIDES = {"Mission2": ("Team 1", "Team 2"),
          "Mission3": ("Federation", "Non-Federation"),
          "Mission5": ("Attackers", "Defenders")}


def flyable() -> list:
    """[(script name, label)] of the ships players can fly."""
    import Multiplayer.SpeciesToShip as species_to_ship
    scripts = [species_to_ship.GetScriptFromSpecies(i)
               for i in range(1, species_to_ship.MAX_FLYABLE_SHIPS)]
    return [(s, _LABELS.get(s, s)) for s in scripts]


def side_ships(rules: str, side: int) -> list:
    """The ships one side is offered. Only Federation against the rest
    (Mission3) keeps a side to its own, as the game's menu does."""
    ships = flyable()
    if rules != "Mission3":
        return ships
    import Multiplayer.SpeciesToShip as species_to_ship
    return [ship for species, ship in enumerate(ships, 1)
            if (species_to_ship.GetSideFromSpecies(species) == "Federation")
            == (side == 0)]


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
    global _choice, _menu, _controller
    _controller = controller
    from engine.net import browser, mission
    from engine.ui.join_server_panel import JoinServerPanel
    from engine.ui.ship_choice_panel import ShipChoicePanel

    def joined(client, script):
        global _asks, _before
        _asks = True
        _remember_mission()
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


def _remember_mission():
    """Before the first of a run of joins: another server is not "before"."""
    global _before
    from engine.net import mission
    session = getattr(_controller, "session", None)
    name = getattr(session, "mission_name", None)
    if name and name != mission.MODULE:
        _before = name


# -- leaving ------------------------------------------------------------------

def _leave_label() -> str:
    """The original's word on its button (Disconnect)."""
    import App
    database = App.g_kLocalizationManager.Load("data/TGL/Multiplayer.tgl")
    label = "Disconnect"
    if database.HasString("Exit Multiplayer"):
        label = str(database.GetString("Exit Multiplayer"))
    App.g_kLocalizationManager.Unload(database)
    return label


def leave_match():
    """Out of the match, to where the player was before; the menu stays up,
    as the original goes back to its multiplayer menu. Changing the mission
    says goodbye to the server."""
    _controller.swap_mission(_before or HOME)


def add_to_menu(menu):
    """The Esc menu's part in a match: a way out, and a title that does not
    say the game stands still."""
    from engine.net import mission
    menu.add_item(_leave_label(), "disconnect", leave_match,
                  shown=mission.running, after="join-server-open")
    alone = menu.title
    menu.title = lambda: "Multiplayer" if mission.running() else alone()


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
        _open_choice(world)


def _open_choice(world, entering=False) -> bool:
    """Ask which ship, and in a team match which side. True where a side is
    part of the question."""
    match = getattr(getattr(world, "client", None), "match", None)
    sides = _SIDES.get(match.mission) if match and match.team_mode else None
    lost = _script_of(world.species)
    if sides is None:
        _choice.open(lost, entering=entering)
        return False
    _choice.open(lost, sides=sides, side=match.team or 0, entering=entering,
                 lists=[side_ships(match.mission, n) for n in range(2)])
    return True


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
    _take_choice(world)
    return True


def _take_choice(world) -> str:
    """Tell the host the side chosen, and keep the ship chosen for the ship to
    come. Returns its script name, "" where none was."""
    from engine.net import mission
    from engine.net.features import match_flow
    side, script = _choice.take_side(), _choice.take()
    if side is not None:
        match_flow.choose_team(world.client, side)      # ahead of the ship
    if script:
        world.species = mission.species_of(script)
        world.new_ship = lambda: _next_ship(world.set, script)
    return script


def _may_enter(world) -> bool:
    """On entering a team match: no ship of ours until side and ship are
    chosen, nor between rounds."""
    if _choice.is_open() or world.client.match.over is not None:
        return False
    from engine.net import weapons
    world.may_enter = None
    flying = world.species
    if _take_choice(world) and world.species != flying:
        world.player_ship = world.new_ship()
        world.player_ship.SetHurtable(0)
    world.weapons = weapons.active = weapons.Weapons(world)
    return True


def started(world, pMission):
    global _asks
    asks, _asks = _asks, False
    if _choice is not None:
        _choice.close()
    world.may_return = lambda: _may_return(world)
    match = getattr(getattr(world, "client", None), "match", None)
    # A side named in the environment is a choice already made.
    if asks and _choice is not None and match is not None and match.team_mode:
        from engine.net.features import match_flow
        if match_flow.wanted_team() is None:
            _open_choice(world, entering=True)
            world.may_enter = lambda: _may_enter(world)


def stopped():
    if _choice is not None:
        _choice.close()

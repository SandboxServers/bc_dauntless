"""Every ship players can fly numbers its parts as the host does.

A wrong number names another system, and the host drops the shot: phasers told
as "Bridge" do no damage. Needs DAUNTLESS_TEST_SERVER_DIR for the host's data.
"""

import json
from pathlib import Path

import pytest

from engine.net import ship_state, weapons, world

from tests.integration.test_net_warp import SERVER_DIR, game   # noqa: F401


def _host_numbers(script):
    folder = Path(SERVER_DIR) / "data" / "vanilla-1.1" / "ships" / script.lower()
    out = {}

    def walk(node):
        if isinstance(node, dict):
            if "name" in node and "part" in node:
                out[node["name"]] = node["part"]
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                walk(child)

    for name in ("serialization.json", "subsystems.json"):
        walk(json.loads((folder / name).read_text()))
    return out


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_part_numbers_are_the_hosts(game):
    import loadspacehelper
    import Multiplayer.SpeciesToShip as species_to_ship

    region = world.load_region("Multi1")
    wrong = {}
    for i in range(1, species_to_ship.MAX_FLYABLE_SHIPS):
        script = species_to_ship.GetScriptFromSpecies(i)
        ship = loadspacehelper.CreateShip(script, region, "Ship %d" % i, "")
        ours, host = weapons.part_numbers(ship), _host_numbers(script)
        assert host, script
        bad = {n: (ours.get(n), p) for n, p in host.items() if ours.get(n) != p}
        if bad:
            wrong[script] = bad
    assert not wrong, {s: len(b) for s, b in wrong.items()}


@pytest.mark.skipif(not SERVER_DIR, reason="DAUNTLESS_TEST_SERVER_DIR not set")
def test_systems_are_in_the_hosts_order(game):
    """Health is told by place in this list, so it has to be the host's."""
    import loadspacehelper
    import Multiplayer.SpeciesToShip as species_to_ship

    region = world.load_region("Multi1")
    wrong = {}
    for i in range(1, species_to_ship.MAX_FLYABLE_SHIPS):
        script = species_to_ship.GetScriptFromSpecies(i)
        ship = loadspacehelper.CreateShip(script, region, "Ship %d" % i, "")
        told = json.loads((Path(SERVER_DIR) / "data" / "vanilla-1.1" / "ships"
                           / script.lower() / "serialization.json").read_text())
        host = [(s["name"], [c["name"] for c in s.get("children", [])])
                for s in told]
        ours = [(name, children)
                for _, name, children in ship_state.shape(ship)]
        if ours != host:
            wrong[script] = (ours, host)
    assert not wrong, sorted(wrong)

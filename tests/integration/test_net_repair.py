# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A click in the repair pane reaches the host, which runs the repairs."""
import pytest

import App
import loadspacehelper

from engine.core.game import Mission
from engine.net import features, weapons, world
from engine.net.features import repair

OWN = 0x3FFFFFFF


class _Session:
    def __init__(self):
        self.sent = []

    def send(self, payload, reliable=True):
        self.sent.append(payload)


class _Client:
    def __init__(self):
        self.session = _Session()


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Orders")
    mine = world.World.__new__(world.World)
    mine.player_ship = loadspacehelper.CreateShip("Vorcha", region, "Alpha", "")
    mine.client, mine.own_id = _Client(), OWN
    mine.other = loadspacehelper.CreateShip("Sovereign", region, "Beta", "")
    repair.started(mine, Mission())
    yield mine
    features.call("stopped")
    App.g_kSetManager.DeleteSet("Orders")


def _click(ship, name):
    """What the repair pane posts."""
    from engine.net import health
    event = App.TGObjPtrEvent_Create()
    event.SetEventType(App.ET_REPAIR_INCREASE_PRIORITY)
    event.SetDestination(ship.GetRepairSubsystem())
    event.SetObjPtr(health.subsystems(ship)[name])
    App.g_kEventManager.AddEvent(event)


def test_a_repair_order_is_told_to_the_host(match):
    _click(match.player_ship, "Aft Torpedo")

    numbers = weapons.part_numbers(match.player_ship)
    bay = match.player_ship.GetRepairSubsystem().GetName()
    # The bytes of an original client's order, but for the two systems.
    said = bytes.fromhex("110c0100007600800000000000")
    said += (OWN + numbers[bay]).to_bytes(4, "little")
    said += (OWN + numbers["Aft Torpedo"]).to_bytes(4, "little")
    assert match.client.session.sent == [said]


def test_nothing_is_told_of_another_ship_or_after_the_match(match):
    _click(match.other, "Phasers")
    features.call("stopped")
    _click(match.player_ship, "Aft Torpedo")
    assert match.client.session.sent == []

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What the host passes on of another player's ship is put on that ship."""
import pytest

import App
import loadspacehelper

from engine.net import features, messages as msg, weapons, world
from engine.net.client import Client

OTHER = 0x4003FFFF
OWN = 0x3FFFFFFF


class _Session:
    state, reason, player = "connected", "", 2

    def __init__(self):
        self.arrived, self.sent = [], []

    def update(self):
        out, self.arrived = self.arrived, []
        return out

    def send(self, payload, reliable=True):
        self.sent.append(payload)


@pytest.fixture
def match():
    region = App.SetClass_Create()
    App.g_kSetManager.AddSet(region, "Others")
    mine = world.World.__new__(world.World)
    mine.set = region
    mine.player_ship = loadspacehelper.CreateShip("Sovereign", region,
                                                  "Alpha", "")
    mine.player_ship.SetAlertLevel(App.ShipClass.RED_ALERT)
    other = loadspacehelper.CreateShip("Sovereign", region, "Beta", "")
    mine.client = Client(_Session(), None)
    mine.own_id, mine.ships, mine._back_at = OWN, {OTHER: other}, None
    mine._shapes = {}
    features.call("stopped")
    yield mine
    features.call("stopped")
    App.g_kSetManager.DeleteSet("Others")


def _hear(mine, *messages):
    mine.client.session.arrived.extend(messages)
    for event in mine.client.update():
        features.event(mine, event)
    features.call("watch", mine, 0.0)


def _id(ship, object_id, system):
    return object_id + weapons.part_numbers(ship)[system.GetName()]


def test_their_torpedo_type_is_taken(match):
    other = match.ships[OTHER]
    tubes = other.GetTorpedoSystem()
    assert tubes.GetCurrentAmmoTypeNumber() == 0
    _hear(match, msg.torpedo_type(_id(other, OTHER, tubes), 1))
    assert tubes.GetCurrentAmmoTypeNumber() == 1
    assert match.player_ship.GetTorpedoSystem().GetCurrentAmmoTypeNumber() == 0
    tube = tubes.GetChildSubsystem(0)
    assert tube.GetNumReady() == tube.GetMaxReady()

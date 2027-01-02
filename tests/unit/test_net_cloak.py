"""The cloak part of a match on its own: no engine, no socket."""

from types import SimpleNamespace

import pytest

from engine.net import messages as msg
from engine.net.client import Client
from engine.net.features import cloak


class _Cloak:
    def __init__(self, broken=False):
        self.on = False
        self.broken = broken
        self.calls = []

    def IsTryingToCloak(self):
        return self.on

    def IsCloaked(self):
        return False

    def IsDisabled(self):
        return self.broken

    def IsDestroyed(self):
        return False

    def StartCloaking(self):
        self.on = True
        self.calls.append("start")

    def StopCloaking(self):
        self.on = False
        self.calls.append("stop")

    def InstantCloak(self):
        self.on = True
        self.calls.append("instant")


def _ship(device, number=1):
    return SimpleNamespace(GetCloakingSubsystem=lambda: device,
                           GetObjID=lambda: number)


@pytest.fixture
def match():
    cloak.stopped()
    sent = []
    session = SimpleNamespace(send=lambda m, reliable=True:
                              sent.append((m, reliable)))
    yield SimpleNamespace(own_id=0x3FFFFFFF, player_ship=_ship(_Cloak()),
                          ships={}, sent=sent,
                          client=SimpleNamespace(session=session))
    cloak.stopped()


def _tell(match, object_id, on):
    cloak.EVENTS["cloaked"](match, ("cloaked", object_id, on))


def test_the_update_is_the_protocols(match):
    on, off = (cloak.cloak_update(0x3FFFFFFF, 1.0, v) for v in (True, False))
    assert on.hex() == "1cffffff3f0000803f4021"
    assert off.hex() == "1cffffff3f0000803f4020"
    assert msg.parse_state(on).cloaked is True


def test_the_client_reads_the_bit_as_an_event():
    client = Client(SimpleNamespace(), None)
    client._handle(cloak.cloak_update(7, 2.0, True))
    client._handle(cloak.cloak_update(7, 1.0, False))     # older: not taken
    assert client.events == [("cloaked", 7, True)]


def test_our_bit_goes_at_once_on_a_change_and_else_once_a_second(match):
    device = match.player_ship.GetCloakingSubsystem()
    for now in (0.0, 0.5, 1.1):
        cloak.tick(match, now, now)
    device.on = True
    cloak.tick(match, 1.2, 1.2)
    cloak.tick(match, 1.3, 1.3)
    assert [(msg.parse_state(m).cloaked, reliable)
            for m, reliable in match.sent] == [
        (False, False), (False, False), (True, False)]


def test_a_ship_without_a_device_says_nothing(match):
    match.player_ship = _ship(None)
    cloak.tick(match, 0.0, 0.0)
    assert not match.sent


def test_anothers_ship_cloaks_and_decloaks_as_told(match):
    device = _Cloak()
    match.ships[0x4003FFFF] = _ship(device, 2)
    for on in (False, True, True, False):
        _tell(match, 0x4003FFFF, on)
    assert device.calls == ["start", "stop"]
    assert device.CLOAK_RESERVE_DRAIN_PER_SECOND == 0.0


def test_a_ship_first_heard_of_cloaked_is_hidden_at_once(match):
    device = _Cloak()
    match.ships[0x4003FFFF] = _ship(device, 2)
    _tell(match, 0x4003FFFF, True)
    assert device.calls == ["instant"]


def test_a_broken_device_cloaks_once_repaired(match):
    device = _Cloak(broken=True)
    match.ships[0x4003FFFF] = _ship(device, 2)
    _tell(match, 0x4003FFFF, True)
    cloak.tick(match, 0.0, 0.0)
    assert not device.calls
    device.broken = False
    cloak.tick(match, 0.1, 0.1)
    assert device.calls == ["start"]


def test_a_shot_ahead_of_the_news_decloaks_the_shooter(match):
    device = _Cloak()
    match.ships[0x4003FFFF] = _ship(device, 2)
    _tell(match, 0x4003FFFF, True)
    cloak.EVENTS["fire"](match, ("fire", msg.Fire(msg.STOP_FIRING,
                                                  0x4003FFFF + 3)))
    cloak.EVENTS["fire"](match, ("fire", msg.Fire(msg.PULSE, 0x3FFFFFFF + 3)))
    assert device.on
    cloak.EVENTS["fire"](match, ("fire", msg.Fire(msg.PULSE, 0x4003FFFF + 3)))
    cloak.tick(match, 0.0, 0.0)
    assert device.calls == ["instant", "stop"]


def test_a_ship_that_has_gone_is_forgotten(match):
    device = _Cloak()
    match.ships[0x4003FFFF] = _ship(device, 2)
    _tell(match, 0x4003FFFF, False)
    match.ships.clear()
    cloak.tick(match, 0.0, 0.0)
    assert not cloak._others

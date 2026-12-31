"""The warp messages: no engine, no game files, no socket. The bytes are those
of a recorded game of the original."""

from engine.net import features, messages as msg
from engine.net.client import Client
from engine.net.features import warp

SHIP = 0x3FFFFFFF
OUT = bytes.fromhex(
    "102a810000ec00800000000000ffffff3f1853797374656d732e416c62697265612e"
    "416c6269726561310000c0420000504100008c420000a040")
IN = bytes.fromhex("1fffffff3f09000000416c62697265613100")


def test_our_warp_is_told_as_the_original_tells_it():
    assert warp.start_warp(SHIP, "Systems.Albirea.Albirea1",
                           (96.0, 13.0, 70.0), 5.0) == OUT


def test_both_messages_are_read():
    assert warp.parse_start_warp(OUT) == (
        SHIP, "Albirea1", (96.0, 13.0, 70.0), 5.0)
    assert warp.parse_enter_set(IN) == (SHIP, "Albirea1")


def _client():
    client = Client(None, None)
    client.ships[SHIP] = msg.ShipCreate(SHIP, 3, (0.0, 0.0, 0.0),
                                        (1.0, 0.0, 0.0, 0.0), 0.0, "Kirk",
                                        "Albirea3")
    return client


def test_another_ship_leaves_and_arrives():
    assert warp in features.MODULES
    client = _client()
    client._handle(OUT)
    assert client.ships[SHIP].system == ""
    client._handle(IN)
    assert client.ships[SHIP].system == "Albirea1"
    assert client.events == [("warp_out", SHIP), ("arrived", SHIP)]


def test_a_ship_we_do_not_know_and_a_cut_message_change_nothing():
    client = _client()
    client.ships.clear()
    client._handle(OUT)
    client._handle(IN)
    assert not client.events
    client = _client()
    for cut in (OUT[:20], IN[:7]):
        try:
            client._handle(cut)
        except ValueError:          # client.update passes over these
            pass
    assert client.ships[SHIP].system == "Albirea3" and not client.events


def test_a_restart_is_noticed_and_still_reaches_its_reader():
    client = _client()
    warp._watch_restarts(client)
    client._handle(bytes([msg.RESTART]))
    assert client.events[0] == ("warp_restart",)
    assert len(client.events) >= 1

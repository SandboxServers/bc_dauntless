"""The multiplayer protocol layer on its own: no engine, no game files, no
socket. Expected bytes are the protocol's published vectors and layouts."""

import random

import pytest

from engine import paths
from engine.net import cipher, file_check, messages as msg, name_hash
from engine.net.client import Client
from engine.net.codec import Reader, Writer, cf16_decode, cf16_encode
from engine.net.session import Session, split_packet


@pytest.mark.parametrize("plain, wire", [
    ("010000000000", "01D6FE17F186"),
    ("FF01030FC00000", "FFD7336138B35B"),
])
def test_cipher_vectors(plain, wire):
    assert cipher.encrypt(bytes.fromhex(plain)) == bytes.fromhex(wire)
    assert cipher.decrypt(bytes.fromhex(wire)) == bytes.fromhex(plain)


def _made_up_tables():
    made = random.Random(1)
    return tuple(bytes(made.sample(range(256), 256)) for _ in range(4))


TABLES = _made_up_tables()


def test_the_tables_are_found_by_their_shape_and_the_known_value(monkeypatch):
    monkeypatch.setattr(name_hash, "CHECK_VALUE",
                        name_hash.string_hash("60", TABLES))
    around = bytes(range(100)) * 7
    data = around + b"".join(TABLES) + around
    assert name_hash.find(data) == len(around)
    with pytest.raises(name_hash.TablesNotFound):
        name_hash.find(around + b"".join(TABLES[:3]) + around)


def test_a_program_without_the_tables_is_not_joined_with(tmp_path):
    (tmp_path / "stbc.exe").write_bytes(b"not the program" * 100)
    client = Client(Session("127.0.0.1", 1, "x"), tmp_path)
    with pytest.raises(name_hash.TablesNotFound, match="stbc.exe"):
        client.open()


def test_the_place_is_remembered_for_that_program(tmp_path, monkeypatch):
    monkeypatch.setattr(name_hash, "CHECK_VALUE",
                        name_hash.string_hash("60", TABLES))
    (tmp_path / "stbc.exe").write_bytes(b"ab" + b"".join(TABLES))
    cache = tmp_path / "place.json"
    assert name_hash.load(tmp_path, cache) == TABLES
    monkeypatch.setattr(name_hash, "find", lambda data: pytest.fail("searched"))
    assert name_hash.load(tmp_path, cache) == TABLES


def test_the_players_own_program_has_them():
    try:
        tables = name_hash.load(paths.game_root())
    except paths.PathsUnresolved:
        pytest.skip("no game here")
    assert name_hash.string_hash("App.pyc", tables) == 0x373EB677


def test_file_hash_leaves_out_the_compile_time():
    a = bytes(range(16))
    b = a[:4] + b"\xAA\xBB\xCC\xDD" + a[8:]
    assert file_check.file_hash(a) == file_check.file_hash(b)
    assert file_check.file_hash(a) != file_check.file_hash(a[:8] + a[8:][::-1])


def test_bits_share_a_byte_across_other_values():
    w = Writer().bit(True).u8(7).bit(False).bit(True)
    assert w.bytes() == bytes([0x65, 0x07])
    r = Reader(w.bytes())
    assert (r.bit(), r.u8(), r.bit(), r.bit()) == (True, 7, False, True)


def test_cf16_round_trip():
    assert cf16_encode(5.0) == 0x471B
    assert cf16_decode(0x471B) == pytest.approx(4.998, abs=1e-3)


def test_state_update_worked_example():
    m = msg.state(0x3FFFFFFF, 10.0, (0, 1, 0), (0, 0, 1), 5.0, position=(1, 2, 3))
    u = msg.parse_state(m)
    assert (u.object_id, u.game_time, u.position) == (0x3FFFFFFF, 10.0, (1, 2, 3))
    assert u.forward == (0, 1, 0) and u.up == (0, 0, 1)


def test_quaternion_keeps_the_axes():
    for forward, up in (((0, 1, 0), (0, 0, 1)), ((1, 0, 0), (0, 0, 1)),
                        ((0, -1, 0), (0, 0, -1)), ((0, 0, 1), (0, -1, 0))):
        got = msg.axes(msg.quaternion(forward, up))
        assert got[0] == pytest.approx(forward) and got[1] == pytest.approx(up)


def test_ship_create_round_trip():
    ship = msg.ShipCreate(0x4003FFFF, 5, (1.0, 2.0, 3.0), (1.0, 0.0, 0.0, 0.0),
                          0.0, "Kirk", "Multi1", seat=1, player=2,
                          systems=b"\xff\x02")
    assert msg.parse_create(msg.create_ship(ship)) == ship


def test_answer_to_a_file_check_comes_from_the_folder(tmp_path):
    ships = tmp_path / "scripts" / "Ships"
    (ships / "Hardpoints").mkdir(parents=True)
    (ships / "a.pyc").write_bytes(b"0123456789")
    (ships / "a.py").write_bytes(b"not asked for")
    (ships / "Hardpoints" / "b.pyc").write_bytes(b"abcdefgh")
    request = Writer().u8(0x20).u8(2)
    for text in (b"scripts/ships", b"*.pyc"):
        request.u16(len(text)).raw(text)
    r = Reader(file_check.answer(request.bit(True).bytes(), tmp_path, TABLES))
    assert (r.u8(), r.u8()) == (0x21, 2)
    assert r.u32() == name_hash.string_hash("scripts/ships", TABLES)
    assert r.u16() == 1
    assert (r.u32(), r.u32()) == (name_hash.string_hash("a.pyc", TABLES),
                                  file_check.file_hash(b"0123456789"))
    assert r.u8() == 1
    assert r.u32() == name_hash.string_hash("Hardpoints", TABLES)
    assert r.u16() == 1


def test_a_missing_folder_is_an_error_not_an_empty_answer(tmp_path):
    request = Writer().u8(0x20).u8(3)
    for text in (b"scripts/mainmenu", b"*.pyc"):
        request.u16(len(text)).raw(text)
    with pytest.raises(FileNotFoundError):
        file_check.answer(request.bit(False).bytes(), tmp_path, TABLES)


class _Wire:
    def __init__(self):
        self.sent = []

    def send(self, data):
        self.sent.append(cipher.decrypt(data))

    def recv(self, n):
        raise BlockingIOError

    def close(self):
        pass


def _connected():
    s = Session("127.0.0.1", 24100, "Kirk", clock=lambda: 0.0)
    s._sock, s._local_ip, s.state, s.player = _Wire(), bytes(4), "connected", 2
    return s


def _game(number, payload):
    flags = 0x8000 | (len(payload) + 5)
    return (bytes([0x32]) + flags.to_bytes(2, "little") +
            number.to_bytes(2, "little") + payload)


def test_reliable_messages_are_handled_once_and_in_order():
    s, got = _connected(), []
    for number, payload in ((1, b"b"), (0, b"a"), (0, b"a"), (2, b"c")):
        s._receive(_game(number, payload), got)
    assert got == [b"a", b"b", b"c"]


def test_a_long_message_goes_in_parts_and_comes_back_whole():
    s, r, got = _connected(), _connected(), []
    payload = bytes(range(256)) * 5
    s.send(payload)
    s._flush()
    for packet in s._sock.sent:
        assert len(packet) <= 512
        for message in split_packet(packet):
            r._receive(message, got)
    assert got == [payload]
    r._flush()
    for packet in r._sock.sent:
        for message in split_packet(packet):
            s._receive(message, got)
    assert not s._pending


def test_a_broken_packet_is_dropped():
    assert split_packet(b"\x01\x01\x32\x05") is None
    assert split_packet(b"\x01\x02\x02") is None


def test_weapon_messages_round_trip():
    from engine.net import messages as msg
    start = msg.parse_fire(msg.start_firing(0x40040013, 0x3FFFFFFF, (0.0, 0.5, 0.0)))
    assert (start.weapon, start.target) == (0x40040013, 0x3FFFFFFF)
    assert start.aim == pytest.approx((0.0, 0.5, 0.0), abs=0.01)
    assert msg.parse_fire(msg.stop_firing(0x40040013)).weapon == 0x40040013
    blind = msg.parse_fire(msg.torpedo(5, 2, (0.0, 1.0, 0.0)))
    assert (blind.weapon, blind.target) == (5, 0)
    aimed = msg.parse_fire(msg.torpedo(5, 2, (0.0, 1.0, 0.0), 9, (0.2, 0.0, 0.0)))
    assert aimed.target == 9 and aimed.aim == pytest.approx((0.2, 0.0, 0.0), abs=0.01)
    bolt = msg.parse_fire(msg.pulse(6, 2, (1.0, 0.0, 0.0), 9))
    assert (bolt.weapon, bolt.target) == (6, 9)


def test_health_goes_round_the_system_list_from_where_it_starts():
    from engine.net import messages as msg
    shape = [("hull", "Hull", []), ("shield", "Shields", []),
             ("phaser", "Phasers", ["P1", "P2"]), ("power", "Core", [])]
    w = Writer().u8(2)                          # from the phasers, round
    w.u8(255).u8(0).u8(127).bit(True).u8(80)    # phasers and their two banks
    w.u8(255).u8(255).u8(0)                     # core and batteries
    w.u8(51)                                    # hull
    w.u8(255).bit(False).raw(bytes([255, 0, 255, 255, 255, 255]))
    phasers, core, hull, shields = msg.parse_health(Reader(w.bytes()), shape)
    assert phasers.children == [0.0, 127 / 255] and phasers.power == 0.8
    assert core.batteries == (1.0, 0.0)
    assert (hull.index, hull.condition) == (0, 0.2)
    assert shields.power is None and shields.shields[1] == 0.0


@pytest.mark.parametrize("new_name", ["", "Kirk 2"])
@pytest.mark.parametrize("modem", [False, True])
@pytest.mark.parametrize("collisions", [False, True])
def test_every_setting_is_read_on_its_own(collisions, modem, new_name):
    w = Writer().u8(0).f32(12.5).bit(collisions).bit(modem).u8(3)
    w.u16(6).raw(b"Multi1").bit(bool(new_name))
    if new_name:
        w.i32(len(new_name)).raw(new_name.encode("utf-16-le"))
    told = msg.parse_settings(w.bytes())
    assert told == msg.Settings(12.5, collisions, 3, "Multi1", new_name)

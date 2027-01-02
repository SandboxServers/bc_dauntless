# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""Turned away at the door: the original host says so ahead of its connect
answer, and the original client acknowledges it all and says goodbye."""
import pytest

from engine.net import cipher
from engine.net.session import Session, split_packet


class _Line:
    def __init__(self):
        self.sent, self.waiting = [], []

    def send(self, data):
        self.sent.extend(split_packet(cipher.decrypt(data)))

    def recv(self, size):
        if not self.waiting:
            raise BlockingIOError
        return self.waiting.pop(0)

    def close(self):
        pass


def _low(kind, number, body):
    return bytes([kind, len(body) + 5, 0xC0]) + number.to_bytes(2, "little") + body


def _refused_by(*messages):
    session = Session("127.0.0.1", 22101, "Player", clock=lambda: 100.0)
    session._sock = line = _Line()
    session._local_ip = bytes([127, 0, 0, 1])
    session.state, session._low_number = "connecting", 1
    session._opened = session._connected_at = session._heard = 100.0
    line.waiting.append(cipher.encrypt(
        bytes([1, len(messages)]) + b"".join(messages)))
    session.update()
    return session, line.sent


@pytest.mark.parametrize("reason,words", [(3, "too many players"),
                                          (2, "wrong password")])
def test_the_goodbye_and_the_acknowledgements(reason, words):
    session, sent = _refused_by(
        bytes([1, 0, 0, 2]),                    # our connect, heard
        _low(0x04, 3, bytes([reason, 4])),      # refused, as player 4
        _low(0x00, 2, b"\x03\x7f\0\0\x01B\0\0\0"),
        _low(0x00, 1, b"\x02\x7f\0\0\x01A\0\0\0"),
        _low(0x03, 0, b"\x04"))                 # the connect answer, last

    assert (session.state, session.reason) == ("closed", "refused: " + words)
    assert sorted(m[:3] for m in sent if m[0] == 0x01) == [
        bytes([1, n, 0]) for n in range(4)]
    (goodbye,) = [m for m in sent if m[0] != 0x01]
    assert goodbye == _low(0x05, 1, b"\x04\x7f\0\0\x01")


def test_a_wrong_password_comes_without_a_connect_answer():
    session, sent = _refused_by(
        bytes([1, 0, 0, 2]),                    # our connect, heard
        _low(0x04, 0, bytes([2, 0xFF])))        # refused, as nobody

    assert (session.state, session.reason) == ("closed",
                                               "refused: wrong password")
    assert sorted(sent) == [bytes([1, 0, 0, 2]),
                            _low(0x05, 1, b"\xff\x7f\0\0\x01")]

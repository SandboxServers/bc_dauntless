# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""A line that stalls, goes quiet or outlives us: resend, keep-alive and
goodbye as the original's."""

from engine.net import cipher
from engine.net.session import Session, split_packet

STEP = 0.25


class _Line:
    """The socket of a session: what it sends, and what the host says."""

    def __init__(self, now):
        self.now, self.sent, self.waiting = now, [], []

    def send(self, data):
        for message in split_packet(cipher.decrypt(data)):
            self.sent.append((self.now[0], message))

    def recv(self, size):
        if not self.waiting:
            raise BlockingIOError
        return self.waiting.pop(0)

    def host_talks(self):
        self.waiting.append(cipher.encrypt(bytes([1, 1, 2])))

    def close(self):
        pass


def _connected():
    now = [100.0]
    session = Session("127.0.0.1", 22101, "Player", clock=lambda: now[0])
    session._sock = line = _Line(now)
    session._local_ip = bytes(4)
    session.state, session.player = "connected", 2
    session._heard = session._sent = now[0]
    return session, line, now


def _run(session, line, now, seconds, host=True):
    for _ in range(int(seconds / STEP)):
        now[0] += STEP
        if host and now[0] % 1.0 == 0.0:
            line.host_talks()
        session.update()


def _copies(line):
    return [at for at, m in line.sent if m[0] == 0x32]


def test_a_line_that_takes_no_answer_back_does_not_end_the_game():
    session, line, now = _connected()
    session.send(b"\x2chello")
    session.update()
    _run(session, line, now, 40)
    assert session.state == "connected"
    gaps = [b - a for a, b in zip(_copies(line), _copies(line)[1:])]
    assert gaps[:7] == [1.0, 2.0, 3.0, 4.0, 5.0, 1.0, 2.0]
    _run(session, line, now, 330)
    assert session.state == "connected"
    assert not session._pending         # given up after six minutes
    session.leave()
    assert line.sent[-1][1][0] == 0x05 and session.state == "closed"


def test_with_nothing_to_say_it_speaks_every_five_seconds():
    session, line, now = _connected()
    _run(session, line, now, 20)
    assert [at for at, m in line.sent] == [105.0, 110.0, 115.0, 120.0]
    assert {m for _, m in line.sent} == {b"\x02"}


def test_a_game_that_stood_still_too_long_says_goodbye_on_waking():
    session, line, now = _connected()
    _run(session, line, now, 2)
    now[0] += 60.0                      # the game stands still
    line.host_talks()                   # what had piled up
    woke, before = now[0], len(line.sent)
    session.update()
    while session.state == "connected":
        now[0] += STEP
        session.send(b"\x1cwhere we are", reliable=False)
        session.update()
    said = line.sent[before:]
    assert [m[0] for _, m in said] == [0x05]
    assert 1.8 <= said[0][0] - woke < 1.8 + 2 * STEP
    assert session.reason == "the connection timed out"


def test_a_shorter_stand_still_changes_nothing():
    session, line, now = _connected()
    now[0] += 36.0
    line.host_talks()
    session.update()
    _run(session, line, now, 5)
    assert session.state == "connected"


def test_a_woken_player_can_still_leave_by_hand():
    session, line, now = _connected()
    now[0] += 60.0
    session.update()
    session.leave()
    assert line.sent[-1][1][0] == 0x05 and session.reason == "left the game"

# Written from OpenBC (GPL-3.0-or-later): its connection docs, transport and test bot
"""One connection to a host: connect, identity, reliable and ordered delivery,
parts, acknowledgements, keepalive and goodbye. Game messages go in and out as
bytes; nothing here knows what they mean.

Never blocks: call update() every frame or so.
"""

import random
import socket
import time

from engine.net import cipher

PACKET_MAX = 512
PART_SIZE = 412                 # a part with its header, as stock sends
UNSPLIT_MAX = 480               # the longest message seen whole from stock
CONNECT_RETRY_S = 1.0
CONNECT_LIMIT_S = 30.0
# An unacknowledged message goes again after 1, 2, 3, 4 and 5 seconds, then 1
# again; after six minutes it is given up. It never ends the connection.
RESEND_STEP_S = 1.0
RESEND_LONGEST_S = 5.0
GIVE_UP_S = 360.0
QUIET_LIMIT_S = 5.0
SILENCE_LIMIT_S = 45.0
# A game that stood still past the silence limit has been dropped by the host
# without a word. The original says nothing on waking, then goodbye.
WAKE_GOODBYE_S = 1.8
INBOX_MAX = 512

T_IDENTITY, T_ACK, T_NOTHING, T_CONNECT = 0x00, 0x01, 0x02, 0x03
T_BOOT, T_GOODBYE, T_DISCONNECT, T_GAME = 0x04, 0x05, 0x06, 0x32

BOOT_REASONS = {1: "timed out", 2: "wrong password", 3: "too many players",
                4: "removed by the host", 5: "banned"}


def split_packet(data: bytes):
    """The transport messages of one decrypted packet, or None if it is broken."""
    if len(data) < 2:
        return None
    out, at = [], 2
    for _ in range(data[1]):
        if at >= len(data):
            return None
        kind = data[at]
        if kind == T_NOTHING:
            out.append(data[at:at + 1])
            at += 1
            continue
        if kind == T_ACK:
            length = 5 if at + 3 < len(data) and data[at + 3] & 1 else 4
        elif at + 2 >= len(data):
            return None
        elif kind == T_GAME:
            length = (data[at + 1] | (data[at + 2] << 8)) & 0x1FFF
        else:
            length = data[at + 1]
        if length < 3 or at + length > len(data):
            return None
        out.append(data[at:at + length])
        at += length
    return out


class Session:
    def __init__(self, host: str, port: int, name: str, password: str = "",
                 clock=time.monotonic):
        self.address = (socket.gethostbyname(host), port)
        self.name = name
        self.password = password
        self.state = "idle"         # idle, connecting, connected, closed
        self.reason = ""
        self._refused = ""          # why, while its packet is still read
        self.player = 0             # player number the host gave
        self.names = {}             # player number -> name, as introduced
        self.gone = set()           # numbers that have left since
        self._clock = clock
        self._sock = None
        self._out = []              # transport messages for the next packet
        self._pending = {}          # (low, number, part) -> [bytes, sent, wait, first]
        self._woke = None           # when we found we had been dropped
        self._game_number = 0
        self._low_number = 0
        self._expected = 0          # next game number due from the host
        self._inbox = {}            # number -> {"parts": {}, "count": n}
        self._opened = self._connected_at = self._sent = self._heard = 0.0

    # -- opening and closing ------------------------------------------------

    def open(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.connect(self.address)
        self._sock.setblocking(False)
        self._local_ip = socket.inet_aton(self._sock.getsockname()[0])
        self._key = random.randrange(1, 0x7FFFFFF)
        self.state = "connecting"
        now = self._clock()
        self._opened = self._heard = now
        self._send_connect(now)

    def close(self, reason: str):
        if self.state != "closed":
            self.state, self.reason = "closed", reason
            if self._sock:
                self._sock.close()
                self._sock = None

    def leave(self, reason: str = "left the game"):
        """Say goodbye and close."""
        if self._woke is not None:
            self._out, self._woke = [], None    # the goodbye alone
        # One refused at the door has no number yet, and says goodbye too.
        if self.state == "connected" or self._refused:
            number = self.player if self.state == "connected" else 0xFF
            self._queue_low(T_GOODBYE, bytes([number]) + self._local_ip)
            self._flush()
        self.close(reason)

    # -- sending --------------------------------------------------------------

    def rename(self, name: str):
        """The host gave us another name: say who we are again, as original
        clients do. A host that only relays would else keep the others on the
        name we came with."""
        if name == self.name:
            return
        self.name = name
        if self.state == "connected":
            self._queue_identity()

    def _queue_identity(self):
        self._queue_low(T_IDENTITY, bytes([self.player]) + self._local_ip +
                        self.name.encode("utf-16-le") + b"\0\0")

    def _send_connect(self, now):
        word = self.password.encode("utf-16-le") + b"\0\0"
        body = (bytes([0xC0, 0, 0]) + self._local_ip +
                self._key.to_bytes(4, "little") + word)
        self._queue(bytes([T_CONNECT, len(body) + 2]) + body)
        self._flush()
        self._low_number = 1        # this message was 0
        self._connected_at = now

    def _queue(self, message: bytes):
        size = 2 + sum(len(m) for m in self._out)
        # A receiver reads at most 32 messages from one packet.
        if size + len(message) > PACKET_MAX or len(self._out) >= 32:
            self._flush()
        self._out.append(message)

    def _flush(self):
        if self._woke is not None:
            self._out = []          # dropped: nothing but the goodbye
        if not self._out or self._sock is None:
            return
        first = 0xFF if self.state == "connecting" else self.player
        packet = bytes([first, len(self._out)]) + b"".join(self._out)
        self._out = []
        try:
            self._sock.send(cipher.encrypt(packet))
        except OSError:
            pass                    # nobody there: the timeouts end it
        self._sent = self._clock()

    def _queue_pending(self, key, message):
        now = self._clock()
        self._pending[key] = [message, now, RESEND_STEP_S, now]
        self._queue(message)

    def _queue_low(self, kind: int, body: bytes):
        number = self._low_number
        self._low_number = (number + 1) & 0xFFFF
        message = (bytes([kind, len(body) + 5, 0xC0]) +
                   number.to_bytes(2, "little") + body)
        self._queue_pending((True, number, -1), message)

    def send(self, payload: bytes, reliable: bool = True):
        """Queue one game message."""
        if self.state != "connected" or not payload:
            return
        if not reliable and len(payload) + 3 <= PACKET_MAX - 2:
            length = len(payload) + 3
            self._queue(bytes([T_GAME, length & 0xFF, length >> 8]) + payload)
            return
        number = self._game_number
        self._game_number = (number + 1) & 0xFFFF
        head = number.to_bytes(2, "little")
        if len(payload) + 5 <= UNSPLIT_MAX:
            flags = 0x8000 | (len(payload) + 5)
            self._queue_pending(
                (False, number, -1),
                bytes([T_GAME]) + flags.to_bytes(2, "little") + head + payload)
            return
        each = PART_SIZE - 6
        parts = (len(payload) + 1 + each - 1) // each
        at = 0
        for part in range(parts):
            extra = bytes([part, parts]) if part == 0 else bytes([part])
            piece = payload[at:at + PART_SIZE - 5 - len(extra)]
            at += len(piece)
            flags = 0xA000 | (5 + len(extra) + len(piece))
            self._queue_pending(
                (False, number, part),
                bytes([T_GAME]) + flags.to_bytes(2, "little") + head + extra + piece)

    def _ack(self, number: int, flags: int, part: int = 0):
        message = bytes([T_ACK]) + number.to_bytes(2, "little") + bytes([flags])
        self._queue(message + (bytes([part]) if flags & 1 else b""))

    # -- receiving ------------------------------------------------------------

    def update(self) -> list:
        """Read what has come, resend what is due, send what is queued.
        Returns the game messages that arrived, in the order to handle them."""
        got = []
        if self.state in ("idle", "closed"):
            return got
        now = self._clock()
        # The host drops whoever it has not heard for its silence limit, and
        # tells them nothing: only our own standing still shows it.
        if (self.state == "connected" and self._woke is None
                and now - self._sent > SILENCE_LIMIT_S):
            self._woke = now
        while self.state != "closed":
            try:
                data = self._sock.recv(2048)
            except BlockingIOError:
                break
            except OSError:
                break               # ICMP "nobody there" on a connected socket
            messages = split_packet(cipher.decrypt(data))
            if messages is None:
                continue
            self._heard = now
            for message in messages:
                if self.state == "closed":
                    break
                self._receive(message, got)
            # The original host refuses ahead of its connect answer, in one
            # packet: the goodbye goes once the packet has been read.
            if self._refused:
                self.leave(self._refused)
        if self.state == "closed":
            return got
        if self.state == "connecting":
            if now - self._opened > CONNECT_LIMIT_S:
                self.close("no answer from the host")
            elif now - self._connected_at >= CONNECT_RETRY_S:
                self._send_connect(now)
            return got
        if self._woke is not None:
            if now - self._woke >= WAKE_GOODBYE_S:
                self.leave("the connection timed out")
            return got
        if now - self._heard > SILENCE_LIMIT_S:
            self.close("the host went silent")
            return got
        for key, entry in list(self._pending.items()):
            message, sent, wait, first = entry
            if now - first >= GIVE_UP_S:
                del self._pending[key]
            elif now - sent >= wait:
                entry[1] = now
                entry[2] = (wait + RESEND_STEP_S if wait < RESEND_LONGEST_S
                            else RESEND_STEP_S)
                self._queue(message)
        self._flush()
        if now - self._sent >= QUIET_LIMIT_S:
            self._queue(bytes([T_NOTHING]))
            self._flush()
        return got

    def _receive(self, m: bytes, got: list):
        kind = m[0]
        if kind == T_NOTHING:
            return
        if kind == T_ACK:
            number = m[1] | (m[2] << 8)
            part = m[4] if m[3] & 1 else -1
            self._pending.pop((bool(m[3] & 2), number, part), None)
            return
        if kind == T_GAME:
            self._receive_game(m, got)
            return
        # [type][length][flags][number:u16][body]
        if len(m) < 5:
            return
        if m[2] & 0x80:
            self._ack(m[3] | (m[4] << 8), 0x02)
        body = m[5:]
        if kind == T_CONNECT and self.state == "connecting" and body:
            self.player = body[0]
            self.state = "connected"
            if not self._refused:       # the refused only say goodbye
                self._queue_identity()
        elif kind == T_IDENTITY and len(body) > 5:
            # [player][address:4][name utf-16]
            self.names[body[0]] = body[5:].decode("utf-16-le", "replace") \
                .split("\0")[0]
            self.gone.discard(body[0])      # a number used again
        elif kind == T_BOOT and len(body) >= 2:
            if body[1] == self.player or self.state == "connecting":
                why = BOOT_REASONS.get(body[0], "disconnected")
                if self.state == "connecting":
                    self._refused = "refused: " + why
                else:
                    self.leave("refused: " + why)
            else:
                self.gone.add(body[1])
        elif kind == T_DISCONNECT or (kind == T_GOODBYE and body and
                                      body[0] in (1, self.player)):
            self.close("the host closed the connection")
        elif kind == T_GOODBYE and body:
            self.gone.add(body[0])

    def _receive_game(self, m: bytes, got: list):
        flags = m[1] | (m[2] << 8)
        if not flags & 0x8000:
            got.append(m[3:])
            return
        number = m[3] | (m[4] << 8)
        behind = (self._expected - number) & 0xFFFF
        split = bool(flags & 0x2000)
        part = m[5] if split and len(m) > 5 else 0
        if 0 < behind < 0x8000:     # had it already: acknowledge, don't repeat
            self._ack(number, 1 if split else 0, part)
            return
        if ((number - self._expected) & 0xFFFF) >= INBOX_MAX:
            return                  # no room: unacknowledged, it comes again
        entry = self._inbox.setdefault(number, {"parts": {}, "count": None})
        if not split:
            entry["parts"], entry["count"] = {0: m[5:]}, 1
            self._ack(number, 0)
        else:
            if part == 0 and len(m) > 6:
                entry["count"], entry["parts"][0] = m[6], m[7:]
            else:
                entry["parts"][part] = m[6:]
            self._ack(number, 1, part)
        while True:
            entry = self._inbox.get(self._expected)
            if not entry or entry["count"] is None or \
                    any(i not in entry["parts"] for i in range(entry["count"])):
                break
            got.append(b"".join(entry["parts"][i] for i in range(entry["count"])))
            del self._inbox[self._expected]
            self._expected = (self._expected + 1) & 0xFFFF

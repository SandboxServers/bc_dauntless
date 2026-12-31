# Written from OpenBC (GPL-3.0-or-later): its server browser docs and GameSpy code
"""Finding servers: the game's own LAN search and internet list.

LAN: "\\status\\" is broadcast to UDP 22101-22201, and every server answers from
the port it plays on. Internet: a master server's TCP list (port 28900) gives
addresses, and each is asked "\\status\\" itself.

A Search does its work on a thread of its own, so the frame only ever reads
what has arrived. Nothing is sent until a Search is made.

Environment, for tests and private lists:
  DAUNTLESS_LAN_ADDRESS        where the LAN search goes (255.255.255.255)
  DAUNTLESS_LAN_PORTS          "22101-22201", or "24190,24191"
  DAUNTLESS_MASTERS            "host:port,host:port", tried in this order
  DAUNTLESS_NET_LOOPBACK_ONLY  refuse to send anywhere but 127.x.x.x
"""
import os
import re
import select
import socket
import threading
import time
from dataclasses import dataclass

QUERY = b"\\status\\"
GAME_NAME = "bcommander"
# GameSpy's key for this game, public in the open GameSpy implementations.
SECRET_KEY = b"Nm3aZ9"

LAN_ADDRESS = "255.255.255.255"
LAN_PORTS = tuple(range(22101, 22202))
# The community masters openbc-server announces itself to, on their list port.
# The first that gives a list is the one used.
MASTERS = tuple((host, 28900) for host in (
    "master.333networks.com", "master.errorist.eu", "master.gonespy.com",
    "master.newbiesplayground.net", "master-au.unrealarchive.org",
    "master.noccer.de", "master.eatsleeput.com", "master.frag-net.com",
    "master.exsurge.net"))

LAN_WAIT_S = 2.0
ANSWER_WAIT_S = 3.0
MASTER_WAIT_S = 5.0
MAX_SERVERS = 512
_MAX_LIST = 6 * 4096
_TEXT = 64


class NotLoopback(RuntimeError):
    """Something tried to send off this machine while that is forbidden."""


def loopback_only() -> bool:
    return bool(os.environ.get("DAUNTLESS_NET_LOOPBACK_ONLY", "").strip())


def _guard(host: str):
    """Before every send, connect and name lookup. A name is not looked up
    under the guard either: only a 127 address passes."""
    if loopback_only() and not re.fullmatch(r"127(\.\d{1,3}){3}", host):
        raise NotLoopback("not sending to %s: loopback only" % host)


def _ports(text: str) -> tuple:
    out = []
    for part in text.split(","):
        first, dash, last = part.strip().partition("-")
        out.extend(range(int(first), int(last if dash else first) + 1))
    return tuple(p for p in out if 0 < p < 65536)[:256]


def _masters(text: str) -> tuple:
    out = []
    for part in text.split(","):
        host, colon, port = part.strip().rpartition(":")
        if host and port.isdigit() and 0 < int(port) < 65536:
            out.append((host, int(port)))
    return tuple(out)


@dataclass(frozen=True)
class Settings:
    lan_address: str = LAN_ADDRESS
    lan_ports: tuple = LAN_PORTS
    masters: tuple = MASTERS
    lan_wait: float = LAN_WAIT_S
    answer_wait: float = ANSWER_WAIT_S
    master_wait: float = MASTER_WAIT_S

    @classmethod
    def from_environment(cls):
        given = {}
        for key, variable, read in (
                ("lan_address", "DAUNTLESS_LAN_ADDRESS", str),
                ("lan_ports", "DAUNTLESS_LAN_PORTS", _ports),
                ("masters", "DAUNTLESS_MASTERS", _masters)):
            text = os.environ.get(variable, "").strip()
            if text:
                try:
                    given[key] = read(text)
                except ValueError:
                    given[key] = ()         # never fall back to the real ones
        return cls(**given)


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    name: str
    type: str                   # the game type the list shows: "DM", "TDM"...
    system: str
    players: int
    max_players: int
    ping: int                   # milliseconds
    password: bool
    version: str
    state: str                  # "openplaying", "settings", "debriefing"
    time_limit: int
    frag_limit: int
    player_names: tuple

    @property
    def address(self) -> str:
        return "%s:%d" % (self.host, self.port)


# -- the wire -----------------------------------------------------------------

def validation(challenge: bytes, key: bytes = SECRET_KEY) -> bytes:
    """The answer to a master's "\\secure\\" challenge (GameSpy's gsmsalg)."""
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 255
        s[i], s[j] = s[j], s[i]
    a = b = 0
    out = bytearray()
    for c in challenge:
        a = (a + c + 1) & 255
        x = s[a]
        b = (b + x) & 255
        y = s[b]
        s[a], s[b] = y, x
        out.append(c ^ s[(x + y) & 255])
    out.extend(bytes(-len(out) % 3))
    alphabet = (b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                b"0123456789+/")
    coded = bytearray()
    for i in range(0, len(out), 3):
        n = int.from_bytes(out[i:i + 3], "big")
        coded.extend(alphabet[(n >> shift) & 63] for shift in (18, 12, 6, 0))
    return bytes(coded)


def fields(datagram: bytes) -> dict:
    """The \\key\\value pairs of an answer. Other people's text: control
    characters are dropped and lengths cut."""
    if not datagram.startswith(b"\\"):
        return {}
    parts = datagram.decode("latin-1").split("\\")[1:]
    return {k: "".join(c for c in v if c.isprintable())[:_TEXT]
            for k, v in zip(parts[::2], parts[1::2])}


def _number(text, otherwise: int) -> int:
    try:
        return max(-999999, min(999999, int(text)))
    except (TypeError, ValueError):
        return otherwise


def server(host: str, port: int, said: dict, ping: int):
    """A list entry from a server's fields; None until it has named itself."""
    if said.get("gamename") != GAME_NAME or "hostname" not in said:
        return None
    password = said.get("password") == "1"
    name = said["hostname"]
    if password and name.startswith("*"):       # the mark has its own column
        name = name[1:]
    names = []
    while len(names) < 32 and "player_%d" % len(names) in said:
        names.append(said["player_%d" % len(names)])
    return Server(
        host, port, name, said.get("mapname", ""), said.get("system", ""),
        _number(said.get("numplayers"), 0), _number(said.get("maxplayers"), 0),
        ping, password, said.get("gamever", ""), said.get("gamemode", ""),
        _number(said.get("timelimit"), -1), _number(said.get("fraglimit"), -1),
        tuple(names))


def listed(data: bytes):
    """[(host, port)] of a master's binary list; None if it is not one."""
    if data.endswith(b"\\final\\"):
        data = data[:-7]
    if len(data) % 6 and data.startswith(b"\\final\\"):   # end of its greeting
        data = data[7:]
    if len(data) % 6 or data.startswith(b"\\error\\"):
        return None
    out = []
    for i in range(0, len(data), 6):
        port = int.from_bytes(data[i + 4:i + 6], "big")
        # Never a broadcast, multicast or empty address on a list's say-so.
        if port and 0 < data[i] < 224:
            out.append((socket.inet_ntoa(data[i:i + 4]), port))
    return list(dict.fromkeys(out))[:MAX_SERVERS]


# -- searching ----------------------------------------------------------------

class Search:
    """One press of the LAN or Internet list, or of Refresh."""

    def __init__(self, kind: str, settings: Settings = None):
        if kind not in ("lan", "internet"):
            raise ValueError(kind)
        self.kind = kind
        self._settings = settings or Settings.from_environment()
        for host in ([self._settings.lan_address] if kind == "lan"
                     else [h for h, _ in self._settings.masters]):
            _guard(host)                # fails here, where the caller sees it
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._found: dict = {}
        self._status = "searching"
        self._refused = None
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="server-search")
        self._thread.start()

    def poll(self):
        """(servers so far, "searching" | "done" | "no list" | "failed")."""
        with self._lock:
            if self._refused is not None:
                raise self._refused
            return list(self._found.values()), self._status

    def stop(self):
        self._stopped.set()

    def join(self, timeout: float):
        self._thread.join(timeout)

    def _run(self):
        status = "done"
        try:
            if self.kind == "lan":
                s = self._settings
                self._ask([(s.lan_address, p) for p in s.lan_ports],
                          s.lan_wait, anyone=True)
            else:
                addresses = self._list()
                if addresses is None:
                    status = "no list"
                else:
                    self._ask(addresses, self._settings.answer_wait)
        except NotLoopback as error:
            with self._lock:
                self._refused = error
        except OSError:
            status = "failed"
        with self._lock:
            self._status = status

    def _list(self):
        for host, port in self._settings.masters:
            if self._stopped.is_set():
                break
            try:
                addresses = self._list_of(host, port)
            except OSError:
                continue
            if addresses is not None:
                return addresses
        return None

    def _list_of(self, host: str, port: int):
        """One master's list, or None if it did not give one."""
        _guard(host)
        ip = socket.gethostbyname(host)
        _guard(ip)
        until = time.monotonic() + self._settings.master_wait
        with socket.create_connection(
                (ip, port), timeout=self._settings.master_wait) as sock:
            sock.settimeout(0.1)
            data, asked, closed = b"", False, False
            while not closed and time.monotonic() < until:
                if self._stopped.is_set():
                    return None
                try:
                    part = sock.recv(4096)
                    closed = not part
                    data += part
                except socket.timeout:
                    continue
                if len(data) > _MAX_LIST:
                    return None
                if not asked:
                    challenge = re.search(rb"\\secure\\([^\\]{6})", data)
                    if challenge:
                        sock.sendall(
                            b"\\gamename\\bcommander\\validate\\"
                            + validation(challenge.group(1))
                            + b"\\final\\\\queryid\\1.1\\list\\cmp"
                            b"\\gamename\\bcommander\\final\\")
                        data, asked = data[challenge.end():], True
                        until = time.monotonic() + self._settings.master_wait
                elif (data.endswith(b"\\final\\")
                        and listed(data) is not None):
                    break
            if not asked:
                return None
            # A master that neither closes nor marks the end: what came.
            if not data and not closed:
                return None
            return listed(data)

    def _ask(self, targets: list, wait: float, anyone: bool = False):
        """Ask each target its status and take the answers for `wait` seconds.
        anyone: a broadcast, answered from any host on the port asked."""
        sent, said, pings = {}, {}, {}
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            if anyone:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

            def take(patience):
                if not select.select([sock], [], [], patience)[0]:
                    return False
                try:
                    data, (host, port) = sock.recvfrom(4096)
                except OSError:         # Windows: "nobody on that port"
                    return True
                since = sent.get(port if anyone else (host, port))
                key = (host, port)
                if since is None or (key not in said
                                     and len(said) >= MAX_SERVERS):
                    return True
                pings.setdefault(key, round((time.perf_counter() - since) * 1000))
                said.setdefault(key, {}).update(fields(data))
                entry = server(host, port, said[key], pings[key])
                if entry is not None:
                    with self._lock:
                        self._found[key] = entry
                return True

            last = time.perf_counter()
            for target in targets:
                if self._stopped.is_set():
                    return
                _guard(target[0])
                last = sent[target[1] if anyone else target] = time.perf_counter()
                try:
                    sock.sendto(QUERY, target)
                except OSError:
                    continue
                for _ in range(16):
                    if not take(0):
                        break
            while time.perf_counter() < last + wait and not self._stopped.is_set():
                take(0.05)

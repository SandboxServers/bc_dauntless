"""The "Join Server" screen: address, player name, password and ship, with the
LAN and Internet server lists to pick an address from. A list is searched only
when the player opens it (or presses Refresh), never on opening the screen.

It connects itself, so a refusal is shown on the screen and the running game is
left alone; only a join that succeeded changes the mission. While it is
connecting it pumps the connection from render_payload, which the host calls
once a frame for a visible panel, paused or not.
"""
from __future__ import annotations

import json
import time
from typing import Callable, Optional
from urllib.parse import unquote

from engine.ui.panel import Panel

JOIN_LIMIT_S = 45.6         # the original's wait
_FIELDS = ("address", "name", "password")
_TABS = ("direct", "lan", "internet")
_SORTS = {
    "name": lambda s: s.name.lower(), "type": lambda s: s.type.lower(),
    "players": lambda s: -s.players, "ping": lambda s: s.ping,
}
_REASONS = {
    "refused: wrong password": "The password is wrong.",
    "refused: too many players": "The server is full.",
    "refused: banned": "The server has banned you.",
    "refused: timed out": "The server says the connection timed out.",
    "refused: removed by the host": "The host removed you.",
    "no answer from the host": "No server answered at that address.",
    "the host went silent": "The server stopped answering.",
    "the host closed the connection": "The server closed the connection.",
}


def address_problem(address: str) -> str:
    """Why `address` cannot be an address, in words; "" when it can."""
    host, colon, port = address.partition(":")
    if not host:
        return "Enter the server's address, for example 192.168.1.20:22101."
    if colon and not (port.isascii() and port.isdigit()
                      and 0 < int(port) < 65536):
        return "The port after the colon must be a number from 1 to 65535."
    return ""


def list_words(kind: str, status: str, count: int) -> str:
    """The line under a server list."""
    found = "1 server" if count == 1 else "%d servers" % count
    if status == "searching":
        return "Searching\u2026 %s so far." % found
    if status == "no list":
        return "No server list could be fetched from the internet."
    if status == "failed":
        return "The search could not be sent. Is a network connected?"
    if count:
        return found + " found."
    return ("No servers answered on this network." if kind == "lan"
            else "No listed server answered.")


def _limit(value: int) -> str:
    return str(value) if value > 0 else "none"


def row(server) -> dict:
    """What the page shows of one server."""
    frags = server.frag_limit           # 10000 and more: a limit of points
    detail = "Time limit %s, %s limit %s" % (
        _limit(server.time_limit), "score" if frags >= 10000 else "frag",
        _limit(frags // 10000 if frags >= 10000 else frags))
    detail += {"settings": ", in the lobby",
               "debriefing": ", between rounds"}.get(server.state, "")
    if server.player_names:
        detail += ". " + ", ".join(server.player_names)
    return {"id": server.address, "name": server.name, "type": server.type,
            "map": server.system, "ping": server.ping,
            "players": "%d/%d" % (server.players, server.max_players),
            "password": server.password, "version": server.version,
            "detail": detail}


def words(reason: str) -> str:
    """The client's reason for closing, as a sentence."""
    known = _REASONS.get(reason)
    if known:
        return known
    if reason.startswith("refused: this file differs:"):
        return ("The server's file check failed. This file of your game "
                "differs: " + reason.split(":", 2)[2].strip())
    if reason.startswith("refused: the host runs version"):
        return ("The server runs a different game version: "
                + reason[len("refused: the host runs version"):].strip())
    reason = reason or "the connection closed"
    return reason[0].upper() + reason[1:] + "."


class JoinServerPanel(Panel):
    def __init__(self, *, connect: Callable, on_joined: Callable,
                 ships: Callable, initial: Callable,
                 remember: Optional[Callable] = None,
                 search: Optional[Callable] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        """connect(address, name, password) returns an opened client;
        on_joined(client, ship script) gets it once it is in the game;
        search("lan" or "internet") returns a running engine.net.browser
        search, and without it there are no lists."""
        super().__init__()
        self._visible = False
        self._connect = connect
        self._on_joined = on_joined
        self._ships = ships
        self._initial = initial
        self._remember = remember
        self._clock = clock
        self._search_for = search
        self._search = None
        self._tab = "direct"
        self._sort = "ping"
        self._client = None
        self._until = 0.0
        self._error = ""
        self._fields: dict = {}
        self._last_pushed: Optional[str] = None

    @property
    def name(self) -> str:
        return "join-server"

    def is_open(self) -> bool:
        return self.visible

    @property
    def connecting(self) -> bool:
        return self._client is not None

    @property
    def error(self) -> str:
        return self._error

    def open(self, error: str = "") -> None:
        if not self._fields:
            self._fields = dict(self._initial())
        self._error = error
        self._tab = "direct"
        self.visible = True

    def close(self) -> None:
        """Also gives up a connection still being made."""
        if self._client is not None:
            client, self._client = self._client, None
            client.leave()
        self._stop_search()
        self.visible = False

    def handle_key_esc(self) -> None:
        self.dispatch_event("cancel")

    def dispatch_event(self, action: str) -> bool:
        if action == "cancel":
            if self.connecting:         # the first Cancel stops the attempt
                self._client.leave()
                self._client = None
            else:
                self.close()
            return True
        if action == "join":
            if self.visible and not self.connecting:
                self._start()
            return True
        if action.startswith("set:"):
            field, _, value = action[4:].partition(":")
            if field not in _FIELDS:
                return False
            if not self.connecting:
                self._fields[field] = unquote(value)
            return True
        if action.startswith("tab:"):
            if action[4:] not in _TABS or self._search_for is None:
                return False
            if not self.connecting and action[4:] != self._tab:
                self._tab = action[4:]
                self._start_search()
            return True
        if action == "refresh":
            if not self.connecting:
                self._start_search()
            return True
        if action.startswith("sort:"):
            if action[5:] not in _SORTS:
                return False
            self._sort = action[5:]
            return True
        if action.startswith("pick:"):
            if not self.connecting and any(
                    s.address == action[5:] for s in self._servers()[0]):
                self._fields["address"] = action[5:]
                self._error = ""
            return True
        if action.startswith("ship:"):
            if not self.connecting:
                self._fields["ship"] = action[5:]
            return True
        return False

    def _stop_search(self) -> None:
        if self._search is not None:
            self._search.stop()
            self._search = None

    def _start_search(self) -> None:
        self._stop_search()
        if self.visible and self._tab != "direct":
            self._search = self._search_for(self._tab)

    def _servers(self):
        return self._search.poll() if self._search is not None else ([], "done")

    def _browse(self) -> Optional[dict]:
        if self._search_for is None:
            return None
        servers, status = self._servers()
        if status == "searching":
            # The host loop seldom lets go of the interpreter, which starves
            # the search's thread: slow lists and doubled pings.
            time.sleep(0.004)
        servers.sort(key=lambda s: (_SORTS[self._sort](s), s.ping, s.address))
        return {"tab": self._tab, "sort": self._sort,
                "rows": [row(s) for s in servers],
                "status": "" if self._tab == "direct" else
                          list_words(self._tab, status, len(servers))}

    def _start(self) -> None:
        self._error = ""
        address = self._fields.get("address", "").strip()
        name = self._fields.get("name", "").strip()
        ship = self._fields.get("ship", "")
        problem = address_problem(address)
        if not problem and not name:
            problem = "Enter a player name."
        if not problem and ship not in [s for s, _ in self._ships()]:
            problem = "Choose a ship."
        if problem:
            self._error = problem
            return
        try:
            self._client = self._connect(address, name,
                                         self._fields.get("password", ""))
        except OSError:
            self._error = ("Could not reach %s. Check the address."
                           % address)
            return
        except RuntimeError as error:
            self._error = str(error)
            return
        self._until = self._clock() + JOIN_LIMIT_S
        if self._remember is not None:
            self._remember(dict(self._fields, address=address, name=name))

    def _pump(self) -> None:
        client = self._client
        # Kept for the world: what came with the host's settings is news to it.
        client.events = client.update()
        if client.state == "in game":
            self._client = None
            self._stop_search()
            self.visible = False
            self._on_joined(client, self._fields["ship"])
        elif client.state == "closed":
            self._client = None
            self._error = words(client.reason)
        elif self._clock() > self._until:
            client.leave()
            self._client = None
            self._error = "The server did not let you in within %d seconds." \
                % int(JOIN_LIMIT_S)

    def invalidate(self) -> None:
        super().invalidate()
        self._last_pushed = None

    def render_payload(self) -> Optional[str]:
        if self.connecting:
            self._pump()
        if not self.visible:
            script = "setJoinServer(null);"
        else:
            script = "setJoinServer(%s);" % json.dumps({
                "address": self._fields.get("address", ""),
                "name": self._fields.get("name", ""),
                "password": self._fields.get("password", ""),
                "ship": self._fields.get("ship", ""),
                "ships": self._ships(),
                "connecting": self.connecting,
                "error": self._error,
                "browse": self._browse(),
            })
        if script == self._last_pushed:
            return None
        self._last_pushed = script
        return script

# Written from OpenBC (GPL-3.0-or-later): its protocol docs and server code
"""Chat and team chat, and the notices of players who come and go.

    [2C|2D][player i32][len u16][text]        chat, team chat
    [17][class 0x866][event 0x8000F1][source][target][player u8]    joined
    [18][len i32][name]                       left

The host sends our own lines back to us, so nothing is shown before it does.
As in the original: ] opens chat to all, \\ team chat, 80 characters a line.
The texts around names are the game's own (data/TGL/Multiplayer.tgl).

The lines are kept on the client (client.chat_lines) from the moment it
connects; ChatPanel draws them with the input field over the game.
"""

import json
import time
from urllib.parse import unquote

from engine.net import messages as msg
from engine.net.codec import Reader
from engine.ui.panel import Panel

PLAYER_LIST = 0x17
NEW_PLAYER_EVENT = 0x008000F1
HOST_PLAYER = 1             # the host's own lines; it is not introduced

MAX_CHARS = 80              # what the game's input line takes
SHOWN = 6                   # lines on screen
SHOWN_TYPING = 12           # and while typing
STAYS_S = 10.0
KEPT = 50

# GLFW's codes: the engine's table of keys has no name for the backslash.
KEY_CHAT, KEY_TEAM_CHAT = 93, 92           # ] and \

_client = None              # the match's, while in one


def _texts(key: str, fallback: str) -> str:
    """A string of the game's multiplayer texts, or ours where there is none."""
    try:
        import App
        database = App.g_kLocalizationManager.Load("data/TGL/Multiplayer.tgl")
        try:
            if database.HasString(key):
                return str(database.GetString(key))
        finally:
            App.g_kLocalizationManager.Unload(database)
    except Exception:
        pass                # no game files: the chat still works
    return fallback


def _named(template: str, name: str) -> str:
    return template.replace("%s", name, 1)


def _add(client, kind: str, text: str):
    lines = getattr(client, "chat_lines", None)
    if lines is None:
        lines = client.chat_lines = []
    lines.append((time.monotonic(), kind, text))
    del lines[:-KEPT]


def _name(client, player: int) -> str:
    name = client.players.get(player)
    if name:
        return name
    return "Server" if player == HOST_PLAYER else "Player %d" % player


def _read_chat(client, m: bytes):
    player, text = msg.parse_chat(m)
    team = m[0] == msg.TEAM_CHAT
    client.chat.append((player, text, team))
    _add(client, "team" if team else "chat",
         "%s: %s" % (_name(client, player), text))


def _read_joined(client, m: bytes):
    client.events.append(("message", m))        # others may read the list too
    r = Reader(m[1:])
    r.i32()
    if r.i32() != NEW_PLAYER_EVENT:
        return
    r.i32()
    r.i32()
    player = r.u8()
    if player == client.player:
        return
    _add(client, "notice", _named(
        _texts("New Player", "%s joined."),
        _name(client, player)))


def _read_left(client, m: bytes):
    client.events.append(("message", m))
    r = Reader(m[1:])
    name = r.raw(r.i32()).decode("latin-1").rstrip("\0")
    _add(client, "notice", _named(
        _texts("Delete Player", "%s left."), name))


MESSAGES = {msg.CHAT: _read_chat, msg.TEAM_CHAT: _read_chat,
            PLAYER_LIST: _read_joined, msg.PLAYER_LEFT: _read_left}


def started(world, mission):
    global _client
    _client = world.client


def stopped():
    global _client
    _client = None


def send(client, text: str, team: bool = False) -> bool:
    text = "".join(c for c in text if c.isprintable()).strip()[:MAX_CHARS]
    if not text or client is None or client.state != "in game":
        return False
    client.session.send(msg.chat(client.player, text, team))
    return True


def _pressed(key: int) -> bool:
    from engine import host_io
    return host_io.key_pressed(key)


def _capture_active() -> bool:
    from engine import host_io
    return host_io.key_capture_active()


class ChatPanel(Panel):
    """The chat lines and the input field, in a match only."""

    def __init__(self):
        super().__init__()
        self._typing = None         # None, or whether to the team
        self._held = False          # the field has had the keyboard
        self._last = "null"

    @property
    def name(self) -> str:
        return "net-chat"

    @property
    def visible(self) -> bool:
        return _client is not None

    def is_open(self) -> bool:
        """True while a line is being typed (text capture asks)."""
        return self._typing is not None

    def open(self, team: bool):
        if _client is not None:
            self._typing, self._held = team, False

    def close(self):
        self._typing = None

    def dispatch_event(self, action: str) -> bool:
        if action.startswith("send:"):
            if self._typing is not None:
                send(_client, unquote(action[len("send:"):]), self._typing)
            self.close()
            return True
        if action == "close":
            self.close()
            return True
        return False

    def invalidate(self):
        self._last = None

    def _state(self):
        if _client is None:
            return None
        if self._typing is None:
            if _pressed(KEY_CHAT):
                self.open(False)
            elif _pressed(KEY_TEAM_CHAT):
                self.open(True)
        elif _capture_active():
            self._held = True
        elif self._held:
            self.close()            # a click on the game took the keyboard back
        lines = getattr(_client, "chat_lines", [])
        entry = None
        if self._typing is None:
            since = time.monotonic() - STAYS_S
            lines = [line for line in lines if line[0] >= since][-SHOWN:]
        else:
            lines = lines[-SHOWN_TYPING:]
            entry = {"label": _texts("Team Chat", "To team:") if self._typing
                     else _texts("Chat", "To all:"), "max": MAX_CHARS}
        return {"lines": [{"kind": k, "text": t} for _, k, t in lines],
                "input": entry}

    def render_payload(self):
        state = json.dumps(self._state())
        if _client is None:
            self._typing = None
        if state == self._last:
            return None
        self._last = state
        return "window.setNetChat&&setNetChat(%s)" % state

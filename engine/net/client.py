# Written from OpenBC (GPL-3.0-or-later): its protocol docs and test bot
"""A player's side of a match: join, know who and what is there, say where our
own ship is. Nothing here touches the engine; engine.net.world does that.

join: connect -> file check (hashed from the player's own game folder) ->
settings -> ready -> match settings -> in the game.
"""

from engine.net import features, file_check, messages as msg, name_hash
from engine.net.codec import CodecError, Reader
from engine.net.session import Session


class Client:
    def __init__(self, session: Session, game_root, cache=None):
        self.session = session
        self.cache = cache          # remembers where the name tables are
        self.tables = None
        self.game_root = game_root
        self.state = "connecting"   # connecting, joining, in game, closed
        self.reason = ""
        self.declined_file = False  # the host's script file, not yet let in
        self.settings = None
        self.system_index = 0       # the match's star system, 1-9
        self.players = getattr(session, "names", {})  # player number -> name
        self.ships = {}             # object id -> msg.ShipCreate, as last told
        self.wrecks = {}            # and of those burning: they still move
        self.highest = {}           # seat's range -> highest object id told of
        self.chat = []              # (player, text, team only)
        self._whole = {}            # object id -> last whole position
        self._heard = {}            # (object id, field) -> game time taken
        self.events = []            # ("ship"|"moved"|"gone"|"message", ...)

    @property
    def player(self):
        return self.session.player

    def open(self):
        """Raises name_hash.TablesNotFound, before anything is sent, where the
        game folder's program cannot answer a file check."""
        self.tables = name_hash.load(self.game_root, self.cache)
        self.session.open()

    def leave(self):
        self.session.leave()
        self._closed()

    def _closed(self):
        self.state = "closed"
        # Disconnected for turning the host's file down: it cannot do without.
        if self.declined_file and self.session.reason == "refused: disconnected":
            self.reason = features.host_file.REFUSAL
        self.reason = self.reason or self.session.reason

    def update(self) -> list:
        """Pump the connection. Returns what happened since the last call."""
        for message in self.session.update():
            if self.state == "closed":
                break
            try:
                self._handle(message)
            except CodecError:
                continue            # a message we cannot read changes nothing
        if self.session.state == "closed":
            self._closed()
        elif self.state == "connecting" and self.session.state == "connected":
            self.state = "joining"
        out, self.events = self.events, []
        return out

    def _handle(self, m: bytes):
        if m[:1] in (bytes([msg.CREATE]), bytes([msg.CREATE_PLAYER])):
            self._note_number(m)    # ahead of any part that takes it
        if not m or features.message(self, m):
            return
        opcode = m[0]
        if opcode == msg.FILE_CHECK:
            self._answer_file_check(m)
        elif opcode in (msg.VERSION_REFUSED, msg.FILE_REFUSED):
            r = Reader(m[1:])
            what = r.raw(min(r.u16(), r.left())).decode("latin-1")
            self.reason = "refused: %s %s" % (
                "the host runs version" if opcode == msg.VERSION_REFUSED
                else "this file differs:", what)
            self.session.leave(self.reason)
            self._closed()
        elif opcode == msg.SETTINGS:
            self.declined_file = False      # let in without it
            self.settings = msg.parse_settings(m)
            if self.settings.new_name:
                self.session.rename(self.settings.new_name)
        elif opcode == msg.GAME_INIT:
            self.session.send(msg.ready())
        elif opcode == msg.MATCH_SETTINGS and len(m) >= 3:
            if m[2] in msg.NOT_MAPS:    # more courses, ahead of the map
                features.call("match_settings", self, m)
                return
            self.system_index = m[2]
            features.call("match_settings", self, m)
            self.state = "in game"
            self.events.append(("in game", self.system_index))
        elif opcode in (msg.CREATE, msg.CREATE_PLAYER):
            ship = msg.parse_create(m)
            if ship is not None:
                self.wrecks.pop(ship.object_id, None)
                self.ships[ship.object_id] = ship
                self._whole[ship.object_id] = ship.position
                self.events.append(("ship", ship))
        elif opcode in (msg.START_FIRING, msg.STOP_FIRING, msg.TORPEDO, msg.PULSE):
            self.events.append(("fire", msg.parse_fire(m)))
        elif opcode == msg.STATE_UPDATE:
            self._moved(msg.parse_state(m))
        elif opcode == msg.PYTHON_EVENT:
            gone = msg.parse_exploding(m) if len(m) >= 25 else None
            if gone is not None:
                burning = self.ships.pop(gone[0], None)
                if burning is not None:
                    self.wrecks[gone[0]] = burning
                self.events.append(("exploding",) + gone)
        elif opcode == msg.DELETE_OBJECT and len(m) >= 5:
            object_id = Reader(m[1:]).i32()
            self.wrecks.pop(object_id, None)
            if self.ships.pop(object_id, None) is not None:
                self.events.append(("gone", object_id))
        elif opcode in (msg.CHAT, msg.TEAM_CHAT):
            player, text = msg.parse_chat(m)
            self.chat.append((player, text, opcode == msg.TEAM_CHAT))
        elif opcode < msg.CHAT:
            self.events.append(("unhandled", m))
        else:
            self.events.append(("message", m))     # the game scripts' own

    def _note_number(self, m: bytes):
        """A number told to us is taken: ours go past it (world.py)."""
        r = Reader(m[3 if m[0] == msg.CREATE_PLAYER else 2:])
        if r.left() < 8:
            return
        r.i32()                     # the object's class
        object_id = r.i32()
        seat = (object_id - msg.first_ship_id(0)) // msg.SEAT_IDS
        self.highest[seat] = max(object_id, self.highest.get(seat, object_id))

    def _answer_file_check(self, m: bytes):
        try:
            self.session.send(file_check.answer(m, self.game_root, self.tables))
        except (OSError, CodecError) as e:
            self.reason = "cannot answer the host's file check: %s" % e
            self.session.leave(self.reason)
            self._closed()

    def _newer(self, object_id, field, time) -> bool:
        """Updates can come out of order: each part only if it is newer."""
        if time <= self._heard.get((object_id, field), float("-inf")):
            return False
        self._heard[(object_id, field)] = time
        return True

    def _moved(self, u):
        if u.health is not None and self._newer(u.object_id, "health", u.game_time):
            self.events.append(("health", u.object_id, u.health))
        if u.cloaked is not None and self._newer(u.object_id, "cloak", u.game_time):
            self.events.append(("cloaked", u.object_id, u.cloaked))
        ship = self.ships.get(u.object_id) or self.wrecks.get(u.object_id)
        if ship is None:
            return
        changed = False
        position = u.position
        if position is not None:
            if self._newer(u.object_id, "whole", u.game_time):
                self._whole[u.object_id] = position
        elif u.offset is not None:
            base = self._whole.get(u.object_id)
            if base is not None:
                position = tuple(a + b for a, b in zip(base, u.offset))
        if position is not None and self._newer(u.object_id, "position", u.game_time):
            ship.position, changed = position, True
        forward, up = msg.axes(ship.rotation)
        if u.forward is not None or u.up is not None:
            if self._newer(u.object_id, "facing", u.game_time):
                ship.rotation = msg.quaternion(u.forward or forward, u.up or up)
                changed = True
        if u.speed is not None and self._newer(u.object_id, "speed", u.game_time):
            ship.speed, changed = u.speed, True
        if changed:
            self.events.append(("moved", ship))

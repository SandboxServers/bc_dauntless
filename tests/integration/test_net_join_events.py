# Written from OpenBC (GPL-3.0-or-later): its protocol docs and recorded games
"""What a host sends along with the match settings reaches the joiner's world:
torpedoes in flight and holes in hulls, though it all comes in one frame."""
from types import SimpleNamespace

import App

from engine.appc import projectiles, ship_death
from engine.core.game import Episode, Game, Mission, _set_current_game
from engine.net import features, messages as msg, mission, weapons, world
from engine.net.client import Client
from engine.net.codec import Writer
from engine.net.features import late_join
from engine.ui.join_server_panel import JoinServerPanel

THEIRS = 0x4003FFFF


class _Session:
    """The host's messages, all there at once."""
    state, player, name, reason = "connected", 2, "Ours", ""

    def __init__(self, queued):
        self.queued, self.names, self.gone = queued, {}, set()

    def update(self):
        out, self.queued = self.queued, []
        return out

    def send(self, message, reliable=True):
        pass


def _torpedo():
    w = Writer().u8(2).u8(0).i32(late_join.TORPEDO_CLASS).i32(0x4000001A).u8(2)
    for v in (10.0, -20.0, 30.0, 1.0, 0.0, 0.0, 0.0):
        w.f32(v)
    w.cv3(0.0, 1.0, 0.0).f32(19.0).u8(0).u8(6).raw(b"Multi1")
    return w.i32(THEIRS).i32(0).u8(3).u8(0).raw(b"\0\0\0\0").bytes()


def test_the_joining_frame_is_not_thrown_away(monkeypatch):
    game, episode, pMission = Game(), Episode(), Mission()
    episode.SetCurrentMission(pMission)
    game.SetCurrentEpisode(episode)
    _set_current_game(game)
    # Match settings (no time limit, no score limit), a ship, then the rest.
    ship = msg.create_ship(msg.ShipCreate(
        THEIRS, 3, (0.0, 200.0, 0.0), (1.0, 0.0, 0.0, 0.0), 0.0, "Kirk",
        "Multi1", seat=1, player=3))
    hole = Writer().u8(late_join.DAMAGE_VOLUME).i32(THEIRS) \
        .cv4(0.0, 300.0, 0.0).cf16(26.0).cf16(275.0).bytes()
    client = Client(_Session(
        [bytes([msg.MATCH_SETTINGS, 8, 1, 255, 255]), ship, _torpedo(), hole]),
        None)
    client.state = "joining"
    client.settings = SimpleNamespace(seat=1, game_time=0.0,
                                      map_name="x.Mission1",
                                      collision_damage=False)
    joined = []
    panel = JoinServerPanel(
        connect=lambda *_: client, on_joined=lambda c, s: joined.append(c),
        ships=lambda: [("Galaxy", "Galaxy")],
        initial=lambda: {"address": "127.0.0.1:1", "name": "Ours",
                         "ship": "Galaxy", "password": ""})
    try:
        panel.open()
        panel.dispatch_event("join")
        panel.render_payload()              # one frame
        assert joined

        region = world.load_region("Multi1")
        new_ship = lambda: mission.new_ship(region, "Galaxy")
        ours = new_ship()
        holed = []
        monkeypatch.setattr(type(ours), "AddObjectDamageVolume",
                            lambda self, *a: holed.append(self.GetName()))
        match = world.World(client, region, ours, 3, new_ship)
        theirs = match.ships[THEIRS]
        features.call("started", match, pMission)
        match.tick(1.0)

        assert match.ships[THEIRS] is theirs        # made once
        assert len(projectiles._active) == 1
        assert holed == ["Kirk"]
    finally:
        features.call("stopped")
        weapons.active = None
        for torpedo in list(projectiles._active):
            projectiles.expire(torpedo)
        ship_death.reset()
        _set_current_game(None)
        App.g_kSetManager.DeleteSet("Multi1")

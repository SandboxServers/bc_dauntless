"""NetScorePanel: a server match's score table, clock and notices, and the
screen at the end of a round. Draws nothing outside a match.

Display only; what it shows is engine.net.features.match_flow's state.
"""
from __future__ import annotations

import json
from typing import Optional

from engine.ui.panel import Panel

_OFF = json.dumps({"on": False})


def snapshot(client) -> dict:
    """What the page shows of this client's match."""
    from engine.net.features import match_flow
    match = match_flow.state(client)
    left = match.time_left()
    clock = None
    if left is not None:
        seconds = int(left)
        clock = "%d:%02d" % (seconds // 60, seconds % 60)
    limit = None
    if match.limit is not None:
        limit = ("Kill limit %d" % match.limit if match.starbase
                 else "Score limit %d" % (match.limit * 10000))
    over = None
    if match.over is not None:
        over = match_flow.REASONS.get(match.over, match_flow.REASONS[0])
    teams = None
    if match.team_mode:
        teams = [{"name": "Team %d" % (i + 1), "kills": kills, "score": score,
                  "mine": match.team == i}
                 for i, (kills, score) in enumerate(match.totals)]
    if getattr(client, "story", None) is not None:      # a story keeps no score
        return {"on": True, "story": True, "over": over and "The mission is over",
                "clock": None, "limit": None, "teams": None, "rows": [],
                "notices": match.notices()}
    return {"on": True, "over": over, "clock": clock, "limit": limit,
            "teams": teams, "rows": match_flow.rows(client),
            "notices": match.notices()}


def _current_client():
    from engine.net import mission
    world = mission._world
    return world.client if world is not None else None


class NetScorePanel(Panel):
    def __init__(self, client=_current_client):
        super().__init__()
        self._client = client
        self._last_pushed: Optional[str] = _OFF

    @property
    def name(self) -> str:
        return "net-score"

    @property
    def poll_interval_s(self) -> float:
        return 0.25

    def render_payload(self) -> Optional[str]:
        client = self._client()
        payload = _OFF if client is None else json.dumps(snapshot(client))
        if payload == self._last_pushed:
            return None
        self._last_pushed = payload
        return "setNetScore(" + payload + ");"

    def dispatch_event(self, action: str) -> bool:
        return False

    def invalidate(self) -> None:
        super().invalidate()
        self._last_pushed = None

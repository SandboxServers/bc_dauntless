"""After a loss in a match: which ship to fly next.

A click on a ship is the choice. Esc takes the ship just lost again.
"""
from __future__ import annotations

import json
from typing import Callable, Optional

from engine.ui.panel import Panel


class ShipChoicePanel(Panel):
    def __init__(self, *, ships: Callable) -> None:
        super().__init__()
        self._visible = False
        self._ships = ships
        self._lost = ""             # the class we were flying
        self._chosen = ""
        self._last_pushed: Optional[str] = None

    @property
    def name(self) -> str:
        return "next-ship"

    def is_open(self) -> bool:
        return self.visible

    def open(self, lost: str) -> None:
        self._lost, self._chosen = lost, ""
        self.visible = True

    def close(self) -> None:
        self._chosen = ""
        self.visible = False

    def take(self) -> str:
        """The script name chosen, once; "" if nothing was."""
        chosen, self._chosen = self._chosen, ""
        return chosen

    def handle_key_esc(self) -> None:
        self.dispatch_event("ship:" + self._lost)

    def dispatch_event(self, action: str) -> bool:
        if not action.startswith("ship:"):
            return False
        script = action[5:]
        if self.visible and script in [s for s, _ in self._ships()]:
            self._chosen = script
            self.visible = False
        elif self.visible and script == self._lost:
            self.visible = False        # not on the list: keep what we have
        return True

    def invalidate(self) -> None:
        super().invalidate()
        self._last_pushed = None

    def render_payload(self) -> Optional[str]:
        if not self.visible:
            script = "setNextShip(null);"
        else:
            script = "setNextShip(%s);" % json.dumps(
                {"ships": self._ships(), "lost": self._lost})
        if script == self._last_pushed:
            return None
        self._last_pushed = script
        return script

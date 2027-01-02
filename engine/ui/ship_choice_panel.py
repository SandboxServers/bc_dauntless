"""Which ship to fly next in a match: after a loss, and on entering a team
match. A team match also asks for the side.

A click on a ship is the choice. Esc takes the ship just lost again, where the
side shown has it.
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
        self._sides = ()            # their names, in a team match
        self._side = 0
        self._lists = None          # [(script, label)] for each side
        self._chosen_side = None
        self._entering = False
        self._last_pushed: Optional[str] = None

    @property
    def name(self) -> str:
        return "next-ship"

    def is_open(self) -> bool:
        return self.visible

    def open(self, lost: str, *, sides=(), side: int = 0, lists=None,
             entering: bool = False) -> None:
        self._lost, self._chosen, self._chosen_side = lost, "", None
        self._sides, self._side, self._lists = tuple(sides), side, lists
        self._entering = entering
        self.visible = True

    def _offered(self) -> list:
        return self._lists[self._side] if self._lists else self._ships()

    def close(self) -> None:
        self._chosen, self._chosen_side = "", None
        self.visible = False

    def take(self) -> str:
        """The script name chosen, once; "" if nothing was."""
        chosen, self._chosen = self._chosen, ""
        return chosen

    def take_side(self):
        """The side chosen with the ship, once; None where there are none."""
        side, self._chosen_side = self._chosen_side, None
        return side

    def handle_key_esc(self) -> None:
        self.dispatch_event("ship:" + self._lost)

    def dispatch_event(self, action: str) -> bool:
        if action.startswith("side:"):
            if self.visible and action[5:] in [str(n) for n in
                                               range(len(self._sides))]:
                self._side = int(action[5:])
            return True
        if not action.startswith("ship:"):
            return False
        script = action[5:]
        if self.visible and script in [s for s, _ in self._offered()]:
            self._chosen = script
            self._chosen_side = self._side if self._sides else None
            self.visible = False
        elif self.visible and not self._sides and script == self._lost:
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
                {"ships": self._offered(), "lost": self._lost,
                 "sides": self._sides, "side": self._side,
                 "entering": self._entering})
        if script == self._last_pushed:
            return None
        self._last_pushed = script
        return script

"""The join screen and the ship choice: what they do with clicks, and what
they make of a server's refusal. No engine, no network."""

import json
from types import SimpleNamespace

import pytest

from engine.net.features import screens
from engine.ui.join_server_panel import JoinServerPanel, address_problem, words
from engine.ui.ship_choice_panel import ShipChoicePanel

SHIPS = [("Galaxy", "Galaxy"), ("BirdOfPrey", "Bird of Prey")]


class _Client:
    def __init__(self):
        self.state, self.reason, self.left = "connecting", "", False

    def update(self):
        return []

    def leave(self):
        self.left, self.state = True, "closed"


def _panel(connect=None, clock=lambda: 0.0):
    made, joined, kept = [], [], []

    def fake(address, name, password):
        made.append((address, name, password, _Client()))
        return made[-1][3]

    panel = JoinServerPanel(
        connect=connect or fake, clock=clock, ships=lambda: SHIPS,
        on_joined=lambda client, ship: joined.append((client, ship)),
        initial=lambda: {"address": "127.0.0.1:22101", "name": "Player",
                         "ship": "Galaxy", "password": ""},
        remember=kept.append)
    panel.open()
    return panel, made, joined, kept


def _shown(panel):
    script = panel.render_payload()
    assert script.startswith("setJoinServer(")
    return json.loads(script[len("setJoinServer("):-2])


def test_typed_values_and_the_chosen_ship_are_what_is_joined_with():
    panel, made, joined, kept = _panel()
    panel.dispatch_event("set:address:10.0.0.5%3A24170")
    panel.dispatch_event("set:name:Kirk%2FSpock")
    panel.dispatch_event("set:password:a%20b")
    panel.dispatch_event("ship:BirdOfPrey")
    panel.dispatch_event("join")
    assert made[0][:3] == ("10.0.0.5:24170", "Kirk/Spock", "a b")
    assert _shown(panel)["connecting"] and kept
    made[0][3].state = "in game"
    assert panel.render_payload() == "setJoinServer(null);"
    assert joined == [(made[0][3], "BirdOfPrey")] and not panel.is_open()


def test_a_refusal_is_shown_in_words_and_can_be_tried_again():
    panel, made, joined, _ = _panel()
    panel.dispatch_event("join")
    made[0][3].state, made[0][3].reason = "closed", "refused: wrong password"
    shown = _shown(panel)
    assert shown["error"] == "The password is wrong."
    assert panel.is_open() and not shown["connecting"] and not joined
    panel.dispatch_event("join")
    assert len(made) == 2 and panel.error == ""


def test_every_reason_reads_as_a_sentence():
    assert words("no answer from the host") == \
        "No server answered at that address."
    assert words("refused: this file differs: scripts/App.pyc").endswith(
        "differs: scripts/App.pyc")
    assert words("refused: the host runs version 60") == \
        "The server runs a different game version: 60"
    assert words("something else") == "Something else."


@pytest.mark.parametrize("action, said", [
    ("set:address:", "address"), ("set:address:host:x", "port"),
    ("set:address:host:70000", "port"), ("set:name:%20", "name"),
    ("ship:Nothing", "ship")])
def test_bad_input_is_said_and_nothing_is_sent(action, said):
    panel, made, _, _ = _panel()
    panel.dispatch_event(action)
    panel.dispatch_event("join")
    assert not made and said in panel.error.lower()
    assert address_problem("example:22101") == ""


def test_a_name_that_cannot_be_found_is_said():
    def fail(*_):
        raise OSError("no such host")

    panel, _, _, _ = _panel(connect=fail)
    panel.dispatch_event("join")
    assert "Could not reach" in panel.error


def test_cancel_stops_the_attempt_and_then_closes():
    panel, made, _, _ = _panel()
    panel.dispatch_event("join")
    panel.handle_key_esc()
    assert made[0][3].left and panel.is_open() and not panel.connecting
    panel.handle_key_esc()
    assert not panel.is_open()


def test_an_unanswered_join_gives_up():
    now = [0.0]
    panel, made, _, _ = _panel(clock=lambda: now[0])
    panel.dispatch_event("join")
    now[0] = 100.0
    assert "did not let you in" in _shown(panel)["error"]
    assert made[0][3].left


def test_the_password_is_not_remembered(tmp_path, monkeypatch):
    for name in ("DAUNTLESS_JOIN", "DAUNTLESS_PLAYER_NAME", "DAUNTLESS_SHIP",
                 "DAUNTLESS_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(screens, "_remembered_file",
                        lambda: tmp_path / "net-join.json")
    screens.remember({"address": "a:1", "name": "Kirk", "ship": "Galaxy",
                      "password": "secret"})
    assert "secret" not in (tmp_path / "net-join.json").read_text()
    assert screens.remembered() == {"address": "a:1", "name": "Kirk",
                                    "ship": "Galaxy", "password": ""}
    monkeypatch.setenv("DAUNTLESS_JOIN", "b:2")
    assert screens.remembered()["address"] == "b:2"


def test_the_next_ship_waits_for_a_choice(monkeypatch):
    choice = ShipChoicePanel(ships=lambda: SHIPS)
    monkeypatch.setattr(screens, "_choice", choice)
    monkeypatch.setattr(screens, "_script_of", lambda species: "Galaxy")
    from engine.net import mission
    monkeypatch.setattr(mission, "species_of", lambda script: 6)
    world = SimpleNamespace(own_id=5, species=3, _back_at=None, set=None,
                            new_ship="old", may_return=None)
    screens.started(world, None)

    screens.EVENTS["exploding"](world, ("exploding", 9, 5.0))
    assert not choice.is_open()                 # somebody else's ship
    screens.EVENTS["exploding"](world, ("exploding", 5, 5.0))
    assert choice.is_open() and not world.may_return()
    choice.dispatch_event("ship:BirdOfPrey")
    assert world.may_return()
    assert world.species == 6 and world.new_ship != "old"


def test_esc_takes_the_same_ship_again():
    choice = ShipChoicePanel(ships=lambda: SHIPS)
    choice.open("Galaxy")
    choice.handle_key_esc()
    assert not choice.is_open() and choice.take() == "Galaxy"
    assert choice.take() == ""


def test_without_a_screen_we_come_back_as_before(monkeypatch):
    monkeypatch.setattr(screens, "_choice", None)
    world = SimpleNamespace(may_return=None)
    screens.started(world, None)
    assert world.may_return()

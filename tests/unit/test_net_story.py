# Written for OpenBC (GPL-3.0-or-later)
"""engine/net/features/story: what the server's story messages ask for."""

import pytest

from engine.net import features
from engine.net.features import story


class Client:
    def __init__(self):
        self.events = []


class World:
    def __init__(self, client):
        self.client = client


def message(kind, *texts):
    out = bytes([story.STORY, kind, len(texts)])
    for text in texts:
        out += bytes([len(text)]) + text.encode("latin-1")
    return out


def test_a_message_is_read_into_its_kind_and_texts():
    assert story.parse(message(story.LINE, "data/A.tgl", "Id1", "Who")) == (
        story.LINE, ["data/A.tgl", "Id1", "Who"])


def test_it_is_kept_until_the_match_is_set_up_then_shown_in_order(monkeypatch):
    shown = []
    for kind in (story.GOAL_ADD, story.WORDS):
        monkeypatch.setitem(story.SHOW, kind,
                            lambda world, *t, kind=kind: shown.append((kind, t)))
    client = Client()
    assert features.message(client, message(story.GOAL_ADD, "g.tgl", "Goal"))
    assert features.message(client, message(story.WORDS, "Well done."))
    assert shown == []
    story.watch(World(client), 0.0)
    assert shown == [(story.GOAL_ADD, ("g.tgl", "Goal")),
                     (story.WORDS, ("Well done.",))]
    story.watch(World(client), 0.0)
    assert len(shown) == 2


def test_a_cut_message_and_an_unknown_kind_stop_nothing(monkeypatch):
    client = Client()
    features.message(client, message(story.LINE, "data/A.tgl")[:-3])
    assert getattr(client, "story", []) == []
    features.message(client, message(200, "?"))
    shown = []
    monkeypatch.setitem(story.SHOW, story.WORDS,
                        lambda world, text: shown.append(text))
    features.message(client, message(story.WORDS, "after"))
    story.watch(World(client), 0.0)
    assert shown == ["after"]


def test_a_story_has_no_score_table():
    from types import SimpleNamespace
    from engine.ui import net_score_panel
    client = SimpleNamespace(story=[], session=None)
    shown = net_score_panel.snapshot(client)
    assert shown["story"] and shown["rows"] == [] and shown["over"] is None


@pytest.mark.parametrize("there, now, ended", [(True, 10.0, False), (False, 10.0, True),
                                               (True, 41.0, True)])
def test_the_camera_is_given_back(monkeypatch, there, now, ended):
    from types import SimpleNamespace
    ends = []
    monkeypatch.setattr(story, "_cutscene", "Here")
    monkeypatch.setattr(story, "_watched", ("Ship", 40.0))
    monkeypatch.setattr(story, "_cutscene_end", lambda world=None: ends.append(1))
    world = SimpleNamespace(set=SimpleNamespace(GetObject=lambda name: object() if there else None))
    story._give_back(world, now)
    assert bool(ends) == ended


def test_what_comes_with_the_end_is_still_shown(monkeypatch):
    """The world keeps calling the story once the round is over."""
    from types import SimpleNamespace
    from engine.net import features
    from engine.net.world import World
    shown = []
    monkeypatch.setitem(story.SHOW, story.WORDS, lambda world, text: shown.append(text))
    monkeypatch.setattr(features, "MODULES", [story])
    client = SimpleNamespace(update=lambda: [], state="in game", settings=None,
                             story_waiting=[(story.WORDS, ["Over."])])
    world = SimpleNamespace(client=client, _host_clock=0.0, own_id=1, _back_at=float("inf"),
                            _burning_until=float("-inf"),
                            new_ship=None, set=None)
    World.tick(world, 5.0)
    assert shown == ["Over."]

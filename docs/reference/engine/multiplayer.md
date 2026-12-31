# Multiplayer: joining a 1.1 server

Dauntless can join a server that speaks Bridge Commander 1.1's protocol, as a
player. It does not host.

## Try it

    DAUNTLESS_JOIN=127.0.0.1:22101 DAUNTLESS_PLAYER_NAME=Kirk DAUNTLESS_SHIP=Galaxy ./build/dauntless

## Parts (`engine/net/`)

| File | What it does |
|---|---|
| `cipher.py`, `codec.py` | packet cipher and value encodings |
| `session.py` | UDP connection: reliable, ordered, parts, keepalive |
| `file_check.py` | hashes the player's own game folder for the host's file check |
| `name_hash.py` | the check's name hash, with tables read from the player's own `stbc.exe` |
| `weapons.py` | shots: ours told, the others' fired on their ships |
| `health.py` | the host's word on systems, shields and batteries, put on the ships |
| `messages.py` | the game messages read and written so far |
| `client.py` | join flow; who and what is in the match |
| `ship_state.py` | the ship's system list, from its hardpoints |
| `world.py`, `mission.py` | the match in the engine, pumped once per tick from the host loop |

## Who decides what

The host decides damage, health, deaths and score. A client flies its own ship
and says where it is. Ships of a match are not hurtable locally.

## The file check

Every hash is read from the files under the game folder; nothing is recorded or
made up. It shows the player's stock files are unchanged. It says nothing about
the engine that runs them.

## Works

Join with file checking on, lobby and match, own ship, other players' ships and
their movement, own movement shown to others, phasers, tractors, torpedoes and
pulse shots both ways, health, shields and death from the host, and coming back.
Cloaking both ways, as one bit of the ship
updates (original games send no StartCloak or StopCloak message), run by the
engine's own cloak.
Tried against openbc-server only.

## Not yet

A ship selection screen after dying (you come back in the same class),
collision reports, warp, chat display, teams, scores, round end and
restart, a join screen, original (retail) hosts.

A cloak runs as long as the engine's takes, which may not be the 5 seconds a
host counts, and its shields stay as single player has them: the host's word
that it has switched them off is not read.

## Tests

`tests/unit/test_net_protocol.py` needs nothing. `tests/integration/test_net_match.py`
needs the engine; its server test also needs `DAUNTLESS_TEST_SERVER_DIR`.

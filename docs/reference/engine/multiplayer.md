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
| `features/collisions.py` | our ship's collisions, told to the host |
| `browser.py` | the LAN and Internet server lists: GameSpy queries and the master's list |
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
Tried against openbc-server only.

Our ship's collisions are reported (`[15]`) when the match has collision damage
on: the engine finds the contact and bounces, the host works out the damage.
At most one report per 0.125 s for each thing touched.

Server lists on the join screen: LAN and Internet, with name, game type, map,
players, ping, password and version (as the server says it, "60"), sorting and
Refresh; picking a row fills in the address. A list is searched only when
opened. LAN sends `\status\` to 255.255.255.255, UDP 22101-22201. Internet
connects by TCP to port 28900 of openbc-server's built-in masters, one after
another until one gives a list (master.333networks.com first), then asks each
listed address `\status\`. `DAUNTLESS_LAN_ADDRESS`, `DAUNTLESS_LAN_PORTS`
and `DAUNTLESS_MASTERS` replace these; `DAUNTLESS_NET_LOOPBACK_ONLY=1` (set for
all tests) refuses anything but 127.x. Tried against openbc-server and a
stand-in master only.

## Not yet

Server lists: no contact with a real master or an original host has been tried,
the list exchange is from OpenBC's description alone, the game folder's
`masterserver.txt` is not read, and the choice of list is not remembered.

A ship selection screen after dying (you come back in the same class),
reports for a slide along another ship (the engine tells only of a closing
contact), cloak, warp, chat display, teams, scores, round end and
restart, a join screen, original (retail) hosts.

## Tests

`tests/unit/test_net_protocol.py` and `test_net_browser.py` need nothing. `tests/integration/test_net_match.py`
needs the engine; its server test also needs `DAUNTLESS_TEST_SERVER_DIR`.

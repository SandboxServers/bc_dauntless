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
| `features/host_file.py` | script files a host sends: none is kept or run; our server's own counts as held by its SHA-256, any other is declined or the match left |
| `features/collisions.py` | our ship's collisions, told to the host |
| `browser.py` | the LAN and Internet server lists: GameSpy queries and the master's list |
| `messages.py` | the game messages read and written so far |
| `client.py` | join flow; who and what is in the match |
| `ship_state.py` | the ship's system list, from its hardpoints |
| `world.py`, `mission.py` | the match in the engine, pumped once per tick from the host loop |
| `features/match_flow.py` | rules, teams, scores, round end and restart; drawn by `engine/ui/net_score_panel.py` |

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

Cloaking both ways, as one bit of the ship updates (original games send no
StartCloak or StopCloak message), run by the engine's own cloak. It runs as long
as the engine's takes, which may not be the 5 seconds a host counts.

Warp between the regions of a map that has several (Albirea, Poseidon): the
course menu, our warp told to the host, and others warping out and in. A ship in
another region is not here to see or target.

A host with every map at once gets a course to each map. A host with the
single-player systems sends a file first and lets in only those who keep it; we
keep it, do not run it, and offer those systems ourselves. Flown against such a
host: eight warps across nine systems in one session, and the stations in
Starbase 12 and Vesuvi arriving. As the file does, we keep Dock off there while
in the match, and load Vesuvi 5 and 6 without the stations of their own, which
the host brings.

Chat (`]`) and team chat (`\`) both ways, the server's own messages, and the
game's notices when a player joins or leaves (the host tells of a leaver only if
they had a ship).

A score table with the time and score limit, lines for kills, a screen at the
end of a round, and on the host's restart a fresh ship. In team matches
`DAUNTLESS_TEAM=1` or `2` picks the side; without it, the side with fewer
players.

Server lists on the join screen: LAN and Internet, with name, game type, map,
players, ping, password and version (as the server says it, "60"), sorting and
Refresh; picking a row fills in the address. A list is searched only when
opened. LAN sends `\status\` to 255.255.255.255, UDP 22101-22201. Internet
connects by TCP to port 28900 of openbc-server's built-in masters, one after
another until one gives a list (master.333networks.com first), then asks each
listed address `\status\`. `DAUNTLESS_LAN_ADDRESS`, `DAUNTLESS_LAN_PORTS`
and `DAUNTLESS_MASTERS` replace these; `DAUNTLESS_NET_LOOPBACK_ONLY=1` (set for
all tests) refuses anything but 127.x. The internet list has
been run against the real masters; the LAN search only on one machine.

## Not yet

Server lists: no original host and no search across a real network has been tried,
 the game folder's
`masterserver.txt` is not read, and the choice of list is not remembered.

In the match: reports for a slide along another ship (the engine tells only of
a closing contact), a screen for choosing a team, team-mates shown as friendly,
the restart request and shields shown switched off under a cloak. Ship selection
opens after dying, not at a new round. Original (retail) hosts have not been
tried with the engine.

## Tests

`tests/unit/test_net_protocol.py` and `test_net_browser.py` need nothing. `tests/integration/test_net_match.py`
needs the engine; its server test also needs `DAUNTLESS_TEST_SERVER_DIR`.

`tests/integration/test_net_full_match.py` flies one whole match (chat, cloak,
a collision, a kill, warp, round end and restart) against a scripted player
that sends what an original game sends; it needs `DAUNTLESS_TEST_SERVER_DIR`,
takes about four minutes and uses port 24180.

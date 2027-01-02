# Written from OpenBC (GPL-3.0-or-later): its protocol docs and server code
"""A ship we do not have: ask the host for it.

The host names each ship that enters a system, to every player, our own too:

    [1D][object id i32]     this ship is in the game
    [1E][object id i32]     send it to me

The answer is the ship's creation, as it is now. There is none for a ship that
is lost or gone.
"""

from engine.net import messages as msg
from engine.net.codec import Reader, Writer

VERIFY, REQUEST = 0x1D, 0x1E
SEAT_IDS = 0x40000          # the ids of one seat's ships


def _verify(client, m: bytes):
    object_id = Reader(m[1:]).i32()
    settings = client.settings
    if client.state != "in game" or settings is None:
        return              # whoever joins is sent every ship anyway
    ours = msg.first_ship_id(settings.seat)
    if ours <= object_id < ours + SEAT_IDS:
        return
    if object_id in client.ships or object_id in client.wrecks:
        return
    client.session.send(Writer().u8(REQUEST).i32(object_id).bytes())


MESSAGES = {VERIFY: _verify}

# Written from OpenBC (GPL-3.0-or-later): its server's offer of a players' file
"""Script files a host sends its players. None is kept or run.

A host sends [25][len u16][path][content] and holds the player until [27] says
the game has the file or could not write it.

Our own server sends one file, and some of our servers let in only a game that
has it. An offer whose bytes are exactly one of those texts (KNOWN) counts as
held: we send [27] and report its hash when asked, and do nothing else with it.
What it adds to the original this client does itself (features/warp, maps,
docking, match_flow).

Our server asks first, with a file check of scripts/Multiplayer (round 4), and
asks again after [27]. For any other text at its path we say we hold nothing,
so [27] then means "could not write it": a host that only offers its file lets
us in without, and one that cannot do without it disconnects us. No such way
is known with any other host (the original takes [27] for yes and does not
look again), so there we leave.

KNOWN goes stale when our server's file changes (src/shared/protocol/
client_fix.c): the new text is then unknown, an offer of it is declined and a
server that needs it turns us away until its SHA-256 is added here, for each
combination of parts a server can send -- if this client has what the new
text adds. tests/integration/test_net_host_file.py names what is missing. The
older ones stay while servers that send them run.
"""

import hashlib

from engine.net.codec import CodecError, Reader, Writer
from engine.net.file_check import file_hash, parse_request
from engine.net.name_hash import string_hash

CHECK, FILE, FILE_ANSWER = 0x20, 0x25, 0x27
ROUND = 4
FOLDER = "scripts/Multiplayer"
# The one file our server offers, and the one offer we can turn down.
NAME = "OpenBCTorpedoFix.py"
OURS = "scripts/multiplayer/" + NAME.lower()
REFUSAL = "this server sends script files, which this game does not accept"
# SHA-256 of every text client_fix.c on openbc-server's main has given, for each
# combination of parts, from 68a51822 (30 December 2026) to e9531595 (2 January
# 2027). All their parts are ones this client has.
KNOWN = frozenset((
    "09135c0ee4682d129006ad44efe14f225283e32fedd4a0c0e0f82cd63dd22dab",
    "14cc8af427908fb16ebe8ff012f9de1c953a5b142ca7ff46a9570313f6d300dc",
    "1ee404a3a897815d527168108954400acf3fe18499f9b4659bb1d5a017c92ce8",
    "22e42eeba82577dda281b58e717f7ec7c7162ac5bf9154ecc3ecb5080e7a93a9",
    "2386ac8b43055be4fb64beb4d14c5ccf3e6691ea20251b113f823db642da10d3",
    "2612085d4cb662d3922dd7aee112e38ad4dc7281113600bd708d4ef2a2665be3",
    "28d9610553cb7525dba4bdf5cffdebdb92e1c6837a76a18d063ba4249abfaeb2",
    "31821fd513b6f5bee0c1e1a5acf285cd0eac2778073cdb82a331933be3525b6c",
    "37ecd042f6752c42c8c7f564641ab1a0252f591a38fff1795b88b5704cc23f69",
    "38e311adc8b3252a36907bf33f3cc6fa77f7d4bbddf0b02e227de69e6b43b99f",
    "39e45bd20d12596ca4f8b8e6cd7f0c1244b61cf21e75f8838c549ab7e564ef44",
    "3aaf6db6a5698b7f7b924970c62f828a5fe6b509731996783e4af674d355026e",
    "3af6bcfec966635f1917c4522e0ee91eab73a97a50ff149e66a8502851ee6350",
    "3db19a63b1d2fb872112987a445e8f2eb8b5252163f33e048d2ba3373dbf3bcc",
    "3fbe7f0d4a151882b172285fe103ea393dc820e71fb2ab2128cbd87eb5e5263b",
    "40f7e8d864e0234221ac80a5e05969c1b1b116c9da4d6c4f05be3546de3a56c5",
    "4988cd34c59ac1654937c50d6fa886ce3d2b46546b3b5cae91e3119138684a9b",
    "49cd167dbc7e4780ebcd41639a829dcb404cb3b2b15a7dc1c4b969aa1ed4a993",
    "4bfe0c2830aa661f470d276ebd51927e7e0e97b8bcd3f7f74410c77fe72e7c92",
    "564bffc9b07746fb2f1b0db5f12a5277b46385ba6dfa60c7a26b74f6291ac273",
    "580679d0d20fbf06862e5e4c25231ca5aa69883c0bf7cfd7709ce10a0913f13b",
    "64b381dc35e8e35ec3def34a72a307159ead0a6ab9049ada0140bbfb3cc644d7",
    "64cf835c9d3a375cb68ebe5528456c1ba0e866bbfc0ae6980c26e723c7db7a85",
    "6ce89bc5cfaedb36e656ef35d3e63a76fb0cbb58999d093daf51bd8390d3fd4d",
    "6d35fdc4be2c204a1533fe73757581e4f1be33dbf8a1ad34d96f6a53fd9e1595",
    "75ce522456e500d7f99c0f4602157cc2c47c01c34c0df646cc99083b41ac43ec",
    "7705b1af0cb29cea2a07aa0149c4f176771ff7bb93031d0658505af60dc2174e",
    "7930205922163c0ba59ccd95b90023f443e671b6c929e72881c269f353af4ce6",
    "8248c335b6a623fa37e06224078f7efb9073c7321c1e305e3166ad6ac91a9c8f",
    "8748a2fb388ac445015dfd15fec8e5240f81d2eec8accaa20d98a6219109ea7b",
    "8906b7fd17fd3840f3ce2b2bd1ec3e18d08f74dfaaba6e2f40b2254127548a70",
    "aacb155c3ecfa277a7eb32a4474da39947fb1830107f2de65dcb0ee52b51ccb5",
    "ab57ea1b2898448a2e681a271e044c72307575a3cf2ac0ab662a21e4b65929eb",
    "b56b2ff895a5784552a62aaa2f94666537797b2411cb8657ccab52fda6902808",
    "b936f8f7a64327c1802ba8c70f7aaaccdf0204f5fe15662009e2e55c74f37efc",
    "be2110449334ed83e52d5b322d49fa4a734ddc1769fed99c640c7ff4f82430eb",
    "be71654daa408055df0f4dad3ac0f17e3bb832545e9c74212ebff2702d6610f6",
    "c5d79757c9db09d93abc0f5cfcdc35ccf7d56a41c30012d24b9c3cb73ab04d3c",
    "ca8c688d452db0a084ef80960f6b953a4c7b96b436ee1e8c7d276311fd04a93f",
    "caef5d9b1ae761ab90943607308d63d9ee2169647c8e7df60ac3395ce6f68468",
    "d605b4863c197ee44fe37f4ccad47860aa25a73f7298681fcf80c8755c9090bd",
    "df741fd96a6a556117e657bb8f4988d20b9087bc2c42ea5d60402b1bfc78a446",
    "e4115e3427930a47adc8bd2623d0472b654eff0165ea7bd4a41c9285a93f51c4",
    "e732d17061571b48119f07a3d9320445df126d33e2bfdb7f53d1fe45b06f3640",
    "e765b6e1fff15a69e8964de2d6b1c4763bc290b14f7e1ee229552aaeb94f5cf5",
    "e82a82ccbbf5152f30f013d381737bd0a2d273e83c69d6d549113008428b9db1",
    "ea0e04cfff6892cd36fa5afca390dbf5b3733e4be6a3d65fbdbf4c6fa0491f33",
    "f22f44397f2acd53448fe31a389b81661e4e210bce9f34359094e21681897f44",
    "f2efcae09c0a8551b7d23c7918957e929ce2669c39ca2b11e0ed85270503c4ad",
    "fc015edcb3dc0aa0e7a037ccdfb081cf3d1ee566dc75b92ef65a81d80e6f890d",
    "fc467b0a958a1772eabeaf27012cc2fb00648c132d223b71ed788e57012b025c",
))
# In a text that has docking at Starbase 12, and with it a host that repairs.
DOCKING = b"def OpenBC_Button("

_held = None    # the game's hash of the last offer that was in KNOWN
_docks = False  # ... and whether that file has docking


def docks() -> bool:
    return _held is not None and _docks


def _asked(client, m: bytes):
    try:
        round_, folder, pattern, _ = parse_request(m)
    except CodecError:
        return False
    if round_ != ROUND or folder.lower() != FOLDER.lower() or pattern:
        return False                    # the game folder's own check
    w = Writer().u8(0x21).u8(round_).u32(string_hash(folder, client.tables))
    if _held is None:
        w.u16(0)
    else:
        w.u16(1).u32(string_hash(NAME, client.tables)).u32(_held)
    client.session.send(w.u8(0).bytes())


def _sent(client, m: bytes):
    global _held, _docks
    if client.state == "in game":
        return                          # nobody waits for an answer
    r = Reader(m[1:])
    try:
        path = r.raw(min(r.u16(), r.left())).decode("latin-1")
    except CodecError:
        path = ""
    if path.replace("\\", "/").lower() == OURS:
        content = r.raw(r.left())
        known = hashlib.sha256(content).hexdigest() in KNOWN
        _held = file_hash(content) if known else None
        _docks = DOCKING in content
        client.declined_file = not known
        client.session.send(bytes([FILE_ANSWER]))
        return
    client.reason = REFUSAL
    client.leave()


MESSAGES = {CHECK: _asked, FILE: _sent}

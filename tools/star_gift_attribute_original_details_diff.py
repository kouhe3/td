"""Judge `td::StarGiftAttributeOriginalDetails`: C++ oracle vs Rust.

    uv run python tools/star_gift_attribute_original_details_diff.py
    uv run python tools/star_gift_attribute_original_details_diff.py --selftest
    uv run python tools/star_gift_attribute_original_details_diff.py --dump

The oracle is `tools/fixtures/star_gift_attribute_original_details_probe.cpp`
over `libtdcore.a` (no `Td`, no actor). The judged face is the
`store`/`parse` pair (`td/telegram/StarGiftAttribute.hpp:79-138`; the class is
`StarGiftAttribute.h:102-130`):

  * `store` starts with `CHECK(is_valid())`:
    `(sender == DialogId() || sender.is_valid()) && receiver.is_valid() && date > 0`;
  * a `uint32` flag word with four bits: bit0 `sender.get_type() == User`,
    bit1 `!message_.is_empty()` (only the text counts), bit2
    `sender != DialogId() && !bit0`, bit3 `receiver.get_type() != User`;
  * the sender (a `UserId` int64 when bit0, a `DialogId` int64 when bit2,
    otherwise nothing), the receiver (a `DialogId` int64 when bit3, otherwise a
    `UserId` int64), `date_` (int32) and the optional `FormattedText`;
  * `parse` never validates, and `UserId::parse` switches at
    `Version::Support64BitIds` (33).

Criteria:

  (a) narration line by line over one fixed case: eleven `st` shapes (the
      minimal valid object, a user sender, chat/channel and `ZERO_CHANNEL_ID`
      senders, a text with two entities, entities without text, the date
      extreme, the two id maxima and a `PreCode` entity carrying its empty
      argument) and twenty `p` wires (each flag, a non-canonical sender bit, a
      receiver user id of zero, an empty message, entities with
      `remove_empty_entities` drops, a `MentionName` and a `FormattedDate`
      pair, unknown bits, truncations, the count guard and trailing bytes) plus
      six `pv` wires pinning the 32/33 `UserId` boundary;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) five abort pairs through `--check store`: the default object, a zero and
      a negative date, an invalid receiver and an invalid non-zero sender;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, `valid` equals
      the Python `is_valid()` model, `ok` iff `errpos == -1` with nothing left
      over, every restore is present iff valid and equals the store model of
      the Python parse, and every printed field equals the version-aware Python
      parser.

Unmeasured (printed below): the `telegram_api` constructor,
`get_upgraded_gift_original_details_object` and `add_dependencies` need `Td`;
the wire face covers `is_valid()` only through `store`'s CHECK. Narrow-version
rows carry no `MentionName` entity: the shared `FormattedText` model reads that
user id as an int64 unconditionally (measured only at `Next - 1`).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/star_gift_attribute_original_details_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_gift_attribute_original_details_probe.exe"
WORK = REPO / "work" / "star_gift_attribute_original_details"

ZERO_SECRET_CHAT_ID = -2000000000000
ZERO_CHANNEL_ID = -1000000000000
MAX_USER_ID = (1 << 40) - 1
MAX_CHAT_ID = 999999999999
MAX_CHANNEL_ID = 1000000000000 - (1 << 31)
MAX_MONOFORUM_CHANNEL_ID = 3000000000000
INT32_MIN = -(1 << 31)
INT32_MAX = (1 << 31) - 1

TYPE_NONE = 0
TYPE_USER = 1
TYPE_CHAT = 2
TYPE_CHANNEL = 3
TYPE_SECRET_CHAT = 4

TYPE_PRE_CODE = 9
TYPE_TEXT_URL = 10
TYPE_MENTION_NAME = 11
TYPE_MEDIA_TIMESTAMP = 18
TYPE_CUSTOM_EMOJI = 20
TYPE_FORMATTED_DATE = 22


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(value: bytes) -> bytes:
    size = len(value)
    if size < 254:
        head = bytes([size])
        stored = size + 1
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
        stored = size + 4
    else:
        head = bytes([255]) + size.to_bytes(4, "little") + b"\x00\x00\x00"
        stored = size + 8
    return head + value + b"\x00" * ((-stored) % 4)


def dialog_type(dialog_id: int) -> int:
    if dialog_id < 0:
        if -MAX_CHAT_ID <= dialog_id:
            return TYPE_CHAT
        if ZERO_CHANNEL_ID - MAX_CHANNEL_ID <= dialog_id and dialog_id != ZERO_CHANNEL_ID:
            return TYPE_CHANNEL
        if ZERO_SECRET_CHAT_ID + INT32_MIN <= dialog_id and dialog_id != ZERO_SECRET_CHAT_ID:
            return TYPE_SECRET_CHAT
        if ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID <= dialog_id:
            return TYPE_CHANNEL
    elif 0 < dialog_id <= MAX_USER_ID:
        return TYPE_USER
    return TYPE_NONE


def dialog_from_user(user_id: int) -> int:
    return user_id if 0 < user_id <= MAX_USER_ID else 0


def default_entity(entity_type: int, offset: int, length: int) -> dict:
    return {
        "type": entity_type,
        "offset": offset,
        "length": length,
        "argument": b"",
        "user_id": 0,
        "media_timestamp": -1,
        "custom_emoji_id": 0,
        "date": 0,
        "date_flags": 0,
    }


def entity_store(entity: dict) -> bytes:
    data = le32(entity["type"]) + le32(entity["offset"]) + le32(entity["length"])
    if entity["type"] in (TYPE_PRE_CODE, TYPE_TEXT_URL):
        data += tl_string(entity["argument"])
    if entity["type"] == TYPE_MENTION_NAME:
        data += le64(entity["user_id"])
    if entity["type"] == TYPE_MEDIA_TIMESTAMP:
        data += le32(entity["media_timestamp"])
    if entity["type"] == TYPE_CUSTOM_EMOJI:
        data += le64(entity["custom_emoji_id"])
    if entity["type"] == TYPE_FORMATTED_DATE:
        data += le32(entity["date"]) + le32(entity["date_flags"])
    return data


def formatted_text_store(text: bytes, entities) -> bytes:
    return tl_string(text) + le32(len(entities)) + b"".join(entity_store(entity) for entity in entities)


def details_wire(sender: int, receiver: int, date: int, text: bytes, entities) -> bytes:
    sender_type = dialog_type(sender)
    receiver_type = dialog_type(receiver)
    has_sender_user_id = sender_type == TYPE_USER
    has_message = bool(text)
    has_sender_dialog_id = sender != 0 and not has_sender_user_id
    has_receiver_dialog_id = receiver_type != TYPE_USER
    flags = (
        (1 if has_sender_user_id else 0)
        | (2 if has_message else 0)
        | (4 if has_sender_dialog_id else 0)
        | (8 if has_receiver_dialog_id else 0)
    )
    data = le32(flags)
    if has_sender_user_id or has_sender_dialog_id:
        data += le64(sender)
    data += le64(receiver)
    data += le32(date)
    if has_message:
        data += formatted_text_store(text, entities)
    return data


ST_SPECS = [
    "0 5 1 - -",  # the minimal valid object: receiver user 5, date 1
    "7 5 10 - -",  # a user sender (bit0)
    "-5 -1000000000100 10 - -",  # chat sender and channel receiver (bit2 + bit3)
    "7 -1000000000100 10 6869 -",  # user sender, channel receiver, text (bits 0/1/3)
    "0 -1999999999997 10 616263 5:0:2,6:1:2",  # secret-chat receiver, text and two entities
    f"{ZERO_CHANNEL_ID} 5 10 - -",  # ZERO_CHANNEL_ID is a SecretChat dialog
    "0 5 1 - 5:0:2",  # entities without text: is_empty() keeps the message out
    f"0 5 {INT32_MAX} - -",  # the date maximum
    f"{MAX_USER_ID} {MAX_USER_ID} 1 - -",  # both id maxima
    "0 -5 10 61626364 9:0:4",  # PreCode stores its (empty) argument
    "0 -1000000000100 10 61 16:0:1,19:0:1",  # blockquote and spoiler entities
]

P_WIRES = [
    le32(0) + le64(5) + le32(1),  # the minimal valid object
    le32(1) + le64(7) + le64(5) + le32(10),  # a user sender
    le32(4 | 8) + le64(-5) + le64(ZERO_CHANNEL_ID - 100) + le32(10),  # chat sender, channel receiver
    le32(8) + le64(0) + le32(0),  # receiver zero and date zero: valid=0
    le32(2) + le64(5) + le32(1) + tl_string(b"hi") + le32(0),  # a message
    (
        le32(2)
        + le64(5)
        + le32(1)
        + tl_string(b"abc")
        + le32(3)
        + entity_store(default_entity(5, 0, 2))
        + entity_store(default_entity(6, 1, 2))
        + entity_store(default_entity(5, 0, 0))
    ),  # three entities; the zero-length one is removed
    le32(16) + le64(5) + le32(1),  # an unknown bit above the fourth -> errpos 4
    b"",  # empty wire -> errpos 0
    le32(0) + le64(5),  # the date is missing -> errpos 12
    le32(2) + le64(5) + le32(1) + bytes([5, 0, 0, 0]),  # a 5-byte string body is missing
    le32(0) + le64(5) + le32(1) + le32(0),  # one trailing word -> errpos 16
    le32(1) + le64(0) + le64(5) + le32(1),  # bit0 with user id 0: the restore drops bit0
    le32(0) + le64(0) + le32(1),  # receiver user id 0: the parsed object is invalid
    le32(4) + le64(7) + le64(5) + le32(1),  # bit2 with a User id: the restore moves it to bit0
    le32(2) + le64(5) + le32(1) + tl_string(b"") + le32(0),  # an empty message is not stored
    le32(2) + le64(5) + le32(0) + tl_string(b"abc") + le32(0),  # date 0: valid=0
    (
        le32(2)
        + le64(5)
        + le32(1)
        + tl_string(b"abc")
        + le32(1)
        + entity_store({**default_entity(11, 0, 3), "user_id": 7})
    ),  # a MentionName entity survives at 61
    (
        le32(2)
        + le64(5)
        + le32(1)
        + tl_string(b"abc")
        + le32(2)
        + entity_store({**default_entity(22, 0, 3), "date": 0})
        + entity_store({**default_entity(22, 0, 2), "date": 5, "date_flags": 1})
    ),  # a FormattedDate with date 0 is removed, one with date 5 is kept
    le32(2) + le64(5) + le32(1) + tl_string(b"abc") + le32(9) + le64(0),  # count 9 against 8 bytes -> guard
    le32(1) + le32(7),  # bit0 with a truncated user id -> errpos 4
    le32(8) + le64(-5) + le32(10),  # bit3 alone: the receiver is a Chat dialog, not a UserId
    le32(4) + le64(-5) + le64(-5) + le32(10),  # bit2 alone: the receiver UserId -5 is invalid
]

PV_WIRES = [
    (32, le32(0) + le32(5) + le32(1)),  # the narrow layout: int32 receiver and date
    (33, le32(0) + le32(5) + le32(1)),  # the same 12 bytes at 33: the date is missing -> errpos 12
    (33, le32(0) + le64(5) + le32(1)),  # the wide layout at 33
    (32, le32(0) + le64(5) + le32(1)),  # the wide layout read at 32: the date is the id's high half
    (32, le32(1) + le32(7) + le32(5) + le32(10)),  # narrow user sender and receiver
    (32, le32(2) + le32(5) + le32(1) + tl_string(b"hi") + le32(0)),  # the message model is version-free
]

WIRE = (
    ["# st"]
    + [f"st {spec}" for spec in ST_SPECS]
    + ["# p"]
    + [f"p {hexs(data)}" for data in P_WIRES]
    + ["# pv"]
    + [f"pv {version} {hexs(data)}" for version, data in PV_WIRES]
)

CASES = [("wire", WIRE)]

# `--check store <spec>`: both sides must abort, with the same stdout.
CHECK_CASES = [
    "0 0 0 - -",  # the default object: receiver and date invalid
    "0 5 0 - -",  # date 0
    "0 5 -7 - -",  # date negative
    "0 1099511627776 10 - -",  # receiver beyond MAX_USER_ID
    "1099511627776 5 10 - -",  # a non-zero invalid sender
]

SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000050000000000000001000000"),
    ("wire", 2, "st len=24 bytes=0c000000fbffffffffffffff9cef5a2b17ffffff0a000000"),
    ("wire", 3, "st len=32 bytes=0b00000007000000000000009cef5a2b17ffffff0a0000000268690000000000"),
    (
        "wire",
        4,
        "st len=48 bytes=0a00000003e0b5562efeffff0a0000000361626302000000050000000000000002000000"
        "060000000100000002000000",
    ),
    (
        "wire",
        9,
        "st len=44 bytes=0a000000fbffffffffffffff0a00000004616263640000000100000009000000000000000400000000000000",
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=- entities=- "
        "restore=00000000050000000000000001000000",
    ),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 valid=1 sender=-5 stype=2 receiver=-1000000000100 rtype=3 date=10 text=- entities=- "
        "restore=0c000000fbffffffffffffff9cef5a2b17ffffff0a000000",
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=616263 entities=5:0:2,6:1:2 "
        "restore=020000000500000000000000010000000361626302000000050000000000000002000000060000000100000002000000",
    ),
    (
        "wire",
        21,
        "p ok=0 errpos=16 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=- entities=- "
        "restore=00000000050000000000000001000000",
    ),
    (
        "wire",
        23,
        "p ok=1 errpos=-1 left=0 valid=0 sender=0 stype=0 receiver=0 rtype=0 date=1 text=- entities=- restore=-",
    ),
    (
        "wire",
        27,
        "p ok=1 errpos=-1 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=616263 entities=11:0:3 "
        "restore=0200000005000000000000000100000003616263010000000b00000000000000030000000700000000000000",
    ),
    (
        "wire",
        28,
        "p ok=1 errpos=-1 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=616263 entities=22:0:2 "
        "restore=0200000005000000000000000100000003616263010000001600000000000000020000000500000001000000",
    ),
    (
        "wire",
        29,
        "p ok=0 errpos=24 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=616263 entities=- "
        "restore=020000000500000000000000010000000361626300000000",
    ),
    (
        "wire",
        33,
        "pv version=32 ok=1 errpos=-1 left=0 valid=1 sender=0 stype=0 receiver=5 rtype=1 date=1 text=- entities=- "
        "restore=00000000050000000000000001000000",
    ),
    (
        "wire",
        34,
        "pv version=33 ok=0 errpos=12 left=0 valid=0 sender=0 stype=0 receiver=4294967301 rtype=1 date=0 text=- "
        "entities=- restore=-",
    ),
    (
        "wire",
        36,
        "pv version=32 ok=0 errpos=12 left=0 valid=0 sender=0 stype=0 receiver=5 rtype=1 date=0 text=- entities=- "
        "restore=-",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES) + len(PV_WIRES)}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "the telegram_api constructor, get_upgraded_gift_original_details_object and add_dependencies need Td; "
    "is_valid is covered only through store's CHECK",
    "narrow-version rows carry no MentionName entity: the shared FormattedText model reads its user id "
    "as an int64 unconditionally",
]


class Reader:
    """`TlParser`: the first failure records its offset and later fetches read zeros."""

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self.err = None

    def left(self) -> int:
        return 0 if self.err is not None else len(self.data) - self.pos

    def fail(self) -> None:
        if self.err is None:
            self.err = self.pos
        self.pos = len(self.data)

    def take(self, size: int):
        if self.err is not None:
            return None
        if len(self.data) - self.pos < size:
            self.fail()
            return None
        out = self.data[self.pos : self.pos + size]
        self.pos += size
        return out

    def i32(self) -> int:
        chunk = self.take(4)
        return 0 if chunk is None else int.from_bytes(chunk, "little", signed=True)

    def i64(self) -> int:
        chunk = self.take(8)
        return 0 if chunk is None else int.from_bytes(chunk, "little", signed=True)

    def string(self) -> bytes:
        if self.err is not None:
            return b""
        if len(self.data) - self.pos < 4:
            self.fail()
            return b""
        header = self.pos
        self.pos += 4
        first = self.data[header]
        if first == 254:
            size = self.data[header + 1] | (self.data[header + 2] << 8) | (self.data[header + 3] << 16)
            data_start = header + 4
            aligned = (size + 3) & ~3
        elif first == 255:
            if len(self.data) - self.pos < 4:
                self.fail()
                return b""
            self.pos += 4
            size = int.from_bytes(self.data[header + 1 : header + 8], "little")
            data_start = header + 8
            aligned = (size + 3) & ~3
        else:
            size = first
            data_start = header + 1
            aligned = (size >> 2) << 2
        if len(self.data) - data_start < aligned:
            self.fail()
            return b""
        self.pos += aligned
        return self.data[data_start : data_start + size]


def remove_empty_entities(entities) -> list:
    kept = []
    for entity in entities:
        if entity["length"] <= 0:
            continue
        if entity["type"] == TYPE_TEXT_URL and not entity["argument"]:
            continue
        if entity["type"] == TYPE_MENTION_NAME and not (0 < entity["user_id"] <= MAX_USER_ID):
            continue
        if entity["type"] == TYPE_CUSTOM_EMOJI and entity["custom_emoji_id"] == 0:
            continue
        if entity["type"] == TYPE_FORMATTED_DATE and entity["date"] <= 0:
            continue
        kept.append(entity)
    return kept


def parse_entity(reader: Reader) -> dict:
    entity = default_entity(reader.i32(), 0, 0)
    entity["offset"] = reader.i32()
    entity["length"] = reader.i32()
    if entity["type"] in (TYPE_PRE_CODE, TYPE_TEXT_URL):
        entity["argument"] = reader.string()
    if entity["type"] == TYPE_MENTION_NAME:
        entity["user_id"] = reader.i64()
    if entity["type"] == TYPE_MEDIA_TIMESTAMP:
        entity["media_timestamp"] = reader.i32()
    if entity["type"] == TYPE_CUSTOM_EMOJI:
        entity["custom_emoji_id"] = reader.i64()
    if entity["type"] == TYPE_FORMATTED_DATE:
        entity["date"] = reader.i32()
        entity["date_flags"] = reader.i32()
    return entity


def parse_formatted_text(reader: Reader):
    text = reader.string()
    size = reader.i32() & 0xFFFFFFFF
    entities = []
    if reader.left() < size:
        reader.fail()
        return text, entities
    entities = [parse_entity(reader) for _ in range(size)]
    return text, remove_empty_entities(entities)


def fetch_user_id(reader: Reader, version: int) -> int:
    return reader.i64() if version >= 33 else reader.i32()


def details_parse(data: bytes, version: int):
    reader = Reader(data)
    flags = reader.i32() & 0xFFFFFFFF
    if flags & ~0xF:
        reader.fail()
    if flags & 1:
        sender = dialog_from_user(fetch_user_id(reader, version))
    elif flags & 4:
        sender = reader.i64()
    else:
        sender = 0
    if flags & 8:
        receiver = reader.i64()
    else:
        receiver = dialog_from_user(fetch_user_id(reader, version))
    date = reader.i32()
    if flags & 2:
        text, entities = parse_formatted_text(reader)
    else:
        text, entities = b"", []
    if reader.err is None and reader.pos != len(data):
        reader.fail()
    value = {
        "sender": sender,
        "receiver": receiver,
        "date": date,
        "text": text,
        "entities": entities,
    }
    return value, reader.err, reader.left()


def is_valid(value: dict) -> bool:
    return (
        (value["sender"] == 0 or dialog_type(value["sender"]) != TYPE_NONE)
        and dialog_type(value["receiver"]) != TYPE_NONE
        and value["date"] > 0
    )


def details_store(value: dict) -> bytes:
    return details_wire(value["sender"], value["receiver"], value["date"], value["text"], value["entities"])


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def run(exe: Path, script: Path, env: dict):
    proc = subprocess.run(
        [str(exe), str(script)],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
        timeout=120,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def run_check(exe: Path, spec: str, env: dict):
    proc = subprocess.run(
        [str(exe), "--check", "store", spec],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
        timeout=120,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def compare_lines(name: str, cpp, rs) -> bool:
    for index, (a, b) in enumerate(zip(cpp, rs)):
        if a != b:
            print(f"DIFF {name} line {index + 1}: oracle={a!r} rust={b!r}")
            return False
    if len(cpp) != len(rs):
        print(f"DIFF {name}: oracle lines={len(cpp)} rust lines={len(rs)}")
        return False
    return True


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def decode_hex(text: str) -> bytes:
    return b"" if text == "-" else bytes.fromhex(text)


def parse_entities_text(text: str):
    if text == "-":
        return []
    return [tuple(int(part) for part in item.split(":")) for item in text.split(",")]


def spec_entities(text: str):
    if text == "-":
        return []
    entities = []
    for item in text.split(","):
        entity_type, offset, length = (int(part) for part in item.split(":"))
        entities.append(default_entity(entity_type, offset, length))
    return entities


def selftest(cpp_lines: dict[str, list[str]]) -> bool:
    ok = True
    for name, index, expected in SELFTEST_CELLS:
        lines = cpp_lines.get(name)
        if lines is None or index >= len(lines):
            print(f"CHECK FAIL {name}[{index}]: missing line")
            ok = False
            continue
        if lines[index] != expected:
            print(f"CHECK FAIL {name}[{index}]: oracle={lines[index]!r} expected={expected!r}")
            ok = False

    for name, count in EXPECTED_ROWS.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    rows = cpp_lines.get("wire", [])

    # Prediction 1: each st byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        expected = hexs(
            details_wire(
                int(tokens[0]),
                int(tokens[1]),
                int(tokens[2]),
                decode_hex(tokens[3]),
                spec_entities(tokens[4]),
            )
        )
        row = rows[index]
        if row.startswith("st ") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: `valid` is the Python is_valid model on every parse row.
    offsets = {"p": len(ST_SPECS), "pv": len(ST_SPECS) + len(P_WIRES)}
    parsed = {}
    for kind, wires in (("p", P_WIRES), ("pv", PV_WIRES)):
        for offset, item in enumerate(wires):
            version, data = (61, item) if kind == "p" else item
            value, err, left = details_parse(data, version)
            index = offsets[kind] + offset
            parsed[index] = (value, err, left)
            row = rows[index]
            if field(row, "valid") != str(1 if is_valid(value) else 0):
                print(f"CHECK FAIL wire[{index}]: valid disagrees with the is_valid model {row!r}")
                ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` leaves nothing.
    for index, row in enumerate(rows):
        if not row.startswith(("p ", "pv ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 4: the restore is present iff valid and equals the store model.
    for index, (value, err, left) in parsed.items():
        row = rows[index]
        expected = hexs(details_store(value)) if is_valid(value) else "-"
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the store model {row!r} != {expected!r}")
            ok = False

    # Prediction 5: every printed field equals the version-aware Python parser.
    for index, (value, err, left) in parsed.items():
        row = rows[index]
        expected = [
            field(row, "ok") == str(0 if err is not None else 1),
            field(row, "errpos") == str(-1 if err is None else err),
            field(row, "left") == str(left),
            int(field(row, "sender")) == value["sender"],
            int(field(row, "stype")) == dialog_type(value["sender"]),
            int(field(row, "receiver")) == value["receiver"],
            int(field(row, "rtype")) == dialog_type(value["receiver"]),
            int(field(row, "date")) == value["date"],
            decode_hex(field(row, "text")) == value["text"],
            parse_entities_text(field(row, "entities"))
            == [(entity["type"], entity["offset"], entity["length"]) for entity in value["entities"]],
        ]
        if not all(expected):
            print(f"CHECK FAIL wire[{index}]: parser model disagrees with the row {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def check_abort_pairs(args, env) -> bool:
    for spec in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), spec, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), spec, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {spec!r}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {spec!r} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {spec!r}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc} {cpp_err[:40]!r})")
    return True


def dump(cpp_lines: dict[str, list[str]]) -> None:
    for index, row in enumerate(cpp_lines.get("wire", [])):
        print(f"[{index}] {row}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--dump", action="store_true")
    args = parser.parse_args()

    if not Path(args.cpp).exists():
        print(f"MISSING {args.cpp}")
        return 2
    if not args.dump and not Path(args.rs).exists():
        print(f"MISSING {args.rs}")
        return 2

    text = script_text([f"# {name}" for name, _ in CASES] + [line for _, body in CASES for line in body])
    digest = hashlib.md5(text.encode()).hexdigest()
    print(f"corpus md5={digest} lines={len(text.splitlines())}")

    for entry in UNMEASURED:
        print(f"unmeasured {entry}")

    scripts_dir = WORK / "scripts"
    if scripts_dir.exists():
        for child in scripts_dir.iterdir():
            child.unlink()
    scripts_dir.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    started = time.time()
    total_lines = 0
    cpp_lines: dict[str, list[str]] = {}

    for name, body in CASES:
        script = scripts_dir / f"{name}.txt"
        script.write_text(script_text(body), encoding="utf-8")
        cpp_rc, cpp_out, cpp_err = run(Path(args.cpp), script, env)
        if cpp_rc != 0:
            print(f"FAIL {name}: the oracle exited {cpp_rc}: {cpp_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        if args.dump:
            dump(cpp_lines)
            return 0
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if rs_rc != 0:
            print(f"FAIL {name}: both sides exited {rs_rc}: {rs_err!r}")
            return 1
        total_lines += len(cpp_out) + len(rs_out)
        if not compare_lines(f"{name} narration", cpp_out, rs_out):
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print(f"FLOOR FAIL: the oracle is not deterministic on {name}")
            return 1

    if not check_abort_pairs(args, env):
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
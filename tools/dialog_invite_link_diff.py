"""Judge `td::DialogInviteLink`: C++ oracle vs Rust.

    uv run python tools/dialog_invite_link_diff.py
    uv run python tools/dialog_invite_link_diff.py --selftest
    uv run python tools/dialog_invite_link_diff.py --dump

The oracle is `tools/fixtures/dialog_invite_link_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse` pair
(`td/telegram/DialogInviteLink.hpp:19-118`; the class is
`DialogInviteLink.h:19-49`):

  * an eleven-bit `uint32` flag word: bit0 `is_revoked`, bit1 `is_permanent`,
    bit7 `creates_join_request` real; bit2/3/4/5/6/8/10 derived from
    `expire_date`/`usage_limit`/`usage_count`/`edit_date`/`request_count`/
    `title`/`expired_usage_count` being non-zero; bit9 from
    `!pricing.is_empty()` (`period > 0 && amount > 0`);
  * the always-written invite link (TL string), `creator_user_id` (int64),
    `date` (int32), then the optional int32 fields in flag order, the optional
    title, the optional `StarSubscriptionPricing` (zero flag word + int32 +
    int64) and the optional expired usage count;
  * `store` has no `CHECK` and validates nothing; `parse` records unknown bits
    at offset 4 and continues, then runs
    `if (creates_join_request_) usage_limit_ = 0;`;
  * `UserId::store` is always int64 while `UserId::parse` switches at
    `Version::Support64BitIds` (33).

Criteria:

  (a) narration line by line over one fixed case: thirteen `st` shapes (the
      default object, a minimal valid link, the two booleans, a join-request
      link with a usage limit, every int32 field, a title, a pricing, a zero
      period and a zero amount, negative counts, date 0, a 300-byte link and an
      out-of-range creator) and twenty-three `p` plus four `pv` wires (each flag, the parse
      tail zeroing, unknown bits, empty and truncated wires, a trailing word,
      a non-zero pricing flag word, the four derived-bit round trips and the
      32/33 `UserId` boundary);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, every printed
      field equals the Python parse, `ok` iff `errpos == -1` with nothing left
      over, the restore equals the Python store of the parsed value, and
      `valid` equals the Python `is_valid()`.

Unmeasured (printed below): the `telegram_api` constructor, `is_valid_invite_link`,
`get_chat_invite_link_object` (needs a `UserManager`), `operator==` and
`operator<<`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/dialog_invite_link_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/dialog_invite_link_probe.exe"
WORK = REPO / "work" / "dialog_invite_link"

MAX_USER_ID = (1 << 40) - 1
INT32_MIN = -(1 << 31)
INT32_MAX = (1 << 31) - 1
INT64_MIN = -(1 << 63)
INT64_MAX = (1 << 63) - 1

FLAG_REVOKED = 1 << 0
FLAG_PERMANENT = 1 << 1
FLAG_EXPIRE = 1 << 2
FLAG_USAGE_LIMIT = 1 << 3
FLAG_USAGE_COUNT = 1 << 4
FLAG_EDIT = 1 << 5
FLAG_REQUEST = 1 << 6
FLAG_JOIN = 1 << 7
FLAG_TITLE = 1 << 8
FLAG_PRICING = 1 << 9
FLAG_EXPIRED = 1 << 10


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


def default_link(**overrides) -> dict:
    link = {
        "invite": b"",
        "title": b"",
        "creator": 0,
        "date": 0,
        "edit": 0,
        "expire": 0,
        "usage_limit": 0,
        "usage_count": 0,
        "expired": 0,
        "request": 0,
        "join": False,
        "revoked": False,
        "permanent": False,
        "period": 0,
        "amount": 0,
    }
    link.update(overrides)
    return link


def has_pricing(link: dict) -> bool:
    return not (link["period"] <= 0 or link["amount"] <= 0)


def flags_of(link: dict) -> int:
    flags = 0
    if link["revoked"]:
        flags |= FLAG_REVOKED
    if link["permanent"]:
        flags |= FLAG_PERMANENT
    if link["expire"] != 0:
        flags |= FLAG_EXPIRE
    if link["usage_limit"] != 0:
        flags |= FLAG_USAGE_LIMIT
    if link["usage_count"] != 0:
        flags |= FLAG_USAGE_COUNT
    if link["edit"] != 0:
        flags |= FLAG_EDIT
    if link["request"] != 0:
        flags |= FLAG_REQUEST
    if link["join"]:
        flags |= FLAG_JOIN
    if link["title"]:
        flags |= FLAG_TITLE
    if has_pricing(link):
        flags |= FLAG_PRICING
    if link["expired"] != 0:
        flags |= FLAG_EXPIRED
    return flags


def link_store(link: dict) -> bytes:
    flags = flags_of(link)
    data = le32(flags) + tl_string(link["invite"]) + le64(link["creator"]) + le32(link["date"])
    if flags & FLAG_EXPIRE:
        data += le32(link["expire"])
    if flags & FLAG_USAGE_LIMIT:
        data += le32(link["usage_limit"])
    if flags & FLAG_USAGE_COUNT:
        data += le32(link["usage_count"])
    if flags & FLAG_EDIT:
        data += le32(link["edit"])
    if flags & FLAG_REQUEST:
        data += le32(link["request"])
    if flags & FLAG_TITLE:
        data += tl_string(link["title"])
    if flags & FLAG_PRICING:
        data += le32(0) + le32(link["period"]) + le64(link["amount"])
    if flags & FLAG_EXPIRED:
        data += le32(link["expired"])
    return data


def is_valid(link: dict) -> bool:
    return bool(link["invite"]) and 0 < link["creator"] <= MAX_USER_ID and link["date"] > 0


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
        """`fetch_string` (`tl_parsers.h:122-171`): the short form consumes only
        the 4-byte header chunk plus `(len >> 2) << 2`, so a 0..3-byte string is
        read out of the header itself."""
        if self.err is not None:
            return b""
        if len(self.data) - self.pos < 4:
            self.fail()
            return b""
        header = self.pos
        self.pos += 4
        first = self.data[header]
        if first < 254:
            size = first
            data_start = header + 1
            aligned = (size >> 2) << 2
        elif first == 254:
            size = self.data[header + 1] | (self.data[header + 2] << 8) | (self.data[header + 3] << 16)
            data_start = header + 4
            aligned = (size + 3) & ~3
        else:
            if len(self.data) - self.pos < 4:
                self.fail()
                return b""
            self.pos += 4
            size = int.from_bytes(self.data[header + 1 : header + 8], "little")
            data_start = header + 8
            aligned = (size + 3) & ~3
        if len(self.data) - self.pos < aligned:
            self.fail()
            return b""
        self.pos += aligned
        return self.data[data_start : data_start + size]


def link_parse(data: bytes, version: int):
    reader = Reader(data)
    flags = reader.i32() & 0xFFFFFFFF
    if flags & ~0x7FF:
        reader.fail()
    link = default_link()
    link["invite"] = reader.string()
    link["creator"] = reader.i64() if version >= 33 else reader.i32()
    link["date"] = reader.i32()
    if flags & FLAG_EXPIRE:
        link["expire"] = reader.i32()
    if flags & FLAG_USAGE_LIMIT:
        link["usage_limit"] = reader.i32()
    if flags & FLAG_USAGE_COUNT:
        link["usage_count"] = reader.i32()
    if flags & FLAG_EDIT:
        link["edit"] = reader.i32()
    if flags & FLAG_REQUEST:
        link["request"] = reader.i32()
    if flags & FLAG_TITLE:
        link["title"] = reader.string()
    if flags & FLAG_PRICING:
        inner = reader.i32() & 0xFFFFFFFF
        if inner != 0:
            reader.fail()
        link["period"] = reader.i32()
        link["amount"] = reader.i64()
    if flags & FLAG_EXPIRED:
        link["expired"] = reader.i32()
    link["revoked"] = bool(flags & FLAG_REVOKED)
    link["permanent"] = bool(flags & FLAG_PERMANENT)
    link["join"] = bool(flags & FLAG_JOIN)
    if link["join"]:
        link["usage_limit"] = 0
    if reader.err is None and reader.pos != len(data):
        reader.fail()
    return link, reader.err, reader.left()


LONG_INVITE = bytes(range(256)) + bytes(range(44))


def spec_store(
    creator, date, invite, title, revoked, permanent, expire, usage_limit, usage_count, edit, request, join, period,
    amount, expired
) -> bytes:
    return link_store(
        default_link(
            creator=creator,
            date=date,
            invite=invite,
            title=title,
            revoked=bool(revoked),
            permanent=bool(permanent),
            expire=expire,
            usage_limit=usage_limit,
            usage_count=usage_count,
            edit=edit,
            request=request,
            join=bool(join),
            period=period,
            amount=amount,
            expired=expired,
        )
    )


ST_SPECS = [
    "0 0 - - 0 0 0 0 0 0 0 0 0 0 0",  # the default object: 20 bytes
    "5 1600000000 aa - 0 0 0 0 0 0 0 0 0 0 0",  # a minimal valid link
    "5 1600000000 aa - 1 1 0 0 0 0 0 0 0 0 0",  # both real booleans
    "5 1600000000 aa - 0 0 0 10 0 0 0 1 0 0 0",  # join request with a usage limit
    "7 1600000000 6869 - 0 0 1700000000 25 3 1600000100 2 0 0 0 1",  # every int32 field
    "5 1600000000 aa 6869 0 0 0 0 0 0 0 0 0 0 0",  # a title
    "5 1600000000 aa - 0 0 0 0 0 0 0 0 30 100 0",  # a pricing: bit9
    "5 1600000000 aa - 0 0 0 0 0 0 0 0 0 100 0",  # a zero period keeps bit9 clear
    "5 1600000000 aa - 0 0 0 0 0 0 0 0 30 0 0",  # a zero amount keeps bit9 clear
    "5 1600000000 aa - 0 0 0 -5 -7 0 -3 0 0 0 0",  # negative counts are stored as-is
    "5 0 - - 0 0 0 0 0 0 0 0 0 0 0",  # date 0: store does not validate
    f"1099511627776 1600000000 aa - 0 0 0 0 0 0 0 0 0 0 0",  # a creator beyond MAX_USER_ID
    f"5 1600000000 {LONG_INVITE.hex()} - 0 0 0 0 0 0 0 0 0 0 0",  # a 300-byte link: the fe prefix
]

P_WIRES = [
    le32(0) + tl_string(b"") + le64(0) + le32(0),  # the default wire
    le32(0) + tl_string(b"aa") + le64(5) + le32(1600000000),  # a minimal valid wire
    le32(FLAG_REVOKED | FLAG_PERMANENT) + tl_string(b"aa") + le64(5) + le32(1),  # the two real booleans
    le32(FLAG_JOIN) + tl_string(b"aa") + le64(5) + le32(1),  # bit7 alone
    le32(FLAG_JOIN | FLAG_USAGE_LIMIT) + tl_string(b"aa") + le64(5) + le32(1) + le32(10),  # bit3 is zeroed
    (
        le32(0x77F)
        + tl_string(b"aa")
        + le64(5)
        + le32(1)
        + le32(1700000000)
        + le32(25)
        + le32(3)
        + le32(1600000100)
        + le32(2)
        + tl_string(b"hi")
        + le32(0)
        + le32(30)
        + le64(100)
        + le32(1)
    ),  # every bit but bit7: the usage limit survives
    (
        le32(0x7FF)
        + tl_string(b"aa")
        + le64(5)
        + le32(1)
        + le32(1700000000)
        + le32(25)
        + le32(3)
        + le32(1600000100)
        + le32(2)
        + tl_string(b"hi")
        + le32(0)
        + le32(30)
        + le64(100)
        + le32(1)
    ),  # every bit: the parse tail drops the usage limit
    le32(0x800) + tl_string(b"aa") + le64(5) + le32(1),  # an unknown bit -> errpos 4
    b"",  # empty wire -> errpos 0
    le32(0) + tl_string(b"") + le64(5),  # the date is missing -> errpos 16
    le32(0) + bytes([5, 0, 0, 0]),  # a 5-byte string body is missing -> errpos 4
    le32(0) + tl_string(b"aa") + le64(5) + le32(1) + le32(0),  # one trailing word -> errpos 20
    (
        le32(FLAG_PRICING) + tl_string(b"aa") + le64(5) + le32(1) + le32(1) + le32(30) + le64(100)
    ),  # a non-zero pricing flag word -> errpos 20
    le32(FLAG_TITLE) + tl_string(b"aa") + le64(5) + le32(1) + tl_string(b""),  # an empty title drops bit8
    le32(FLAG_USAGE_LIMIT) + tl_string(b"aa") + le64(5) + le32(1) + le32(0),  # a zero usage limit drops bit3
    le32(FLAG_PRICING) + tl_string(b"aa") + le64(5) + le32(1) + le32(0) + le32(0) + le64(0),  # an empty pricing
    le32(FLAG_PRICING) + tl_string(b"aa") + le64(5) + le32(1) + le32(0) + le32(5) + le64(0),  # amount 0 drops bit9
    le32(0) + tl_string(b"") + le64(5) + le32(5),  # an empty link: valid=0
    le32(0) + tl_string(b"aa") + le64(0) + le32(0),  # creator 0 and date 0: valid=0
    le32(0x7FF) + tl_string(b"") + le64(5) + le32(0),  # all bits, truncated after the date
    le32(FLAG_REQUEST | FLAG_EXPIRED) + tl_string(b"ab") + le64(7) + le32(9) + le32(3) + le32(4),  # request+expired
    le32(FLAG_PRICING) + tl_string(b"aa") + le64(5) + le32(1) + le32(0) + le32(-5) + le64(100),  # -5 days is empty
    le32(FLAG_PRICING) + tl_string(b"aa") + le64(5) + le32(1) + le32(0) + le32(30) + le64(-1),  # -1 star is empty
]

PV_WIRES = [
    (32, le32(0) + tl_string(b"ab") + le32(7) + le32(5)),  # the narrow layout
    (33, le32(0) + tl_string(b"ab") + le64(7) + le32(5)),  # the wide layout at 33
    (32, le32(0) + tl_string(b"ab") + le64(7) + le32(5)),  # the wide layout read at 32: date 0, a trailing word
    (33, le32(0) + tl_string(b"ab") + le32(7) + le32(5)),  # the narrow layout at 33: the date is missing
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

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES) + len(PV_WIRES)}

SELFTEST_CELLS = [
    ("wire", 0, "st len=20 bytes=0000000000000000000000000000000000000000"),
    ("wire", 3, "st len=24 bytes=8800000001aa0000050000000000000000105e5f0a000000"),
    (
        "wire",
        4,
        "st len=44 bytes=7c04000002686900070000000000000000105e5f00f15365190000000300000064105e5f0200000001000000",
    ),
    ("wire", 9, "st len=32 bytes=5800000001aa0000050000000000000000105e5ffbfffffff9fffffffdffffff"),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 valid=0 invite=- creator=0 date=0 title=- revoked=0 permanent=0 expire=0 "
        "usage_limit=0 usage_count=0 edit=0 request=0 join=0 period=0 amount=0 expired=0 "
        "restore=0000000000000000000000000000000000000000",
    ),
    (
        "wire",
        17,
        "p ok=1 errpos=-1 left=0 valid=1 invite=6161 creator=5 date=1 title=- revoked=0 permanent=0 expire=0 "
        "usage_limit=0 usage_count=0 edit=0 request=0 join=1 period=0 amount=0 expired=0 "
        "restore=8000000002616100050000000000000001000000",
    ),
    (
        "wire",
        19,
        "p ok=1 errpos=-1 left=0 valid=1 invite=6161 creator=5 date=1 title=6869 revoked=1 permanent=1 "
        "expire=1700000000 usage_limit=0 usage_count=3 edit=1600000100 request=2 join=1 period=30 amount=100 "
        "expired=1 restore=f70700000261610005000000000000000100000000f153650300000064105e5f02000000026869"
        "00000000001e000000640000000000000001000000",
    ),
    (
        "wire",
        20,
        "p ok=0 errpos=4 left=0 valid=0 invite=- creator=0 date=0 title=- revoked=0 permanent=0 expire=0 "
        "usage_limit=0 usage_count=0 edit=0 request=0 join=0 period=0 amount=0 expired=0 "
        "restore=0000000000000000000000000000000000000000",
    ),
    (
        "wire",
        23,
        "p ok=0 errpos=8 left=0 valid=0 invite=- creator=0 date=0 title=- revoked=0 permanent=0 expire=0 "
        "usage_limit=0 usage_count=0 edit=0 request=0 join=0 period=0 amount=0 expired=0 "
        "restore=0000000000000000000000000000000000000000",
    ),
    (
        "wire",
        25,
        "p ok=0 errpos=24 left=0 valid=1 invite=6161 creator=5 date=1 title=- revoked=0 permanent=0 expire=0 "
        "usage_limit=0 usage_count=0 edit=0 request=0 join=0 period=0 amount=0 expired=0 "
        "restore=0000000002616100050000000000000001000000",
    ),
    (
        "wire",
        34,
        "p ok=1 errpos=-1 left=0 valid=1 invite=6161 creator=5 date=1 title=- revoked=0 permanent=0 expire=0 "
        "usage_limit=0 usage_count=0 edit=0 request=0 join=0 period=-5 amount=100 expired=0 "
        "restore=0000000002616100050000000000000001000000",
    ),
    (
        "wire",
        39,
        "pv version=33 ok=0 errpos=16 left=0 valid=0 invite=6162 creator=21474836487 date=0 title=- revoked=0 "
        "permanent=0 expire=0 usage_limit=0 usage_count=0 edit=0 request=0 join=0 period=0 amount=0 expired=0 "
        "restore=0000000002616200070000000500000000000000",
    ),
]

DERIVED_CELLS = 5

UNMEASURED = [
    "the telegram_api constructor, is_valid_invite_link, get_chat_invite_link_object (needs a UserManager), "
    "operator== and operator<< are outside this lane",
]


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

    # Prediction 1: each st byte string equals the Python store model.
    st_models = []
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        expected = hexs(
            spec_store(
                int(tokens[0]),
                int(tokens[1]),
                decode_hex(tokens[2]),
                decode_hex(tokens[3]),
                int(tokens[4]),
                int(tokens[5]),
                int(tokens[6]),
                int(tokens[7]),
                int(tokens[8]),
                int(tokens[9]),
                int(tokens[10]),
                int(tokens[11]),
                int(tokens[12]),
                int(tokens[13]),
                int(tokens[14]),
            )
        )
        row = rows[index]
        if row.startswith("st ") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2..5: parse rows against the Python parser and store model.
    offsets = {"p": len(ST_SPECS), "pv": len(ST_SPECS) + len(P_WIRES)}
    parsed = {}
    for kind, wires in (("p", P_WIRES), ("pv", PV_WIRES)):
        for offset, item in enumerate(wires):
            version, data = (61, item) if kind == "p" else item
            value, err, left = link_parse(data, version)
            index = offsets[kind] + offset
            parsed[index] = (value, err, left)
            row = rows[index]
            expected = [
                field(row, "ok") == str(0 if err is not None else 1),
                field(row, "errpos") == str(-1 if err is None else err),
                field(row, "left") == str(left),
                field(row, "valid") == str(1 if is_valid(value) else 0),
                decode_hex(field(row, "invite")) == value["invite"],
                int(field(row, "creator")) == value["creator"],
                int(field(row, "date")) == value["date"],
                decode_hex(field(row, "title")) == value["title"],
                int(field(row, "revoked")) == (1 if value["revoked"] else 0),
                int(field(row, "permanent")) == (1 if value["permanent"] else 0),
                int(field(row, "expire")) == value["expire"],
                int(field(row, "usage_limit")) == value["usage_limit"],
                int(field(row, "usage_count")) == value["usage_count"],
                int(field(row, "edit")) == value["edit"],
                int(field(row, "request")) == value["request"],
                int(field(row, "join")) == (1 if value["join"] else 0),
                int(field(row, "period")) == value["period"],
                int(field(row, "amount")) == value["amount"],
                int(field(row, "expired")) == value["expired"],
                field(row, "restore") == hexs(link_store(value)),
            ]
            if not all(expected):
                print(f"CHECK FAIL wire[{index}]: parser/store model disagrees with the row {row!r}")
                ok = False

    # Prediction 3 is folded in above (ok/errpos/left); keep the count explicit.
    for index, row in enumerate(rows):
        if not row.startswith(("p ", "pv ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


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

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
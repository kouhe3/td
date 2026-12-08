"""Judge `td::GiveawayParameters`: C++ oracle vs Rust.

    uv run python tools/giveaway_parameters_diff.py
    uv run python tools/giveaway_parameters_diff.py --selftest
    uv run python tools/giveaway_parameters_diff.py --dump

The oracle is `tools/fixtures/giveaway_parameters_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`td/telegram/GiveawayParameters.hpp:14-63`):

  * a `uint32` flag word with five bits: real `only_new_subscribers` (bit0) and
    `winners_are_visible` (bit3) with no payload, and the derived bit1/bit2/bit4
    from the two lists and the prize being non-empty;
  * the unconditional `boosted_channel_id` (a `ChannelId`, int64 on the wire),
    the optional `additional_channel_ids` (`int32` count then an int64 each),
    **`date` (int32, between the two optional list segments)**, the optional
    `country_codes` (`int32` count then a TL string each) and the optional
    `prize_description` (TL string);
  * `ChannelId::parse` switches at `Version::Support64BitIds`, measured as 33:
    an int64 from there on, an int32 sign-extended below (this lane pins the
    32/33 boundary that F627 left at 32);
  * `is_valid()` does not gate the store, and there is no CHECK, no parse-time
    validation and no versioned payload field: nothing aborts and nothing is
    reset.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (the default
      object, each real flag, each derived list, the all-bits object, a negative
      int64/int32 pair, an empty country-code element and a 260-byte prize) and
      twenty `p` wires (the default, bit flips that disagree with the payload,
      an empty vector with its bit set, an empty prize, an unknown bit above the
      fifth, truncation at every field, the vector count guard, a missing date
      after the additional ids, a truncated string body and trailing bytes) plus
      five `pv` wires pinning the 32/33 `ChannelId` boundary;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is 16 zero bytes, `ok` iff `errpos == -1` with nothing left over,
      the restore equals the store model of the Python parse, and every printed
      field equals the version-aware Python parser.

Unmeasured (printed below): the object face (`is_valid`, `get_channel_ids`, the
two `get_input_store_payment_*` constructors, `get_giveaway_parameters_object`
and the comparison) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/giveaway_parameters_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/giveaway_parameters_probe.exe"
WORK = REPO / "work" / "giveaway_parameters"

SUPPORT_64_BIT_IDS = 33
INT64_MIN = -(1 << 63)
INT64_MAX = (1 << 63) - 1
INT32_MIN = -(1 << 31)
INT32_MAX = (1 << 31) - 1

LONG_PRIZE = "a" * 260
LONG_COUNTRY = "x" * 300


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


def giveaway_wire(boosted: int, only: bool, visible: bool, additional, date: int, countries, prize: bytes) -> bytes:
    flags = (
        (1 if only else 0)
        | (2 if additional else 0)
        | (4 if countries else 0)
        | (8 if visible else 0)
        | (16 if prize else 0)
    )
    data = le32(flags) + le64(boosted)
    if additional:
        data += le32(len(additional)) + b"".join(le64(value) for value in additional)
    data += le32(date)
    if countries:
        data += le32(len(countries)) + b"".join(tl_string(value) for value in countries)
    if prize:
        data += tl_string(prize)
    return data


def header_wire(flags: int, boosted: int = 0, date: int = 0) -> bytes:
    return le32(flags) + le64(boosted) + le32(date)


ST_SPECS = [
    "st 0 0 0 - 0 - -",  # the default object: 16 zero bytes
    "st 1 1 0 - 0 - -",  # bit0, the real only_new_subscribers flag
    "st 2 0 1 - 0 - -",  # bit3, the real winners_are_visible flag
    "st 3 0 0 7,8 0 - -",  # bit1: two additional channel ids
    "st 4 0 0 - 9 us,gb -",  # bit2: two country codes
    "st 5 0 0 - 0 - prize",  # bit4: the prize description
    'st 1000000000000 1 1 5,-3 1234567890 us,"",gb grand_prize',  # all five bits
    "st -9223372036854775808 0 0 - -2147483648 - -",  # int64 and int32 extremes
    f"st 6 0 0 - 0 {LONG_COUNTRY} {LONG_PRIZE}",  # 300-byte country, 260-byte prize
]

P_WIRES = [
    header_wire(0),  # the default object: 16 zero bytes
    header_wire(1, 5, 7),  # only_new_subscribers alone
    header_wire(8, 5, 7),  # winners_are_visible alone
    header_wire(2, 5, 0) + le32(0),  # bit1 set but the vector is empty: derived -> drops
    header_wire(4, 5, 0) + le32(0),  # bit2 set but the vector is empty
    header_wire(16, 5, 0) + tl_string(b""),  # bit4 set but the prize is empty
    header_wire(32, 5, 0),  # an unknown bit above the fifth -> errpos 4
    b"",  # empty wire -> errpos 0
    le32(0),  # flags only, the boosted id is missing -> errpos 4
    le32(0) + le64(5),  # the date is missing -> errpos 12
    le32(2) + le64(5) + le32(1) + le64(7) + le32(9),  # one additional id then date
    le32(2) + le64(5) + le32(13) + le64(7) + le32(9),  # count 13 against 12 bytes left -> guard
    le32(2) + le64(5) + le32(2) + le64(7),  # the second id is missing -> errpos 24
    le32(2) + le64(5) + le32(1) + le64(7),  # the date after the ids is missing -> errpos 20
    le32(4) + le64(5) + le32(3) + le32(2) + tl_string(b"us") + tl_string(b"gb"),  # two codes, date 3
    le32(4) + le64(5) + le32(0) + le32(1) + tl_string(b""),  # one empty code: the vector stays non-empty
    le32(16) + le64(5) + le32(0) + tl_string(b"hello"),  # the prize alone
    header_wire(0) + le32(0),  # one trailing word -> errpos 16
    (
        le32(31)
        + le64(5)
        + le32(1)
        + le64(7)
        + le32(9)
        + le32(1)
        + tl_string(b"us")
        + tl_string(b"p")
    ),  # all five bits
    le32(4) + le64(5) + le32(0) + le32(1) + bytes([5, 0, 0, 0]),  # a 5-byte string body is missing -> errpos 24
]

PV_WIRES = [
    (32, le32(0) + le32(-5) + le32(9)),  # the narrow layout: an int32 channel id and the date
    (33, le32(0) + le32(-5) + le32(9)),  # the same 12 bytes at 33: the date is missing -> errpos 12
    (33, header_wire(0, -5, 9)),  # the wide layout at 33
    (32, header_wire(0, -5, 9)),  # the wide layout read at 32: the date is the id's high half
    (32, le32(2) + le32(-5) + le32(1) + le32(7) + le32(9)),  # narrow additional ids and date
]

WIRE = (
    ["# st"]
    + ST_SPECS
    + ["# p"]
    + [f"p {hexs(data)}" for data in P_WIRES]
    + ["# pv"]
    + [f"pv {version} {hexs(data)}" for version, data in PV_WIRES]
)

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000000000000000000000000000"),
    (
        "wire",
        6,
        "st len=64 bytes=1f0000000010a5d4e8000000020000000500000000000000fdffffffffffffffd2029649030000000275730000000000026762000b6772616e645f7072697a65",
    ),
    (
        "wire",
        9,
        'p ok=1 errpos=-1 left=0 boosted=0 additional=- only=0 visible=0 date=0 countries=- prize="" '
        "restore=00000000000000000000000000000000",
    ),
    (
        "wire",
        19,
        'p ok=1 errpos=-1 left=0 boosted=5 additional=7 only=0 visible=0 date=9 countries=- prize="" '
        "restore=02000000050000000000000001000000070000000000000009000000",
    ),
    (
        "wire",
        20,
        'p ok=0 errpos=16 left=0 boosted=5 additional=- only=0 visible=0 date=0 countries=- prize="" '
        "restore=00000000050000000000000000000000",
    ),
    (
        "wire",
        23,
        'p ok=1 errpos=-1 left=0 boosted=5 additional=- only=0 visible=0 date=3 countries=us,gb prize="" '
        "restore=04000000050000000000000003000000020000000275730002676200",
    ),
    (
        "wire",
        24,
        'p ok=1 errpos=-1 left=0 boosted=5 additional=- only=0 visible=0 date=0 countries="" prize="" '
        "restore=040000000500000000000000000000000100000000000000",
    ),
    (
        "wire",
        28,
        'p ok=0 errpos=24 left=0 boosted=5 additional=- only=0 visible=0 date=0 countries="" prize="" '
        "restore=040000000500000000000000000000000100000000000000",
    ),
    (
        "wire",
        29,
        'pv version=32 ok=1 errpos=-1 left=0 boosted=-5 additional=- only=0 visible=0 date=9 countries=- prize="" '
        "restore=00000000fbffffffffffffff09000000",
    ),
    (
        "wire",
        30,
        "pv version=33 ok=0 errpos=12 left=0 boosted=42949672955 additional=- only=0 visible=0 date=0 countries=- "
        'prize="" restore=00000000fbffffff0900000000000000',
    ),
    (
        "wire",
        33,
        'pv version=32 ok=1 errpos=-1 left=0 boosted=-5 additional=7 only=0 visible=0 date=9 countries=- prize="" '
        "restore=02000000fbffffffffffffff01000000070000000000000009000000",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES) + len(PV_WIRES)}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: is_valid, get_channel_ids, the two get_input_store_payment_* constructors, "
    "get_giveaway_parameters_object and the comparison need a live Td",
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

    def channel(self, version: int) -> int:
        return self.i64() if version >= SUPPORT_64_BIT_IDS else self.i32()

    def vector_len(self):
        size = self.i32() & 0xFFFFFFFF
        if self.left() < size:
            self.fail()
            return None
        return size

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


def giveaway_parse(data: bytes, version: int):
    reader = Reader(data)
    flags = reader.i32() & 0xFFFFFFFF
    if flags & ~0x1F:
        reader.fail()
    boosted = reader.channel(version)
    additional = []
    if flags & 2:
        count = reader.vector_len()
        if count is not None:
            additional = [reader.channel(version) for _ in range(count)]
    date = reader.i32()
    countries = []
    if flags & 4:
        count = reader.vector_len()
        if count is not None:
            countries = [reader.string() for _ in range(count)]
    prize = reader.string() if flags & 16 else b""
    if reader.err is None and reader.pos != len(data):
        reader.fail()
    value = {
        "boosted": boosted,
        "additional": additional,
        "only": bool(flags & 1),
        "visible": bool(flags & 8),
        "date": date,
        "countries": countries,
        "prize": prize,
    }
    return value, reader.err, reader.left()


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


def unescape(text: str) -> bytes:
    if text == '""':
        return b""
    out = bytearray()
    index = 0
    while index < len(text):
        if text[index] == "\\" and index + 1 < len(text) and text[index + 1] == "x":
            out.append(int(text[index + 2 : index + 4], 16))
            index += 4
        else:
            out.append(ord(text[index]))
            index += 1
    return bytes(out)


def parse_list(text: str, empty_item: bool):
    if text == "-":
        return []
    return [unescape(item) if empty_item else int(item) for item in text.split(",")]


def model_wire_from_fields(row: str) -> bytes:
    return giveaway_wire(
        int(field(row, "boosted")),
        field(row, "only") == "1",
        field(row, "visible") == "1",
        parse_list(field(row, "additional"), False),
        int(field(row, "date")),
        parse_list(field(row, "countries"), True),
        unescape(field(row, "prize")),
    )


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
            giveaway_wire(
                int(tokens[1]),
                tokens[2] == "1",
                tokens[3] == "1",
                parse_list(tokens[4], False),
                int(tokens[5]),
                parse_list(tokens[6], True),
                b"" if tokens[7] == "-" else unescape(tokens[7]),
            )
        )
        row = rows[index]
        if row.startswith("st ") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is 16 zero bytes.
    if rows[0] != "st len=16 bytes=" + "00" * 16:
        print(f"CHECK FAIL wire[0]: the default object is not 16 zero bytes {rows[0]!r}")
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

    # Prediction 4: the restore equals the store model of the printed fields.
    for index, row in enumerate(rows):
        if not row.startswith(("p ", "pv ")):
            continue
        if field(row, "restore") != hexs(model_wire_from_fields(row)):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the store model {row!r}")
            ok = False

    # Prediction 5: every printed field equals the version-aware Python parser.
    offsets = {"p": len(ST_SPECS), "pv": len(ST_SPECS) + len(P_WIRES)}
    for kind, wires in (("p", P_WIRES), ("pv", PV_WIRES)):
        for offset, item in enumerate(wires):
            version, data = (61, item) if kind == "p" else item
            value, err, left = giveaway_parse(data, version)
            row = rows[offsets[kind] + offset]
            expected = [
                field(row, "ok") == str(0 if err is not None else 1),
                field(row, "errpos") == str(-1 if err is None else err),
                field(row, "left") == str(left),
                int(field(row, "boosted")) == value["boosted"],
                parse_list(field(row, "additional"), False) == value["additional"],
                (field(row, "only") == "1") == value["only"],
                (field(row, "visible") == "1") == value["visible"],
                int(field(row, "date")) == value["date"],
                parse_list(field(row, "countries"), True) == value["countries"],
                unescape(field(row, "prize")) == value["prize"],
            ]
            if not all(expected):
                print(f"CHECK FAIL wire[{offsets[kind] + offset}]: parser model disagrees with the row {row!r}")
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
        script.write_text(script_text(body))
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
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
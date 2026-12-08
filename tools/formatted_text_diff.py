"""Judge `td::FormattedText` (`td/telegram/MessageEntity.hpp`): C++ oracle vs Rust.

    uv run python tools/formatted_text_diff.py
    uv run python tools/formatted_text_diff.py --selftest

The oracle is `tools/fixtures/formatted_text_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `FormattedText`/`MessageEntity`
`store`/`parse` template pair (`td/telegram/MessageEntity.hpp:17-70`) plus
`remove_empty_entities` (`td/telegram/MessageEntity.cpp:1484-1505`):

  * `FormattedText::store` writes `text` then `store(vector<MessageEntity>)`;
  * a `MessageEntity` is `type`/`offset`/`length` (`int32`) then the type's own
    field: `PreCode`/`TextUrl` an `argument` string, `MentionName` a `user_id`
    `int64`, `MediaTimestamp` an `int32`, `CustomEmoji` a `custom_emoji_id`
    `int64`, `FormattedDate` a `date`+`flags` `int32` pair;
  * `td::parse(enum)` is a raw `static_cast`, so an out-of-range type is
    accepted and reads no extra field;
  * `parse(vector)` reads the count as `uint32` and refuses it when the
    remaining **byte** count is smaller (`tl_helpers.h:170-179`);
  * `FormattedText::parse` runs `remove_empty_entities`: drop `length <= 0`, a
    `TextUrl` with an empty `argument`, a `MentionName` whose `user_id` is not
    `0 < id <= MAX_USER_ID`, a `CustomEmoji` with id `0`, and a `FormattedDate`
    with `date <= 0`.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for the empty
      object, every element kind, the conditional fields, the out-of-enum type
      and the >253-byte string prefixes, plus `p` shapes for clean round-trips,
      dropped entities, truncations, a bad vector count and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row —
      the empty text + no entities object is exactly 8 bytes, `ok` iff
      `errpos == -1` with nothing left over, and every `st` byte string equals
      the Python-built wire for the same fields.

Unmeasured (printed below): the object face (`get_formatted_text`,
`fix_formatted_text`, `get_text_entities_object`, the printers and
`FormattedText::operator==`) needs a live `Td` or is judged by the existing
`fact_check`/`ai_compose_tone_example` lanes.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/formatted_text_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/formatted_text_probe.exe"
WORK = REPO / "work" / "formatted_text"

# `MessageEntity::Type` wire values (`td/telegram/MessageEntity.h:35-61`).
MENTION, HASHTAG, BOT_COMMAND, URL, EMAIL = 0, 1, 2, 3, 4
BOLD, ITALIC, CODE, PRE, PRE_CODE, TEXT_URL = 5, 6, 7, 8, 9, 10
MENTION_NAME, CASHTAG, PHONE, UNDERLINE, STRIKE, BLOCK_QUOTE = 11, 12, 13, 14, 15, 16
BANK_CARD, MEDIA_TIMESTAMP, SPOILER, CUSTOM_EMOJI, EXPANDABLE, FORMATTED_DATE = 17, 18, 19, 20, 21, 22
TON_ADDRESS, SIZE = 23, 24

MAX_USER_ID = (1 << 40) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def tl_string(data: bytes) -> bytes:
    n = len(data)
    if n < 254:
        prefix = bytes([n])
    elif n < (1 << 24):
        prefix = bytes([254, n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF])
    else:
        prefix = bytes([255]) + (n & 0xFFFFFFFF).to_bytes(4, "little") + b"\x00\x00\x00"
    body = prefix + data
    return body + b"\x00" * ((-len(body)) % 4)


def entity(type_: int, offset: int, length: int, extra: bytes = b"") -> bytes:
    return le32(type_) + le32(offset) + le32(length) + extra


def ft_wire(text: bytes, ents: list[bytes]) -> bytes:
    return tl_string(text) + le32(len(ents)) + b"".join(ents)


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


# st constructions: (text-hex, entity-spec). The entity spec is the probe's
# `<type>:<offset>:<length>[:extra]` form.
ST_SPECS = [
    ("-", "-"),  # empty text, no entities
    ("68656c6c6f", "-"),  # "hello"
    ("-", "5:0:1"),  # Bold
    ("-", "9:0:1:707265"),  # PreCode "pre"
    ("-", "10:0:1:-"),  # TextUrl, empty argument (stored, dropped on parse)
    ("-", "10:0:1:68747470"),  # TextUrl "http"
    ("-", "11:0:1:12345"),  # MentionName valid
    ("-", "11:0:1:0"),  # MentionName invalid (dropped on parse)
    ("-", "11:0:1:1099511627776"),  # MentionName id = MAX+1 (invalid)
    ("-", "11:0:1:1099511627775"),  # MentionName id = MAX (valid)
    ("-", "18:0:1:60"),  # MediaTimestamp
    ("-", "20:0:1:999"),  # CustomEmoji valid
    ("-", "20:0:1:0"),  # CustomEmoji id 0 (dropped)
    ("-", "22:0:1:1700000000:16"),  # FormattedDate valid
    ("-", "22:0:1:0:16"),  # FormattedDate date 0 (dropped)
    ("-", "23:0:1"),  # TonAddress
    ("-", "24:0:1"),  # Size sentinel
    ("-", "99:0:1"),  # out-of-enum type
    ("-", "5:0:0"),  # zero length (dropped)
    ("-", "5:-1:1"),  # negative length (dropped)
    ("-", "5:0:1,6:0:1,7:0:1,14:0:1,15:0:1,19:0:1"),  # six grammar kinds
    ("68656c6c6f", "5:0:5,6:0:2"),  # text + two entities
    ("-", "5:0:1,5:1:1,5:2:1,5:3:1"),  # four same-type
    ("61" * 260, "5:0:1"),  # 260-byte text: `fe` prefix
    ("61" * 300, "-"),  # 300-byte text
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    b"",  # empty wire
    le32(0),  # text "" then count missing
    ft_wire(b"", []),  # text "" count 0 -> clean empty
    ft_wire(b"hello", []),  # round-trip text only
    ft_wire(b"", [entity(BOLD, 0, 1)]),  # round-trip Bold
    ft_wire(b"", [entity(TEXT_URL, 0, 1)]),  # TextUrl with the argument field missing -> error
    ft_wire(b"", [entity(TEXT_URL, 0, 1, tl_string(b""))]),  # TextUrl empty argument -> dropped
    ft_wire(b"", [entity(TEXT_URL, 0, 1, tl_string(b"http"))]),  # TextUrl kept
    ft_wire(b"", [entity(PRE_CODE, 0, 1, tl_string(b"pre"))]),  # PreCode kept
    ft_wire(b"", [entity(MENTION_NAME, 0, 1, le64(0))]),  # MentionName 0 -> dropped
    ft_wire(b"", [entity(MENTION_NAME, 0, 1, le64(12345))]),  # MentionName kept
    ft_wire(b"", [entity(CUSTOM_EMOJI, 0, 1, le64(0))]),  # CustomEmoji 0 -> dropped
    ft_wire(b"", [entity(CUSTOM_EMOJI, 0, 1, le64(999))]),  # CustomEmoji kept
    ft_wire(b"", [entity(FORMATTED_DATE, 0, 1, le32(0) + le32(16))]),  # date 0 -> dropped
    ft_wire(b"", [entity(FORMATTED_DATE, 0, 1, le32(1700000000) + le32(16))]),  # kept
    ft_wire(b"", [entity(MEDIA_TIMESTAMP, 0, 1, le32(60))]),  # MediaTimestamp kept
    ft_wire(b"", [entity(99, 0, 1)]),  # out-of-enum type kept
    ft_wire(b"", [entity(BOLD, 0, 0)]),  # zero length -> dropped
    ft_wire(b"", [entity(BOLD, 0, 1), entity(ITALIC, 0, 1)]),  # two kept
    ft_wire(b"a" * 260, []),  # 260-byte text: `fe` prefix round-trip
    ft_wire(b"x", []) + b"\x00\x00\x00\x00",  # trailing 4 zero bytes -> fetch_end error
    ft_wire(b"hello", [])[:-2],  # truncated text padding -> error
    ft_wire(b"", [entity(BOLD, 0, 1)])[:-4],  # truncated entity -> error
    le32(0) + le32(20),  # count 20 > left 0 -> vector guard error
    le32(0) + le32(0xFFFFFFFF),  # negative count as uint32 -> vector guard error
    le32(0) + le32(8) + b"\x00" * 8,  # count 8 == left 8 -> guard passes, parse errors
]

WIRE = [f"st {text} {ents}" for text, ents in ST_SPECS] + [f"p {hexs(wire)}" for wire in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

# Hand-pinned cells (index into the `wire` case); see `selftest`.
SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=0000000000000000"),
    ("wire", 3, "st len=24 bytes=000000000100000009000000000000000100000003707265"),
    ("wire", 5, "st len=28 bytes=00000000010000000a00000000000000010000000468747470000000"),
    ("wire", 9, "st len=28 bytes=00000000010000000b0000000000000001000000ffffffffff000000"),
    ("wire", 13, "st len=28 bytes=000000000100000016000000000000000100000000f1536510000000"),
    (
        "wire",
        20,
        "st len=80 bytes=00000000060000000500000000000000010000000600000000000000010000000700000000000000010000000e00000000000000010000000f0000000000000001000000130000000000000001000000",
    ),
    ("wire", 25, "p ok=0 errpos=0 left=0 text=- ents=- restore=0000000000000000"),
    ("wire", 27, "p ok=1 errpos=-1 left=0 text=- ents=- restore=0000000000000000"),
    ("wire", 31, "p ok=1 errpos=-1 left=0 text=- ents=- restore=0000000000000000"),
    ("wire", 33, "p ok=1 errpos=-1 left=0 text=- ents=9:0:1:707265 restore=000000000100000009000000000000000100000003707265"),
    ("wire", 35, "p ok=1 errpos=-1 left=0 text=- ents=11:0:1:12345 restore=00000000010000000b00000000000000010000003930000000000000"),
    ("wire", 37, "p ok=1 errpos=-1 left=0 text=- ents=20:0:1:999 restore=0000000001000000140000000000000001000000e703000000000000"),
    ("wire", 39, "p ok=1 errpos=-1 left=0 text=- ents=22:0:1:1700000000:16 restore=000000000100000016000000000000000100000000f1536510000000"),
    ("wire", 41, "p ok=1 errpos=-1 left=0 text=- ents=99:0:1 restore=0000000001000000630000000000000001000000"),
    ("wire", 43, "p ok=1 errpos=-1 left=0 text=- ents=5:0:1,6:0:1 restore=0000000002000000050000000000000001000000060000000000000001000000"),
    ("wire", 45, "p ok=0 errpos=8 left=0 text=78 ents=- restore=0178000000000000"),
    ("wire", 47, "p ok=0 errpos=16 left=0 text=- ents=- restore=0000000000000000"),
    ("wire", 48, "p ok=0 errpos=8 left=0 text=- ents=- restore=0000000000000000"),
    ("wire", 49, "p ok=0 errpos=8 left=0 text=- ents=- restore=0000000000000000"),
    ("wire", 50, "p ok=0 errpos=16 left=0 text=- ents=- restore=0000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_formatted_text / fix_formatted_text / get_text_entities_object / "
    "operator== need a live Td or are judged by the fact_check and ai_compose_tone_example lanes",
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


def build_wire(text_hex: str, spec: str) -> bytes:
    text = b"" if text_hex == "-" else bytes.fromhex(text_hex)
    ents: list[bytes] = []
    if spec != "-":
        for item in spec.split(","):
            parts = item.split(":")
            type_, offset, length = int(parts[0]), int(parts[1]), int(parts[2])
            extra = b""
            if type_ in (PRE_CODE, TEXT_URL):
                extra = tl_string(b"" if parts[3] == "-" else bytes.fromhex(parts[3]))
            elif type_ == MENTION_NAME:
                extra = le64(int(parts[3]))
            elif type_ == MEDIA_TIMESTAMP:
                extra = le32(int(parts[3]))
            elif type_ == CUSTOM_EMOJI:
                extra = le64(int(parts[3]))
            elif type_ == FORMATTED_DATE:
                extra = le32(int(parts[3])) + le32(int(parts[4]))
            ents.append(entity(type_, offset, length, extra))
    return ft_wire(text, ents)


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

    # Prediction 1: each `st` byte string equals the Python-built wire.
    for index, (text_hex, spec) in enumerate(ST_SPECS):
        expected = hexs(build_wire(text_hex, spec))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 3: the empty text + no-entities object is exactly 8 bytes.
    empty_index = ST_SPECS.index(("-", "-"))
    if rows[empty_index] != "st len=8 bytes=0000000000000000":
        print(f"CHECK FAIL wire[{empty_index}]: empty object is not 8 zero bytes {rows[empty_index]!r}")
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

    for path in (args.cpp, args.rs):
        if not Path(path).exists():
            print(f"MISSING {path}")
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
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if cpp_rc != 0:
            print(f"FAIL {name}: both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        total_lines += len(cpp_out) + len(rs_out)
        if args.dump:
            dump(cpp_lines)
            return 0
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
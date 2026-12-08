"""Judge `td::ToDoItem` (`td/telegram/ToDoItem.hpp`): C++ oracle vs Rust.

    uv run python tools/to_do_item_diff.py
    uv run python tools/to_do_item_diff.py --selftest

The oracle is `tools/fixtures/to_do_item_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `ToDoItem::store`/`parse` template
pair (`td/telegram/ToDoItem.hpp:17-30`):

  * the wire is a `uint32` flag word (no bits set, so always zero and refused
    if nonzero -- but parsing continues on zeros), `id_` (`int32`), then
    `title_` (`FormattedText`: text string + `vector<MessageEntity>`,
    `td/telegram/MessageEntity.hpp:60-70`, including `remove_empty_entities`);
  * `parse` ends with `ToDoItem::validate(0, "parse")`
    (`td/telegram/ToDoItem.cpp:61-69`): `remove_unallowed_quote_user_entities`
    keeps only the allowed-quote / found entity kinds, then `check_utf8`
    clears the whole title when its text is not strictly valid UTF-8.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for the empty
      object, every id form, each entity kind (allowed, dropped and
      out-of-enum), a >253-byte text, an invalid-UTF-8 text and a valid
      multi-byte text, plus `p` shapes for clean round-trips, the validate
      entity filter, the UTF-8 clear, a nonzero flag word, truncations, a bad
      vector count and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the empty object is exactly 16 bytes, `ok` iff `errpos == -1` with
      nothing left over, and every `st` byte string equals the Python-built
      wire for the same fields.

Unmeasured (printed below): the object face (`get_to_do_item`,
`get_checklist_task_object`, `get_input_todo_item`, `operator==` and the
converters) needs a live `Td`/`UserManager`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/to_do_item_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/to_do_item_probe.exe"
WORK = REPO / "work" / "to_do_item"

# `MessageEntity::Type` wire values (`td/telegram/MessageEntity.h:35-61`).
BOLD, ITALIC, CODE, PRE, PRE_CODE, TEXT_URL = 5, 6, 7, 8, 9, 10
MENTION_NAME, UNDERLINE, STRIKE, BLOCK_QUOTE = 11, 14, 15, 16
MEDIA_TIMESTAMP, SPOILER, CUSTOM_EMOJI, EXPANDABLE = 18, 19, 20, 21
FORMATTED_DATE = 22
MENTION, HASHTAG, BOT_COMMAND, URL, EMAIL = 0, 1, 2, 3, 4
CASHTAG, PHONE, BANK_CARD, TON_ADDRESS = 12, 13, 17, 23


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


def tdi_wire(id_: int, text: bytes, ents: list[bytes], flags: int = 0) -> bytes:
    return le32(flags) + le32(id_) + tl_string(text) + le32(len(ents)) + b"".join(ents)


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


# st constructions: (id, text-hex, entity-spec).
ST_SPECS = [
    ("0", "-", "-"),  # empty object (16 bytes)
    ("5", "68656c6c6f", "-"),  # "hello"
    ("7", "68656c6c6f", "5:0:5"),  # Bold kept
    ("7", "68656c6c6f", "5:0:5,7:0:5,0:0:3"),  # Bold/Code/Mention: store writes all
    ("-1", "-", "2:0:1"),  # BotCommand (stored, dropped on parse)
    ("2147483647", "-", "-"),  # INT32_MAX id
    ("-2147483648", "-", "-"),  # INT32_MIN id
    ("9", "-", "10:0:1:68747470"),  # TextUrl with argument
    ("9", "-", "11:0:1:12345"),  # MentionName
    ("9", "-", "18:0:1:60"),  # MediaTimestamp
    ("9", "-", "20:0:1:999"),  # CustomEmoji
    ("9", "-", "22:0:1:1700000000:16"),  # FormattedDate
    ("9", "-", "16:0:1"),  # BlockQuote
    ("9", "-", "21:0:1"),  # ExpandableBlockQuote
    ("9", "-", "99:0:1"),  # out-of-enum type
    ("9", "-", "9:0:1:707265"),  # PreCode
    ("9", "-", "8:0:1"),  # Pre
    ("1", "61" * 260, "-"),  # 260-byte text: `fe` prefix
    ("1", "ff", "-"),  # invalid UTF-8 text (stored)
    ("1", "c380", "-"),  # valid 2-byte UTF-8 (U+00C0)
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    tdi_wire(0, b"", []),  # clean empty
    tdi_wire(5, b"hello", []),  # round-trip text only
    tdi_wire(5, b"hello", [entity(BOLD, 0, 5)]),  # Bold kept
    tdi_wire(5, b"hello", [entity(CODE, 0, 5)]),  # Code dropped by validate
    tdi_wire(5, b"hello", [entity(URL, 0, 5)]),  # Url kept (found)
    tdi_wire(5, b"hello", [entity(MENTION, 0, 5)]),  # Mention kept
    tdi_wire(5, b"hello", [entity(BOT_COMMAND, 0, 5)]),  # BotCommand dropped
    tdi_wire(5, b"hello", [entity(MEDIA_TIMESTAMP, 0, 5, le32(60))]),  # MediaTimestamp dropped
    tdi_wire(5, b"hello", [entity(CUSTOM_EMOJI, 0, 5, le64(999))]),  # CustomEmoji kept
    tdi_wire(5, b"hello", [entity(FORMATTED_DATE, 0, 5, le32(1700000000) + le32(16))]),  # kept
    tdi_wire(5, b"hello", [entity(TEXT_URL, 0, 5, tl_string(b"http"))]),  # TextUrl dropped
    tdi_wire(5, b"hello", [entity(MENTION_NAME, 0, 5, le64(12345))]),  # MentionName dropped
    tdi_wire(5, b"hello", [entity(PRE_CODE, 0, 5, tl_string(b"pre"))]),  # PreCode dropped
    tdi_wire(5, b"hello", [entity(BLOCK_QUOTE, 0, 5)]),  # BlockQuote dropped
    tdi_wire(5, b"hello", [entity(99, 0, 5)]),  # out-of-enum dropped
    tdi_wire(5, b"hello", [entity(BOLD, 0, 5), entity(CODE, 0, 5), entity(URL, 0, 5)]),  # mix: Bold+Url kept
    tdi_wire(5, b"\xff", []),  # invalid UTF-8 text -> title cleared
    tdi_wire(5, "\u00c0".encode(), []),  # valid 2-byte UTF-8 -> kept
    tdi_wire(5, b"hello", [entity(BOLD, 0, 5)], flags=1),  # nonzero flag word -> errpos=4
    tdi_wire(5, b"hello", [])[:-4],  # truncated count -> error
    tdi_wire(5, b"hello", [])[:8],  # flags+id only, missing text -> error
    tdi_wire(0, b"", []) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error
    le32(0) + le32(0) + le32(0) + le32(20),  # count 20 > left 0 -> vector guard error
]

WIRE = [f"st {id_} {text} {ents}" for id_, text, ents in ST_SPECS] + [f"p {hexs(wire)}" for wire in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

# Hand-pinned cells (index into the `wire` case); see `selftest`.
SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000000000000000000000000000"),
    ("wire", 1, "st len=20 bytes=00000000050000000568656c6c6f000000000000"),
    ("wire", 3, "st len=56 bytes=00000000070000000568656c6c6f000003000000050000000000000005000000070000000000000005000000000000000000000003000000"),
    ("wire", 5, "st len=16 bytes=00000000ffffff7f0000000000000000"),
    ("wire", 6, "st len=16 bytes=00000000000000800000000000000000"),
    ("wire", 7, "st len=36 bytes=000000000900000000000000010000000a00000000000000010000000468747470000000"),
    ("wire", 11, "st len=36 bytes=0000000009000000000000000100000016000000000000000100000000f1536510000000"),
    ("wire", 14, "st len=28 bytes=00000000090000000000000001000000630000000000000001000000"),
    ("wire", 18, "st len=16 bytes=000000000100000001ff000000000000"),
    ("wire", 19, "st len=16 bytes=000000000100000002c3800000000000"),
    ("wire", 20, "p ok=1 errpos=-1 left=0 id=0 text=- ents=- restore=00000000000000000000000000000000"),
    ("wire", 23, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=- restore=00000000050000000568656c6c6f000000000000"),
    ("wire", 24, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=3:0:5 restore=00000000050000000568656c6c6f000001000000030000000000000005000000"),
    ("wire", 25, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=0:0:5 restore=00000000050000000568656c6c6f000001000000000000000000000005000000"),
    ("wire", 28, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=20:0:5:999 restore=00000000050000000568656c6c6f000001000000140000000000000005000000e703000000000000"),
    ("wire", 29, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=22:0:5:1700000000:16 restore=00000000050000000568656c6c6f00000100000016000000000000000500000000f1536510000000"),
    ("wire", 30, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=- restore=00000000050000000568656c6c6f000000000000"),
    ("wire", 35, "p ok=1 errpos=-1 left=0 id=5 text=68656c6c6f ents=5:0:5,3:0:5 restore=00000000050000000568656c6c6f000002000000050000000000000005000000030000000000000005000000"),
    ("wire", 36, "p ok=1 errpos=-1 left=0 id=5 text=- ents=- restore=00000000050000000000000000000000"),
    ("wire", 37, "p ok=1 errpos=-1 left=0 id=5 text=c380 ents=- restore=000000000500000002c3800000000000"),
    ("wire", 38, "p ok=0 errpos=4 left=0 id=0 text=- ents=- restore=00000000000000000000000000000000"),
    ("wire", 39, "p ok=0 errpos=16 left=0 id=5 text=68656c6c6f ents=- restore=00000000050000000568656c6c6f000000000000"),
    ("wire", 40, "p ok=0 errpos=8 left=0 id=5 text=- ents=- restore=00000000050000000000000000000000"),
    ("wire", 41, "p ok=0 errpos=16 left=0 id=0 text=- ents=- restore=00000000000000000000000000000000"),
    ("wire", 42, "p ok=0 errpos=16 left=0 id=0 text=- ents=- restore=00000000000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_to_do_item / get_checklist_task_object / get_input_todo_item / "
    "operator== and the converters need a live Td or UserManager",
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


def build_wire(id_: str, text_hex: str, spec: str) -> bytes:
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
    return tdi_wire(int(id_), text, ents)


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
    for index, (id_, text_hex, spec) in enumerate(ST_SPECS):
        expected = hexs(build_wire(id_, text_hex, spec))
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

    # Prediction 3: the empty object is exactly 16 zero bytes.
    empty_index = ST_SPECS.index(("0", "-", "-"))
    if rows[empty_index] != "st len=16 bytes=" + "00" * 16:
        print(f"CHECK FAIL wire[{empty_index}]: empty object is not 16 zero bytes {rows[empty_index]!r}")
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
"""Judge `td::ToDoList` (`td/telegram/ToDoList.hpp`): C++ oracle vs Rust.

    uv run python tools/to_do_list_diff.py
    uv run python tools/to_do_list_diff.py --selftest

The oracle is `tools/fixtures/to_do_list_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `ToDoList::store`/`parse` template
pair (`td/telegram/ToDoList.hpp:17-31`):

  * a `uint32` flag word with two bits (`others_can_append_` bit 0,
    `others_can_complete_` bit 1; parsing refuses a higher bit but continues on
    zeros), `title_` (`FormattedText`), then `items_` (`vector<ToDoItem>`, each
    item's own `store`: a zero flag word, `id_`, `title_`);
  * `parse` ends with `ToDoList::validate("parse ToDoList")`
    (`td/telegram/ToDoList.cpp:97-104`): `remove_unallowed_quote_entities(title_)`
    keeps ONLY the allowed-quote kinds (no "found" kinds, and the list title is
    NOT UTF-8-checked), then each item's `ToDoItem::validate` runs again
    (allowed-quote OR found, plus a UTF-8 clear on the item title).

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for the four flag
      words, title entity kinds, one/two items, a >253-byte text and an
      invalid-UTF-8 title, plus `p` shapes for clean round-trips, the differing
      title vs item entity filters, the title vs item UTF-8 handling, a nonzero
      flag word, an item with a nonzero flag word, a bad vector count,
      truncations and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the empty object is exactly 16 bytes, `ok` iff `errpos == -1` with
      nothing left over, and every `st` byte string equals the Python-built
      wire for the same fields.

Unmeasured (printed below): the object face needs a live `Td`/`UserManager`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/to_do_list_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/to_do_list_probe.exe"
WORK = REPO / "work" / "to_do_list"

# `MessageEntity::Type` wire values.
BOLD, ITALIC, CODE, PRE_CODE, TEXT_URL = 5, 6, 7, 9, 10
MENTION_NAME, UNDERLINE = 11, 14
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


def ft(text: bytes, ents: list[bytes]) -> bytes:
    return tl_string(text) + le32(len(ents)) + b"".join(ents)


def item(id_: int, text: bytes, ents: list[bytes], flags: int = 0) -> bytes:
    return le32(flags) + le32(id_) + ft(text, ents)


def list_wire(flags: int, text: bytes, ents: list[bytes], items: list[bytes]) -> bytes:
    return le32(flags) + ft(text, ents) + le32(len(items)) + b"".join(items)


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


# st constructions: (flags, title-text-hex, title-entity-spec, items-spec).
ST_SPECS = [
    ("0", "-", "-", "-"),  # empty object (16 bytes)
    ("1", "-", "-", "-"),  # others_can_append
    ("2", "-", "-", "-"),  # others_can_complete
    ("3", "-", "-", "-"),  # both
    ("0", "68656c6c6f", "-", "-"),  # title "hello"
    ("0", "68656c6c6f", "5:0:5", "-"),  # title Bold
    ("0", "68656c6c6f", "3:0:5,0:0:2", "-"),  # title Url+Mention (stored, dropped on parse)
    ("0", "-", "-", "1|6869|-"),  # one item
    ("0", "-", "-", "1|6869|5:0:2;2|686f|3:0:2"),  # two items
    ("3", "68656c6c6f", "5:0:5", "1|6869|7:0:2;2|686f|11:0:2:3132"),  # mixed
    ("0", "61" * 260, "-", "-"),  # 260-byte text: `fe` prefix
    ("0", "ff", "-", "-"),  # invalid UTF-8 title (stored)
    ("0", "-", "-", "1|ff|-"),  # item with invalid UTF-8 title (stored)
    ("0", "-", "-", "1|-|99:0:1"),  # item with out-of-enum entity
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    list_wire(0, b"", [], []),  # clean empty
    list_wire(3, b"hello", [], [item(1, b"hi", [entity(BOLD, 0, 2)])]),  # round-trip
    list_wire(0, b"hello", [entity(URL, 0, 5), entity(BOLD, 0, 5)], []),  # title: Url dropped, Bold kept
    list_wire(0, b"", [entity(MENTION, 0, 2)], []),  # title: Mention dropped (no found in title filter)
    list_wire(0, b"", [entity(MEDIA_TIMESTAMP, 0, 1, le32(60))], []),  # title: MediaTimestamp dropped
    list_wire(0, b"", [entity(CUSTOM_EMOJI, 0, 1, le64(999))], []),  # title: CustomEmoji kept
    list_wire(0, b"", [], [item(1, b"hi", [entity(URL, 0, 2)])]),  # item: Url kept
    list_wire(0, b"", [], [item(1, b"hi", [entity(MENTION, 0, 2)])]),  # item: Mention kept
    list_wire(0, b"", [], [item(1, b"hi", [entity(CODE, 0, 2)])]),  # item: Code dropped
    list_wire(0, b"", [], [item(1, b"hi", [entity(CUSTOM_EMOJI, 0, 2, le64(999))])]),  # item: CustomEmoji kept
    list_wire(0, b"\xff", [], []),  # title invalid UTF-8 -> kept (not checked)
    list_wire(0, b"", [], [item(1, b"\xff", [entity(BOLD, 0, 1)])]),  # item invalid UTF-8 -> cleared
    list_wire(0, "\u00c0".encode(), [], []),  # title valid 2-byte UTF-8
    list_wire(4, b"", [], []),  # flag word bit 2 set -> errpos=4
    list_wire(0, b"", [], [item(1, b"hi", [], flags=1)]),  # item nonzero flag word -> item error
    list_wire(0, b"", [], [item(1, b"hi", []), item(2, b"yo", [entity(BOLD, 0, 2)])]),  # two items kept
    list_wire(0, b"", [], []) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error
    list_wire(0, b"", [], [])[:12],  # truncated items count -> error
    le32(0) + le32(0) + le32(0) + le32(20),  # item count 20 > left 0 -> vector guard error
]

WIRE = (
    [f"st {flags} {text} {ents} {items}" for flags, text, ents, items in ST_SPECS]
    + [f"p {hexs(wire)}" for wire in P_WIRES]
)

CASES = [("wire", WIRE)]

CHECK_CASES = []

# Hand-pinned cells (index into the `wire` case); see `selftest`.
SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000000000000000000000000000"),
    ("wire", 1, "st len=16 bytes=01000000000000000000000000000000"),
    ("wire", 3, "st len=16 bytes=03000000000000000000000000000000"),
    ("wire", 5, "st len=32 bytes=000000000568656c6c6f00000100000005000000000000000500000000000000"),
    ("wire", 7, "st len=32 bytes=0000000000000000000000000100000000000000010000000268690000000000"),
    ("wire", 8, "st len=72 bytes=0000000000000000000000000200000000000000010000000268690001000000050000000000000002000000000000000200000002686f0001000000030000000000000002000000"),
    ("wire", 9, "st len=96 bytes=030000000568656c6c6f0000010000000500000000000000050000000200000000000000010000000268690001000000070000000000000002000000000000000200000002686f00010000000b00000000000000020000003c0c000000000000"),
    ("wire", 11, "st len=16 bytes=0000000001ff00000000000000000000"),
    ("wire", 12, "st len=32 bytes=00000000000000000000000001000000000000000100000001ff000000000000"),
    ("wire", 14, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=- restore=00000000000000000000000000000000"),
    ("wire", 15, "p ok=1 errpos=-1 left=0 append=1 complete=1 text=68656c6c6f tents=- items=1|6869|5:0:2 restore=030000000568656c6c6f0000000000000100000000000000010000000268690001000000050000000000000002000000"),
    ("wire", 16, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=68656c6c6f tents=5:0:5 items=- restore=000000000568656c6c6f00000100000005000000000000000500000000000000"),
    ("wire", 17, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=- restore=00000000000000000000000000000000"),
    ("wire", 19, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=20:0:1:999 items=- restore=000000000000000001000000140000000000000001000000e70300000000000000000000"),
    ("wire", 20, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=1|6869|3:0:2 restore=0000000000000000000000000100000000000000010000000268690001000000030000000000000002000000"),
    ("wire", 21, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=1|6869|0:0:2 restore=0000000000000000000000000100000000000000010000000268690001000000000000000000000002000000"),
    ("wire", 22, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=1|6869|- restore=0000000000000000000000000100000000000000010000000268690000000000"),
    ("wire", 23, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=1|6869|20:0:2:999 restore=0000000000000000000000000100000000000000010000000268690001000000140000000000000002000000e703000000000000"),
    ("wire", 24, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=ff tents=- items=- restore=0000000001ff00000000000000000000"),
    ("wire", 25, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=1|-|- restore=0000000000000000000000000100000000000000010000000000000000000000"),
    ("wire", 26, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=c380 tents=- items=- restore=0000000002c380000000000000000000"),
    ("wire", 27, "p ok=0 errpos=4 left=0 append=0 complete=0 text=- tents=- items=- restore=00000000000000000000000000000000"),
    ("wire", 28, "p ok=0 errpos=20 left=0 append=0 complete=0 text=- tents=- items=0|-|- restore=0000000000000000000000000100000000000000000000000000000000000000"),
    ("wire", 29, "p ok=1 errpos=-1 left=0 append=0 complete=0 text=- tents=- items=1|6869|-;2|796f|5:0:2 restore=0000000000000000000000000200000000000000010000000268690000000000000000000200000002796f0001000000050000000000000002000000"),
    ("wire", 30, "p ok=0 errpos=16 left=0 append=0 complete=0 text=- tents=- items=- restore=00000000000000000000000000000000"),
    ("wire", 32, "p ok=0 errpos=16 left=0 append=0 complete=0 text=- tents=- items=- restore=00000000000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the ToDoList constructors, getters and converters need a live Td / UserManager",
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


def build_ents(spec: str) -> list[bytes]:
    ents: list[bytes] = []
    if spec != "-":
        for part in spec.split(","):
            pieces = part.split(":")
            type_, offset, length = int(pieces[0]), int(pieces[1]), int(pieces[2])
            extra = b""
            if type_ in (PRE_CODE, TEXT_URL):
                extra = tl_string(b"" if pieces[3] == "-" else bytes.fromhex(pieces[3]))
            elif type_ == MENTION_NAME:
                extra = le64(int(pieces[3]))
            elif type_ == MEDIA_TIMESTAMP:
                extra = le32(int(pieces[3]))
            elif type_ == CUSTOM_EMOJI:
                extra = le64(int(pieces[3]))
            elif type_ == FORMATTED_DATE:
                extra = le32(int(pieces[3])) + le32(int(pieces[4]))
            ents.append(entity(type_, offset, length, extra))
    return ents


def build_wire(flags: str, text_hex: str, ents_spec: str, items_spec: str) -> bytes:
    text = b"" if text_hex == "-" else bytes.fromhex(text_hex)
    items: list[bytes] = []
    if items_spec != "-":
        for part in items_spec.split(";"):
            pieces = part.split("|")
            items.append(item(int(pieces[0]), b"" if pieces[1] == "-" else bytes.fromhex(pieces[1]), build_ents(pieces[2])))
    return list_wire(int(flags), text, build_ents(ents_spec), items)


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
    for index, (flags, text_hex, ents_spec, items_spec) in enumerate(ST_SPECS):
        expected = hexs(build_wire(flags, text_hex, ents_spec, items_spec))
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
    empty_index = ST_SPECS.index(("0", "-", "-", "-"))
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
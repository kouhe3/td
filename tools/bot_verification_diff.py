"""Judge `td/telegram/BotVerification.{h,cpp}` and `BotVerification.hpp`: C++ oracle vs Rust.

    uv run python tools/bot_verification_diff.py
    uv run python tools/bot_verification_diff.py --selftest

The oracle is `tools/fixtures/bot_verification_probe.cpp` over `libtdcore.a`
(no `Td`; the object getter needs a live `Td` and `add_dependencies` only
touches a private `Dependencies` set). The face is the constructor, the static
`get_bot_verification` filter, `is_valid`, `operator==`, `operator<<` and the
`store`/`parse` templates:

  * the constructor returns a default object for a null pointer, otherwise
    copies both ids without validation and builds the description through the
    shared `get_formatted_text` pipeline;
  * `get_bot_verification` returns null for a null pointer and for an invalid
    result;
  * `is_valid()` is `0 < bot <= 2^40-1 && icon != 0` -- a negative custom emoji
    id is valid;
  * the printer is `verified by user <bot> with custom emoji <icon> and
    "<text>" with entities {[Bold, offset = 0, length = 3], ...}`;
  * `store` writes a `uint32` flag word (bit 0 = has description entities), both
    ids as `int64`, the text as a TL string and, when the flag is set, the
    entity vector; `parse` reads them back and leaves the entity list alone
    when the flag is clear;
  * the real call sites are the log-event wrappers, but all three constructors
    of `LogEventStorer*`/`LogEventParser` call `G()` and abort outside a live
    `Global` actor (`td/telegram/Global.h:914-919`), so the oracle uses
    `td::serialize` over the bare storers and a `TlParser` with a `version()`
    shim (`UserId::parse` branches on `Version::Support64BitIds`).

Criteria:

  (a) narration line by line over six fixed cases: every validity edge (bot
      0/1/2^40-1/2^40 and icon 0/1/-1/INT64_MAX), four text shapes (empty,
      trailing space, entity, nested entity, invalid UTF-8), the null
      constructor, the factory's rejection of each invalid shape, and six `==`
      shapes including an entity-only difference;
  (a2) `st`: the `store` bytes for every text shape plus the string-length
      boundaries 252/253/254/255 (the `fe` prefix and the padding change there);
  (a3) `p`: hand-written wires -- three well-formed (including a 254-byte text
      and negative ids) and five malformed (empty, unknown flag bit, truncated
      string, over-large vector count, one trailing byte) judged on `ok`,
      `errpos` and `left`;
  (a4) `link`: the oracle's own `st` bytes re-parsed by both sides to the same
      object;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: no judged path has a `CHECK`/`UNREACHABLE`;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      validity is the documented predicate, the printer has the five fixed
      parts plus the entity list, the factory is null exactly on the invalid
      rows, `st` equals a Python recompute of the documented wire shapes, `p`
      is clean exactly on the well-formed wires and its fields decode
      independently, and `link` reproduces every `st` row.

Unmeasured (printed below): the `Td` object getter, `add_dependencies`, the
log-event record (the version `int32` and the `Global` context), entity kinds
outside the six the shared grammar builds, and `get_formatted_text`'s
`find_entities` fallback.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/bot_verification_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/bot_verification_probe.exe"
WORK = REPO / "work" / "bot_verification"

MAX_USER_ID = (1 << 40) - 1

BV_SPECS = [
    # (bot, icon, text, entities)
    ("5", "7", "68656c6c6f", "-"),
    ("1", "1", "-", "-"),
    ("0", "7", "68656c6c6f", "-"),
    (str(MAX_USER_ID), "7", "68656c6c6f", "-"),
    (str(MAX_USER_ID + 1), "7", "68656c6c6f", "-"),
    ("-1", "7", "68656c6c6f", "-"),
    ("5", "0", "68656c6c6f", "-"),
    ("5", "-7", "68656c6c6f", "-"),
    ("5", "9223372036854775807", "68656c6c6f", "-"),
    ("5", "7", "68656c6c6f", "bold:0:3"),
    ("5", "7", "68656c6c6f", "bold:0:3,italic:1:2"),
    ("5", "7", "202020", "bold:0:3"),
    ("5", "7", "686920", "-"),
    ("5", "7", "00ff", "-"),
]

GET_SPECS = [
    ("5", "7", "68656c6c6f", "-"),
    ("0", "7", "68656c6c6f", "-"),
    ("5", "0", "68656c6c6f", "-"),
    (str(MAX_USER_ID + 1), "7", "68656c6c6f", "-"),
    ("5", "-7", "68656c6c6f", "-"),
]

EQ_SPECS = [
    (("5", "7", "68656c6c6f", "-"), ("5", "7", "68656c6c6f", "-")),
    (("5", "7", "68656c6c6f", "-"), ("6", "7", "68656c6c6f", "-")),
    (("5", "7", "68656c6c6f", "-"), ("5", "8", "68656c6c6f", "-")),
    (("5", "7", "68656c6c6f", "-"), ("5", "7", "6869", "-")),
    (("5", "7", "68656c6c6f", "bold:0:3"), ("5", "7", "68656c6c6f", "italic:0:3")),
    (("5", "7", "00ff", "-"), ("5", "7", "-", "-")),
]

# Every text shape plus the string-length boundaries: below 254 the prefix is one
# byte, at 254 and 255 it is `fe` plus three, and the padding changes with the
# length modulo 4 (`tdutils/td/utils/tl_storers.h:47-88`).
ST_SPECS = BV_SPECS + [
    ("5", "7", "61" * 252, "-"),
    ("5", "7", "61" * 253, "-"),
    ("5", "7", "61" * 254, "-"),
    ("5", "7", "61" * 255, "-"),
    ("5", "7", "-", "bold:0:3,italic:1:2,code:2:1"),
]

ENTITY_WIRE_VALUES = {
    "bold": 5,
    "italic": 6,
    "code": 7,
    "underline": 14,
    "strikethrough": 15,
    "spoiler": 19,
}


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        prefix = bytes([size])
    else:
        prefix = b"\xfe" + bytes([size & 0xFF, (size >> 8) & 0xFF, size >> 16])
    body = prefix + data
    return body + b"\x00" * ((4 - len(body) % 4) % 4)


def spec_entities(entity_spec: str):
    if entity_spec == "-":
        return []
    entities = []
    for part in entity_spec.split(","):
        kind, offset, length = part.split(":")
        entities.append((ENTITY_WIRE_VALUES[kind], int(offset), int(length)))
    return entities


def wire_from_fields(bot: int, icon: int, text_hex: str, entities) -> bytes:
    """`BotVerification::store`'s payload, recomputed from the documented shapes.

    Independent of both implementations: flag word, two `int64` ids, the TL
    string, then the count and one `type/offset/length` triple per entity.
    """
    text = b"" if text_hex == "-" else bytes.fromhex(text_hex)
    out = le32(1 if entities else 0) + le64(bot) + le64(icon) + tl_string(text)
    if entities:
        out += le32(len(entities))
        for kind, offset, length in entities:
            out += le32(kind) + le32(offset) + le32(length)
    return out


def wire_bytes(bot: int, icon: int, text_hex: str, entity_spec: str) -> bytes:
    return wire_from_fields(bot, icon, text_hex, spec_entities(entity_spec))


def parse_ents_field(value: str):
    if value == "-":
        return []
    return [tuple(int(part) for part in item.split(":")) for item in value.split(",")]


def spec_wire(spec) -> bytes:
    return wire_bytes(int(spec[0]), int(spec[1]), spec[2], spec[3])


GOOD_WIRES = [
    spec_wire(("5", "7", "-", "-")),
    spec_wire(("5", "7", "68656c6c6f", "bold:0:3")),
    spec_wire(("-1", "-7", "00ff", "-")),
    spec_wire(("5", "7", "61" * 254, "-")),
    spec_wire(("5", "7", "68656c6c6f", "bold:0:3,italic:1:2,code:2:1")),
]

# A `store` payload cut open at each boundary. `set_error` points `data` at a
# static zero block and zeroes `left_len` (`tdutils/td/utils/tl_parsers.cpp:21-34`),
# so parsing past a truncated string stays deterministic and in bounds.
BAD_WIRES = [
    b"",
    le32(2) + le64(5) + le64(7) + tl_string(b""),
    le32(0) + le64(5) + le64(7) + b"\x05\x00\x00\x00",
    spec_wire(("5", "7", "68656c6c6f", "bold:0:3"))[:28] + b"\xff\xff\xff\xff",
    spec_wire(("5", "7", "68656c6c6f", "bold:0:3")) + b"\x00",
]

P_WIRES = GOOD_WIRES + BAD_WIRES

CASES = [
    ("bv", ["bv " + " ".join(spec) for spec in ST_SPECS]),
    ("bvnull", ["bvnull"]),
    ("get", ["get " + " ".join(spec) for spec in GET_SPECS]),
    ("eq", ["eq " + " ".join(lhs) + " ;; " + " ".join(rhs) for lhs, rhs in EQ_SPECS]),
    ("st", ["st " + " ".join(spec) for spec in ST_SPECS]),
    ("p", ["p " + ("-" if wire == b"" else wire.hex()) for wire in P_WIRES]),
    ("skips", ["# comment", "", "   # indented", "bv 5 7 61 -", "", "bvnull"]),
]

EXPECTED_ROWS = {
    "bv": len(ST_SPECS),
    "bvnull": 1,
    "get": 5,
    "eq": 6,
    "st": len(ST_SPECS),
    "p": len(P_WIRES),
    "link": len(ST_SPECS),
    "skips": 2,
}

# Derived predictions over every row, not single cells: validity, printer,
# factory nullness, `st` bytes, `p` cleanliness, `p` fields, `link` identity.
DERIVED_CELLS = 7

SELFTEST_CELLS = [
    (
        "bv",
        0,
        "bv valid=1 print=766572696669656420627920757365722035207769746820637573746f6d20656d6f6a69203720616e642022"
        "68656c6c6f22207769746820656e746974696573207b7d bot=5 icon=7 text=68656c6c6f ents=-",
    ),
    (
        "bv",
        7,
        "bv valid=1 print=766572696669656420627920757365722035207769746820637573746f6d20656d6f6a69202d3720616e6420"
        "2268656c6c6f22207769746820656e746974696573207b7d bot=5 icon=-7 text=68656c6c6f ents=-",
    ),
    (
        "bvnull",
        0,
        "bvnull valid=0 print=766572696669656420627920757365722030207769746820637573746f6d20656d6f6a69203020616e6420"
        "2222207769746820656e746974696573207b7d bot=0 icon=0 text=- ents=-",
    ),
    ("get", 1, "get null=1"),
    (
        "st",
        1,
        "st len=24 bytes=000000000100000000000000010000000000000000000000",
    ),
    (
        "st",
        8,
        "st len=28 bytes=000000000500000000000000ffffffffffffff7f0568656c6c6f0000",
    ),
    ("p", 0, "p ok=1 errpos=-1 left=0 bot=5 icon=7 text=- ents=-"),
    ("p", 1, "p ok=1 errpos=-1 left=0 bot=5 icon=7 text=68656c6c6f ents=5:0:3"),
    ("p", len(GOOD_WIRES), "p ok=0 errpos=0 left=0 bot=0 icon=0 text=- ents=-"),
    ("p", len(GOOD_WIRES) + 1, "p ok=0 errpos=4 left=0 bot=0 icon=0 text=- ents=-"),
]

UNMEASURED = [
    "object_getter: get_bot_verification_object needs a live Td",
    "add_dependencies: only the private user set of Dependencies changes",
    "log_event_record: the version int32 and the Global context of LogEventStorer*/LogEventParser",
    "entity_kinds: only the six the shared grammar builds; parse refuses the other 18 MessageEntity::Type values",
    "find_entities_fallback: get_formatted_text's error fallback re-scans the text",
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


def decode_hex(value: str) -> bytes:
    return b"" if value == "-" else bytes.fromhex(value)


def is_valid(bot: str, icon: str) -> bool:
    return 0 < int(bot) <= MAX_USER_ID and int(icon) != 0


ENTITY_NAMES = {
    "5": "Bold",
    "6": "Italic",
    "7": "Code",
    "14": "Underline",
    "15": "Strikethrough",
    "19": "Spoiler",
}


def expected_print(row: str, bot: str, icon: str) -> str:
    """Rebuild the printer from the row's own text/entities fields."""
    text = decode_hex(field(row, "text"))
    parts = []
    raw_entities = field(row, "ents")
    if raw_entities != "-":
        for spec in raw_entities.split(","):
            kind, offset, length = spec.split(":")
            parts.append(f"[{ENTITY_NAMES[kind]}, offset = {offset}, length = {length}]")
    raw = (
        b"verified by user "
        + bot.encode()
        + b" with custom emoji "
        + icon.encode()
        + b' and "'
        + text
        + b'" with entities {'
        + ", ".join(parts).encode()
        + b"}"
    )
    return raw.hex()


def render_hex_bytes(data: bytes) -> str:
    return "-" if not data else data.hex()


def render_wire_entities(entities) -> str:
    if not entities:
        return "-"
    return ",".join(f"{kind}:{offset}:{length}" for kind, offset, length in entities)


def decode_wire(data: bytes):
    """The documented wire read back without either implementation.

    Only the well-formed subset: every hand-written `GOOD_WIRES` entry and every
    `st` payload. Malformed wires are judged by `ok`/`errpos`, not by this.
    """
    pos = 0

    def take(count: int) -> bytes:
        nonlocal pos
        chunk = data[pos : pos + count]
        if len(chunk) != count:
            raise ValueError("short wire")
        pos += count
        return chunk

    flags = int.from_bytes(take(4), "little")
    bot = int.from_bytes(take(8), "little", signed=True)
    icon = int.from_bytes(take(8), "little", signed=True)
    header_start = pos
    header = take(4)
    length = header[0]
    if length < 254:
        text = data[header_start + 1 : header_start + 1 + length]
        pos += (length >> 2) << 2
    else:
        length = int.from_bytes(header[1:4], "little")
        text = data[header_start + 4 : header_start + 4 + length]
        pos += (length + 3) & ~3
    entities = []
    if flags & 1:
        for _ in range(int.from_bytes(take(4), "little")):
            kind = int.from_bytes(take(4), "little")
            offset = int.from_bytes(take(4), "little", signed=True)
            length = int.from_bytes(take(4), "little", signed=True)
            entities.append((kind, offset, length))
    return bot, icon, text, entities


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

    # Prediction 1: validity is the documented predicate, including the
    # unbounded (negative) custom emoji id.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("bv", []), ST_SPECS)):
        if field(row, "valid") != ("1" if is_valid(spec[0], spec[1]) else "0"):
            print(f"CHECK FAIL bv[{index}]: validity is not 0 < bot <= 2^40-1 && icon != 0 {row!r}")
            ok = False

    # Prediction 2: the printer has the five fixed parts plus the entity list.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("bv", []), ST_SPECS)):
        if field(row, "print") != expected_print(row, field(row, "bot"), field(row, "icon")):
            print(f"CHECK FAIL bv[{index}]: print is not the documented shape {row!r}")
            ok = False

    # Prediction 3: the factory is null exactly on the invalid inputs.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("get", []), GET_SPECS)):
        got_null = "null=1" in row
        if got_null == is_valid(spec[0], spec[1]):
            print(f"CHECK FAIL get[{index}]: factory nullness is not !is_valid {row!r}")
            ok = False

    # Prediction 4: `st` encodes exactly the object the constructor narrated --
    # recomputed in Python from the `bv` row's fields, not from the raw spec
    # (the constructor splits overlapping entities and rewrites the text).
    for index, (row, narrated) in enumerate(zip(cpp_lines.get("st", []), cpp_lines.get("bv", []))):
        expected = wire_from_fields(
            int(field(narrated, "bot")),
            int(field(narrated, "icon")),
            field(narrated, "text"),
            parse_ents_field(field(narrated, "ents")),
        )
        if field(row, "bytes") != expected.hex() or int(field(row, "len")) != len(expected):
            print(f"CHECK FAIL st[{index}]: bytes are not the documented shapes {row!r}")
            ok = False

    # Prediction 5: `p` is clean exactly on the well-formed wires.
    for index, row in enumerate(cpp_lines.get("p", [])):
        want = "1" if index < len(GOOD_WIRES) else "0"
        if field(row, "ok") != want:
            print(f"CHECK FAIL p[{index}]: ok is not the wire's well-formedness {row!r}")
            ok = False

    # Prediction 6: a clean parse decodes to the wire's own fields.
    for index, (row, wire) in enumerate(zip(cpp_lines.get("p", []), GOOD_WIRES)):
        bot, icon, text, entities = decode_wire(wire)
        want = (str(bot), str(icon), render_hex_bytes(text), render_wire_entities(entities))
        got = (field(row, "bot"), field(row, "icon"), field(row, "text"), field(row, "ents"))
        if got != want:
            print(f"CHECK FAIL p[{index}]: fields did not decode to {want} {row!r}")
            ok = False

    # Prediction 7: `link` re-parses the oracle's own `st` bytes to the fields
    # they encode.
    for index, (st_row, link_row) in enumerate(zip(cpp_lines.get("st", []), cpp_lines.get("link", []))):
        bot, icon, text, entities = decode_wire(bytes.fromhex(field(st_row, "bytes")))
        want = (str(bot), str(icon), render_hex_bytes(text), render_wire_entities(entities))
        got = (field(link_row, "bot"), field(link_row, "icon"), field(link_row, "text"), field(link_row, "ents"))
        if field(link_row, "ok") != "1" or got != want:
            print(f"CHECK FAIL link[{index}]: the oracle's own bytes did not re-parse {link_row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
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
        if not compare_lines(f"{name} narration", cpp_out, rs_out):
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print(f"FLOOR FAIL: the oracle is not deterministic on {name}")
            return 1

    # `link`: the oracle's own `st` bytes fed back through both parsers.
    link_body = ["p " + field(row, "bytes") for row in cpp_lines["st"]]
    link_script = scripts_dir / "link.txt"
    link_script.write_text(script_text(link_body))
    cpp_rc, cpp_out, cpp_err = run(Path(args.cpp), link_script, env)
    rs_rc, rs_out, rs_err = run(Path(args.rs), link_script, env)
    if cpp_rc != rs_rc:
        print(f"DIFF link exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
        return 1
    if cpp_rc != 0:
        print(f"FAIL link: both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
        return 1
    cpp_lines["link"] = cpp_out
    total_lines += len(cpp_out) + len(rs_out)
    if not compare_lines("link narration", cpp_out, rs_out):
        return 1
    floor_rc, floor_out, _ = run(Path(args.cpp), link_script, env)
    if floor_rc != cpp_rc or floor_out != cpp_out:
        print("FLOOR FAIL: the oracle is not deterministic on link")
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES) + 1} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
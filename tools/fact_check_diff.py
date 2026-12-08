"""Judge `td/telegram/FactCheck.{h,cpp}` and `FactCheck.hpp`: C++ oracle vs Rust.

    uv run python tools/fact_check_diff.py
    uv run python tools/fact_check_diff.py --selftest

The oracle is `tools/fixtures/fact_check_probe.cpp` over `libtdcore.a` (no
`Td` for the judged half; `add_dependencies` only touches a private
`Dependencies` set). The face is the static factory `get_fact_check`, the
`update_from` state transition, `is_empty`, `get_fact_check_object`,
`operator==` and the `store`/`parse` templates:

  * the factory returns nullptr on `is_bot || fact_check == nullptr ||
    hash_ == 0`; otherwise it copies `country_` (the `flags_` bit plays no
    part), runs the shared `get_formatted_text` pipeline over the text and
    copies `hash_`/`need_check_`;
  * `update_from` copies `country_code_`/`text_` and clears `need_check_` only
    when `need_check_ && !old.need_check_ && hash_ == old.hash_`;
  * `is_empty()` is `hash_ == 0`;
  * the object getter is nullptr when `is_empty() || need_check_`;
  * `operator==` conjoins country, text, hash and need_check, and the text
    comparison includes the entity vector;
  * `store` writes a three-bit flag word (`need_check`, `has_country_code`,
    `has_text`), the hash, the optional country code and the optional
    `FormattedText`; `has_text` is `text.is_empty()`, which looks at the text
    bytes only, so an entity-only object loses its whole `FormattedText`;
  * `FormattedText::parse` ends with `remove_empty_entities`, so a zero-length
    (or negative-length) entity on the wire does not survive;
  * `parse` also errors on an empty object ("Load an empty fact check"), and
    `store` starts with `CHECK(!is_empty())` -- that abort pair is unmeasured.

Criteria:

  (a) narration line by line over six fixed cases: factory guards and text
      cleaning (empty, whitespace-only, trailing space, an entity past the
      text, nested entities), direct construction with every hash/need
      combination, the four `update_from` guard combinations, and six `==`
      shapes including the entity-only difference;
  (a2) `st`: the `store` bytes for every non-empty construction plus the
      string-length boundaries 253/254/255 and a three-entity vector;
  (a3) `p`: hand-written wires -- well-formed ones (an entity vector, a
      zero-length and a negative-length entity, a 254-byte text) and malformed
      ones (empty object, unknown flag bit, truncated `FormattedText`, one
      trailing byte) judged on `ok`, `errpos` and `left`;
  (a4) `link`: the oracle's own `st` bytes re-parsed by both sides to the same
      object;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: no judged path has a `CHECK`/`UNREACHABLE`;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      `is_empty` is `hash == 0`, the object getter is null iff
      `empty || need_check`, `update_from` copies country/need only on the one
      guard-passing combination, `st` equals a Python recompute of the wire
      shapes over the `mk` narration, `p` is clean exactly on the well-formed
      wires and its fields decode independently, and `link` reproduces every
      `st` row.

Unmeasured (printed below): `add_dependencies`, the log-event record (version
`int32` and `Global` context), `store` on an empty object (the `CHECK` abort
has no matching Rust exit code), entity kinds outside the six the shared
grammar builds, and the `hash == 0 && need_check` state (the factory rejects it
and there is no other constructor).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/fact_check_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/fact_check_probe.exe"
WORK = REPO / "work" / "fact_check"

FACTORY_SPECS = [
    # (is_bot, hash, need_check, country, text, entities)
    ("0", "1", "0", "5553", "68656c6c6f", "-"),
    ("1", "1", "0", "5553", "68656c6c6f", "-"),
    ("0", "0", "0", "5553", "68656c6c6f", "-"),
    ("0", "-5", "0", "5553", "68656c6c6f", "-"),
    ("0", "9223372036854775807", "1", "5553", "68656c6c6f", "-"),
    ("0", "1", "0", "-", "-", "-"),
    ("0", "1", "0", "5553", "-", "bold:0:3"),
    ("0", "1", "0", "5553", "202020", "-"),
    ("0", "1", "0", "5553", "686920", "-"),
    ("0", "1", "0", "5553", "616263", "bold:0:1,italic:1:2"),
]

MK_SPECS = [
    # (hash, need_check, country, text, entities)
    ("0", "0", "-", "-", "-"),
    ("0", "1", "-", "-", "-"),
    ("7", "1", "4141", "6161", "-"),
    ("7", "0", "4141", "6161", "bold:0:2"),
]

UPD_SPECS = [
    # (lhs five tokens, rhs five tokens)
    (("7", "1", "4141", "6161", "bold:0:2"), ("7", "0", "4242", "6262", "italic:0:2")),
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4242", "6262", "-")),
    (("7", "1", "4141", "6161", "-"), ("7", "1", "4242", "6262", "-")),
    (("7", "1", "4141", "6161", "-"), ("8", "0", "4242", "6262", "-")),
    (("7", "1", "4141", "686920", "-"), ("7", "0", "4242", "686920", "-")),
    (("0", "0", "-", "-", "-"), ("7", "0", "4242", "6262", "-")),
]

EQ_SPECS = [
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4141", "6161", "-")),
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4242", "6161", "-")),
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4141", "6262", "-")),
    (("7", "0", "4141", "6161", "bold:0:2"), ("7", "0", "4141", "6161", "italic:0:2")),
    (("7", "0", "4141", "6161", "-"), ("8", "0", "4141", "6161", "-")),
    (("7", "0", "4141", "6161", "-"), ("7", "1", "4141", "6161", "-")),
]

# `store` needs a non-empty object (`CHECK(!is_empty())`), so `st` runs over the
# same constructions minus the zero hash; the extra specs cover the string
# length boundaries (253 stays one byte, 254/255 switch to the `fe` prefix).
EXTRA_SPECS = [
    ("7", "1", "4141", "61" * 253, "-"),
    ("7", "1", "4141", "61" * 254, "-"),
    ("7", "1", "-", "61" * 255, "bold:0:2"),
    ("7", "1", "4141", "6161", "bold:0:2,italic:1:1,code:0:2"),
]

NARRATED_SPECS = MK_SPECS + EXTRA_SPECS
ST_SPECS = [spec for spec in NARRATED_SPECS if int(spec[0]) != 0]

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


def fact_check_wire(hash_value: int, need: bool, country: bytes, text: bytes, entities) -> bytes:
    """`FactCheck::store`'s payload from the documented shapes.

    Independent of both implementations: the three flag bits in `STORE_FLAG`
    order, the `int64` hash, then the optional country string and the optional
    `FormattedText` (`text` string plus the entity vector).
    """
    flags = (1 if need else 0) | ((1 if country else 0) << 1) | ((1 if text else 0) << 2)
    out = le32(flags) + le64(hash_value)
    if country:
        out += tl_string(country)
    if text:
        out += tl_string(text) + le32(len(entities))
        for kind, offset, length in entities:
            out += le32(kind) + le32(offset) + le32(length)
    return out


def spec_wire(spec) -> bytes:
    return fact_check_wire(int(spec[0]), spec[1] == "1", decode_hex(spec[2]), decode_hex(spec[3]), spec_entities(spec[4]))


GOOD_P_WIRES = [
    fact_check_wire(7, True, b"AA", b"aa", [(5, 0, 2), (6, 1, 1)]),
    # `remove_empty_entities` drops `length <= 0` on the parse side
    fact_check_wire(7, False, b"", b"aa", [(5, 0, 0)]),
    fact_check_wire(7, False, b"", b"aa", [(5, 0, -2)]),
    fact_check_wire(-9, True, b"", b"a" * 254, [(7, 0, 254)]),
]

BAD_P_WIRES = [
    le32(0) + le64(0),                                     # empty object: `is_empty()` after the hash
    le32(8) + le64(7),                                     # unknown flag bit 3
    le32(4) + le64(7),                                     # has_text set, the `FormattedText` is missing
    fact_check_wire(7, False, b"", b"aa", [(5, 0, 2)]) + b"\x00",  # one trailing byte
]

P_WIRES = GOOD_P_WIRES + BAD_P_WIRES

CASES = [
    ("factory", ["get " + " ".join(spec) for spec in FACTORY_SPECS]),
    ("getnull", ["getnull 0", "getnull 1"]),
    ("mk", ["mk " + " ".join(spec) for spec in NARRATED_SPECS]),
    ("upd", ["upd " + " ".join(lhs) + " ;; " + " ".join(rhs) for lhs, rhs in UPD_SPECS]),
    ("eq", ["eq " + " ".join(lhs) + " ;; " + " ".join(rhs) for lhs, rhs in EQ_SPECS]),
    ("st", ["st " + " ".join(spec) for spec in ST_SPECS]),
    ("p", ["p " + ("-" if wire == b"" else wire.hex()) for wire in P_WIRES]),
    ("skips", ["# comment", "", "   # indented", "get 0 1 0 5553 61 -", "", "getnull 0"]),
]

EXPECTED_ROWS = {
    "factory": 10,
    "getnull": 2,
    "mk": len(NARRATED_SPECS),
    "upd": 6,
    "eq": 6,
    "st": len(ST_SPECS),
    "p": len(P_WIRES),
    "link": len(ST_SPECS),
    "skips": 2,
}

# Derived predictions over every row: is_empty, object-nullness, update_from,
# `st` bytes, `p` cleanliness, `p` fields, `link` identity.
DERIVED_CELLS = 7

SELFTEST_CELLS = [
    (
        "factory",
        3,
        "get null=0 empty=0 need=0 hash=-5 country=5553 text=68656c6c6f ents=- "
        "obj=-1048184552 ocountry=5553 otext=68656c6c6f oent=0",
    ),
    (
        "factory",
        7,
        "get null=0 empty=0 need=0 hash=1 country=5553 text=- ents=- obj=-1048184552 "
        "ocountry=5553 otext=- oent=0",
    ),
    ("mk", 1, "mk null=0 empty=1 need=1 hash=0 country=- text=- ents=- obj=null"),
    ("upd", 0, "upd need=0 hash=7 country=4242 text=6262 ents=6:0:2"),
    (
        "st",
        0,
        "st len=24 bytes=070000000700000000000000024141000261610000000000",
    ),
    ("p", 0, "p ok=1 errpos=-1 left=0 need=1 hash=7 country=4141 text=6161 ents=5:0:2,6:1:1"),
    ("p", 1, "p ok=1 errpos=-1 left=0 need=0 hash=7 country=- text=6161 ents=-"),
    ("p", len(GOOD_P_WIRES), "p ok=0 errpos=12 left=0 need=0 hash=0 country=- text=- ents=-"),
    ("p", len(GOOD_P_WIRES) + 1, "p ok=0 errpos=4 left=0 need=0 hash=0 country=- text=- ents=-"),
]

UNMEASURED = [
    "add_dependencies: only the private user set of Dependencies changes",
    "log_event_record: the version int32 and the Global context of LogEventStorer*/LogEventParser",
    "store_empty_object: CHECK(!is_empty()) is an abort pair; Rust has no matching exit code",
    "entity_kinds: only the six the shared grammar builds (bold/italic/underline/"
    "strikethrough/spoiler/code); parse refuses the other 18 MessageEntity::Type values",
    "hash_zero_need_true: the factory rejects hash == 0 and there is no other constructor",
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


def render_hex_bytes(data: bytes) -> str:
    return "-" if not data else data.hex()


def render_wire_entities(entities) -> str:
    if not entities:
        return "-"
    return ",".join(f"{kind}:{offset}:{length}" for kind, offset, length in entities)


def parse_ents_field(value: str):
    if value == "-":
        return []
    return [tuple(int(part) for part in item.split(":")) for item in value.split(",")]


def decode_wire(data: bytes):
    """The documented wire read back without either implementation.

    Applies `remove_empty_entities` (length <= 0) the way `FormattedText::parse`
    does, and only accepts the well-formed subset: every `GOOD_P_WIRES` entry
    and every `st` payload.
    """
    pos = 0

    def take(count: int) -> bytes:
        nonlocal pos
        chunk = data[pos : pos + count]
        if len(chunk) != count:
            raise ValueError("short wire")
        pos += count
        return chunk

    def tl_str() -> bytes:
        nonlocal pos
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
        return text

    flags = int.from_bytes(take(4), "little")
    need = bool(flags & 1)
    hash_value = int.from_bytes(take(8), "little", signed=True)
    country = tl_str() if flags & 2 else b""
    text = b""
    entities = []
    if flags & 4:
        text = tl_str()
        for _ in range(int.from_bytes(take(4), "little")):
            kind = int.from_bytes(take(4), "little")
            offset = int.from_bytes(take(4), "little", signed=True)
            length = int.from_bytes(take(4), "little", signed=True)
            if length > 0:
                entities.append((kind, offset, length))
    return need, hash_value, country, text, entities


def copies(lhs, rhs) -> bool:
    # `need_check_ && !old.need_check_ && hash_ == old.hash_`
    return lhs[1] == "1" and rhs[1] == "0" and lhs[0] == rhs[0]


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

    # Prediction 1: `is_empty` is exactly `hash == 0` (the factory refuses a
    # zero hash, so every non-null factory row is non-empty).
    for index, (row, spec) in enumerate(zip(cpp_lines.get("mk", []), NARRATED_SPECS)):
        if field(row, "empty") != ("1" if spec[0] == "0" else "0"):
            print(f"CHECK FAIL mk[{index}]: empty is not hash == 0 {row!r}")
            ok = False
    for index, row in enumerate(cpp_lines.get("factory", [])):
        if field(row, "null") == "1":
            continue
        if field(row, "empty") != "0":
            print(f"CHECK FAIL factory[{index}]: non-null factory row is empty {row!r}")
            ok = False

    # Prediction 2: the object getter is null iff `empty || need_check`.
    for name in ("factory", "mk"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            if field(row, "null") == "1":
                continue
            should_be_null = field(row, "empty") == "1" or field(row, "need") == "1"
            if (field(row, "obj") == "null") != should_be_null:
                print(f"CHECK FAIL {name}[{index}]: object getter disagrees with empty/need {row!r}")
                ok = False
            if not should_be_null:
                if field(row, "ocountry") != field(row, "country") or field(row, "otext") != field(row, "text"):
                    print(f"CHECK FAIL {name}[{index}]: object fields differ from the model {row!r}")
                    ok = False

    # Prediction 3: `update_from` copies country/need only on the one
    # guard-passing combination.
    for index, (row, (lhs, rhs)) in enumerate(zip(cpp_lines.get("upd", []), UPD_SPECS)):
        copied = copies(lhs, rhs)
        expected_need = "0" if copied else lhs[1]
        expected_country = rhs[2] if copied else lhs[2]
        if field(row, "need") != expected_need:
            print(f"CHECK FAIL upd[{index}]: need is not {expected_need} {row!r}")
            ok = False
        if field(row, "country") != expected_country:
            print(f"CHECK FAIL upd[{index}]: country is not {expected_country} {row!r}")
            ok = False

    # Prediction 4: `st` is exactly the documented wire shapes over the object
    # the constructor narrated (`mk`), recomputed in Python.
    mk_by_spec = dict(zip(NARRATED_SPECS, cpp_lines.get("mk", [])))
    for index, spec in enumerate(ST_SPECS):
        row = cpp_lines["st"][index]
        narrated = mk_by_spec[spec]
        expected = fact_check_wire(
            int(field(narrated, "hash")),
            field(narrated, "need") == "1",
            decode_hex(field(narrated, "country")),
            decode_hex(field(narrated, "text")),
            parse_ents_field(field(narrated, "ents")),
        )
        if field(row, "bytes") != expected.hex() or int(field(row, "len")) != len(expected):
            print(f"CHECK FAIL st[{index}]: bytes are not the documented shapes {row!r}")
            ok = False

    # Prediction 5: `p` is clean exactly on the well-formed wires.
    for index, row in enumerate(cpp_lines.get("p", [])):
        want = "1" if index < len(GOOD_P_WIRES) else "0"
        if field(row, "ok") != want:
            print(f"CHECK FAIL p[{index}]: ok is not the wire's well-formedness {row!r}")
            ok = False

    # Prediction 6: a clean parse decodes to the wire's own fields.
    for index, (row, wire) in enumerate(zip(cpp_lines.get("p", []), GOOD_P_WIRES)):
        need, hash_value, country, text, entities = decode_wire(wire)
        want = (
            "1" if need else "0",
            str(hash_value),
            render_hex_bytes(country),
            render_hex_bytes(text),
            render_wire_entities(entities),
        )
        got = (
            field(row, "need"),
            field(row, "hash"),
            field(row, "country"),
            field(row, "text"),
            field(row, "ents"),
        )
        if got != want:
            print(f"CHECK FAIL p[{index}]: fields did not decode to {want} {row!r}")
            ok = False

    # Prediction 7: `link` re-parses the oracle's own `st` bytes to the fields
    # they encode.
    for index, (st_row, link_row) in enumerate(zip(cpp_lines.get("st", []), cpp_lines.get("link", []))):
        need, hash_value, country, text, entities = decode_wire(bytes.fromhex(field(st_row, "bytes")))
        want = (
            "1" if need else "0",
            str(hash_value),
            render_hex_bytes(country),
            render_hex_bytes(text),
            render_wire_entities(entities),
        )
        got = (
            field(link_row, "need"),
            field(link_row, "hash"),
            field(link_row, "country"),
            field(link_row, "text"),
            field(link_row, "ents"),
        )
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
"""Judge `td::AiComposeStyle`: C++ oracle vs Rust.

    uv run python tools/ai_compose_style_diff.py
    uv run python tools/ai_compose_style_diff.py --selftest
    uv run python tools/ai_compose_style_diff.py --dump

The oracle is `tools/fixtures/ai_compose_style_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`td/telegram/AiComposeStyle.hpp:16-72`):

  * a `uint32` flag word with six bits: four **derived** presences
    (`!tone_name_.empty()`, `tone_id_ != 0`, `tone_access_hash_ != 0`,
    `!to_language_code_.empty()`) and the two real booleans `emojify_` /
    `proofread_`;
  * then `tone_type_` as a raw `int32` (the private enum is not validated), the
    optional TL string tone name, the optional int64 tone id and access hash,
    and the optional TL string language code;
  * the default object is 8 bytes; `store` recomputes the four derived bits, so
    a set bit with an empty string or a zero integer re-stores without its
    payload while the parse still succeeds; the boolean bits always round-trip;
  * nothing validates, nothing CHECKs and there is no version branch;
  * `is_empty()` is `tone_type == 0 && language empty && neither boolean`, so
    the tone name, id and access hash never enter it.

Criteria:

  (a) narration line by line over one fixed case: ten `st` shapes (the default,
      a name, id plus access hash, a slug, language plus emojify, proofread
      alone, both booleans, an out-of-range tone with negative ids, arbitrary
      bytes with tone -1, and a name behind tone None) and twenty-six `p`
      shapes (the empty wire, the default object, every single bit, everything,
      unknown bits in both positions, the four derived drops, the two real
      booleans, every truncation, a trailing byte, a short and a long string
      header, and negative fields);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 8 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every printed `empty` equals the Python predicate, and every
      restore equals the model of its printed fields.

Unmeasured (printed below): the `telegram_api::inputAiComposeStyle`
constructor, `get_input_ai_compose_style`,
`get_text_composition_parameters_object`, `copy_tone_name_if_same` and
`operator==` need `telegram_api`/generated API objects.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/ai_compose_style_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/ai_compose_style_probe.exe"
WORK = REPO / "work" / "ai_compose_style"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def td_string(value: bytes) -> bytes:
    assert len(value) < 254
    data = bytes([len(value)]) + value
    while len(data) % 4 != 0:
        data += b"\x00"
    return data


def style_wire(tone: int, name: bytes, tone_id: int, access: int, lang: bytes, emojify: bool, proofread: bool) -> bytes:
    flags = 0
    if name:
        flags |= 1
    if tone_id:
        flags |= 2
    if access:
        flags |= 4
    if lang:
        flags |= 8
    if emojify:
        flags |= 0x10
    if proofread:
        flags |= 0x20
    data = le32(flags) + le32(tone)
    if name:
        data += td_string(name)
    if tone_id:
        data += le64(tone_id)
    if access:
        data += le64(access)
    if lang:
        data += td_string(lang)
    return data


def is_empty(tone: int, lang: bytes, emojify: bool, proofread: bool) -> bool:
    return tone == 0 and not lang and not emojify and not proofread


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 - 0 0 - 0 0",  # default object
    "st 1 hello 0 0 - 0 0",  # tone Default with a name
    "st 2 - 123 456 - 0 0",  # tone Id with an id and an access hash
    "st 3 slug 0 0 - 0 0",  # tone Slug with a name
    "st 1 - 0 0 en 1 0",  # language plus emojify
    "st 1 - 0 0 - 0 1",  # proofread alone
    "st 0 - 0 0 - 1 1",  # both booleans, tone None
    "st 7 - -3 -7 - 1 1",  # out-of-range tone, negative id and access hash
    "st -1 hex-00ff 1 1 hex-0102 0 0",  # arbitrary bytes, tone INT32_MIN+1
    "st 0 hello 0 0 - 0 0",  # a name behind tone None: is_empty still true
]

# Raw wires the probe parses.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    le32(0) + le32(0),  # default object: 8 zero bytes
    le32(0) + le32(1),  # tone Default alone
    le32(1) + le32(3) + td_string(b"slug"),  # name bit
    le32(2) + le32(2) + le64(123),  # id bit
    le32(4) + le32(2) + le64(5),  # access hash bit
    le32(8) + le32(1) + td_string(b"en"),  # language bit
    le32(0x10) + le32(0),  # emojify
    le32(0x20) + le32(0),  # proofread
    le32(0x3F) + le32(3) + td_string(b"slug") + le64(1) + le64(2) + td_string(b"en"),  # everything
    le32(0x40) + le32(0),  # unknown bit 6 -> errpos 4
    le32(0x80000000) + le32(0),  # high unknown bit -> errpos 4
    le32(1) + le32(0) + b"\x00",  # name bit with an empty string: dropped on restore
    le32(2) + le32(0) + le64(0),  # id bit with a zero id: dropped
    le32(4) + le32(0) + le64(0),  # access bit with a zero hash: dropped
    le32(8) + le32(0) + b"\x00",  # language bit with an empty string: dropped
    le32(0x30) + le32(0),  # both real boolean bits round-trip
    le32(0),  # tone type missing -> errpos 4
    le32(1),  # tone type missing with the name bit set -> errpos 4
    le32(1) + le32(0),  # name claimed, missing -> errpos 8
    le32(2) + le32(0) + le64(7),  # access claimed, missing -> errpos 16
    le32(0x3F) + le32(3) + td_string(b"slug") + le64(1),  # access missing after name and id
    le32(0) + le32(0) + b"\x00",  # trailing byte -> fetch_end errpos 8
    le32(1) + le32(0) + b"\x05ab",  # truncated name payload -> errpos 12
    le32(1) + le32(0) + bytes([254, 5, 0, 0]) + b"hello",  # long-form string header
    le32(0x3F) + le32(-1) + td_string(b"n") + le64(-1) + le64(-1) + td_string(b"x"),  # negative fields
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=" + "00" * 8),
    ("wire", 1, "st len=16 bytes=01000000010000000568656c6c6f0000"),
    ("wire", 2, "st len=24 bytes=06000000020000007b00000000000000c801000000000000"),
    ("wire", 9, "st len=16 bytes=01000000000000000568656c6c6f0000"),
    (
        "wire",
        10,
        "p ok=0 errpos=0 left=0 tone=0 name= id=0 access=0 lang= emojify=0 proofread=0 empty=1 restore=0000000000000000",
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 tone=0 name= id=0 access=0 lang= emojify=0 proofread=0 empty=1 restore=0000000000000000",
    ),
    (
        "wire",
        19,
        "p ok=1 errpos=-1 left=0 tone=3 name=736c7567 id=1 access=2 lang=656e emojify=1 proofread=1 empty=0 restore=3f0000000300000004736c75670000000100000000000000020000000000000002656e00",
    ),
    (
        "wire",
        20,
        "p ok=0 errpos=4 left=0 tone=0 name= id=0 access=0 lang= emojify=0 proofread=0 empty=1 restore=0000000000000000",
    ),
    (
        "wire",
        23,
        "p ok=1 errpos=-1 left=0 tone=0 name= id=0 access=0 lang= emojify=0 proofread=0 empty=1 restore=0000000000000000",
    ),
    (
        "wire",
        26,
        "p ok=1 errpos=-1 left=0 tone=0 name= id=0 access=0 lang= emojify=1 proofread=1 empty=0 restore=3000000000000000",
    ),
    (
        "wire",
        30,
        "p ok=1 errpos=-1 left=0 tone=0 name= id=7 access=0 lang= emojify=0 proofread=0 empty=1 restore=02000000000000000700000000000000",
    ),
    (
        "wire",
        31,
        "p ok=0 errpos=24 left=0 tone=3 name=736c7567 id=1 access=0 lang= emojify=1 proofread=1 empty=0 restore=330000000300000004736c75670000000100000000000000",
    ),
    (
        "wire",
        35,
        "p ok=1 errpos=-1 left=0 tone=-1 name=6e id=-1 access=-1 lang=78 emojify=1 proofread=1 empty=0 restore=3f000000ffffffff016e0000ffffffffffffffffffffffffffffffff01780000",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the telegram_api::inputAiComposeStyle constructor, "
    "get_input_ai_compose_style, get_text_composition_parameters_object, "
    "copy_tone_name_if_same and operator== need telegram_api/generated API objects",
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


def hex_field(line: str, key: str) -> bytes:
    value = field(line, key)
    return b"" if value == "-" else bytes.fromhex(value)


def parse_name_token(token: str) -> bytes:
    if token == "-":
        return b""
    if token.startswith("hex-"):
        return bytes.fromhex(token[4:])
    return token.encode()


def spec_fields(spec: str):
    tokens = spec.split(" ")
    return (
        int(tokens[1]),
        parse_name_token(tokens[2]),
        int(tokens[3]),
        int(tokens[4]),
        parse_name_token(tokens[5]),
        tokens[6] == "1",
        tokens[7] == "1",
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
        expected = hexs(style_wire(*spec_fields(spec)))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 8 zero bytes.
    if rows[0] != "st len=8 bytes=" + "00" * 8:
        print(f"CHECK FAIL wire[0]: default object is not 8 zero bytes {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 4: every printed `empty` equals the Python predicate.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = is_empty(
            int(field(row, "tone")),
            hex_field(row, "lang"),
            field(row, "emojify") == "1",
            field(row, "proofread") == "1",
        )
        if field(row, "empty") != str(int(expected)):
            print(f"CHECK FAIL wire[{index}]: empty disagrees with the model {row!r}")
            ok = False

    # Prediction 5: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = style_wire(
            int(field(row, "tone")),
            hex_field(row, "name"),
            int(field(row, "id")),
            int(field(row, "access")),
            hex_field(row, "lang"),
            field(row, "emojify") == "1",
            field(row, "proofread") == "1",
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {hexs(expected)!r}")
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
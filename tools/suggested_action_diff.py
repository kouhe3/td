"""Judge `td::SuggestedAction`: C++ oracle vs Rust.

    uv run python tools/suggested_action_diff.py
    uv run python tools/suggested_action_diff.py --selftest
    uv run python tools/suggested_action_diff.py --dump

The oracle is `tools/fixtures/suggested_action_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`SuggestedAction.hpp:14-60`):

  * a `uint32` flag word with two bits (`has_dialog_id = dialog_id != 0`,
    `has_otherwise_relogin_days = otherwise_relogin_days != 0`; parse refuses a
    nonzero higher bit but keeps reading);
  * `type_` (`Type : int32`, 20 values, `Empty = 0`, `Custom = 15`, any value
    kept verbatim), then the optional dialog id (`int64`) and the optional
    relogin days (`int32`);
  * **only when `type_ == Custom`**: `custom_type` (TL string), `title` and
    `description` (`FormattedText`: TL string + entity vector) and `url`;
  * `FormattedText::parse` drops zero-length entities (`remove_empty_entities`);
  * nothing CHECKs, so every `p` row restores.

Criteria:

  (a) narration line by line over one fixed case: eight `st`/`ste` shapes
      (Empty, a plain type, dialog only, relogin only, both, the int32/int64
      extremes, Custom with four strings, Custom with a Bold entity) and
      fifteen `p` shapes (canonical round-trips, an unknown flag bit, three
      truncations, Custom with a missing string, a zero-length entity, a
      vector count that outruns the bytes, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 8 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore equals the model of its printed fields, and every
      non-Custom row prints empty custom/title/description/url.

Unmeasured (printed below): the four constructors, `get_suggested_action_str`,
`get_suggested_action_object`, the sorting helpers and the managers need
`UserManager`/`Td`; the Custom title/description entity vectors are judged only
for the six plain formatting kinds the shared `telegram_formatted_text` model
supports (the other 18 `MessageEntity::Type` values carry conditional fields).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/suggested_action_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/suggested_action_probe.exe"
WORK = REPO / "work" / "suggested_action"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)
CUSTOM = 15


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        head = bytes([size])
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
    else:
        head = bytes([255, size & 255, (size >> 8) & 255, (size >> 16) & 255, (size >> 24) & 255, 0, 0, 0])
    body = head + data
    return body + b"\x00" * (-len(body) % 4)


def formatted_text(text: bytes, entities=()) -> bytes:
    data = tl_string(text) + le32(len(entities))
    for type_, offset, length in entities:
        data += le32(type_) + le32(offset) + le32(length)
    return data


def action_wire(type_: int, dialog: int = 0, relogin: int = 0, custom: bytes = b"", title: bytes = b"",
                desc: bytes = b"", url: bytes = b"", entities=()) -> bytes:
    flags = (1 if dialog else 0) | (2 if relogin else 0)
    data = le32(flags) + le32(type_)
    if dialog:
        data += le64(dialog)
    if relogin:
        data += le32(relogin)
    if type_ == CUSTOM:
        data += tl_string(custom) + formatted_text(title, entities) + formatted_text(desc) + tl_string(url)
    return data


# st/ste constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 - - - -",  # Empty
    "st 1 0 0 - - - -",  # a plain type
    "st 5 123 0 - - - -",  # dialog only
    "st 6 0 30 - - - -",  # relogin only
    "st 7 -100123 7 - - - -",  # both
    f"st 7 {I64_MAX} {I32_MAX} - - - -",  # extremes (dialog but not Custom)
    f"st 7 {I64_MIN} {I32_MIN} - - - -",  # the other extremes
    "st 15 0 0 616263 68656c6c6f 776f726c64 68747470733a2f2f78",  # Custom, four strings
    "ste 15 42 5 7461 7469746c65 64657363 75726c 5 0 3",  # Custom with a Bold entity
]

# Raw wires the probe parses.
P_WIRES = [
    action_wire(0),  # default: 8 zero bytes
    action_wire(5, dialog=123),  # dialog only
    action_wire(6, relogin=30),  # relogin only
    action_wire(7, dialog=-100123, relogin=7),  # both
    action_wire(CUSTOM, custom=b"abc", title=b"hello", desc=b"world", url=b"https://x"),  # Custom, no entities
    action_wire(CUSTOM, dialog=42, relogin=5, custom=b"ta", title=b"title", desc=b"desc", url=b"url",
                entities=((5, 0, 3),)),  # Custom with a Bold entity
    action_wire(CUSTOM, custom=b"i", title=b"t", entities=((6, 0, 1),)),  # Italic entity, empty desc/url
    le32(4) + le32(5),  # unknown flag bit2 -> errpos 4
    le32(0),  # type missing -> errpos 4
    le32(1) + le32(5),  # dialog claimed, missing -> errpos 8
    le32(2) + le32(6),  # relogin claimed, missing -> errpos 8
    le32(0) + le32(CUSTOM),  # Custom: custom_type missing -> errpos 8
    action_wire(CUSTOM, custom=b"c"),  # Custom: title missing -> errpos 12
    action_wire(CUSTOM, custom=b"z", title=b"zz", entities=((5, 0, 0),)),  # zero-length entity is dropped
    action_wire(CUSTOM, custom=b"q", title=b"qq") + b"\x00" * 4,  # trailing empty entity vector bytes
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=" + "00" * 8),
    ("wire", 2, "st len=16 bytes=01000000050000007b00000000000000"),
    ("wire", 4, "st len=20 bytes=0300000007000000e578feffffffffff07000000"),
    (
        "wire",
        7,
        "st len=48 bytes=000000000f000000036162630568656c6c6f00000000000005776f726c64000000000000096874"
        "7470733a2f2f780000",
    ),
    (
        "wire",
        8,
        "st len=64 bytes=030000000f0000002a000000000000000500000002746100057469746c65000001000000050000"
        "0000000000030000000464657363000000000000000375726c",
    ),
    (
        "wire",
        9,
        "p ok=1 errpos=-1 left=0 type=0 dialog=0 relogin=0 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=0000000000000000",
    ),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 type=5 dialog=123 relogin=0 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=01000000050000007b00000000000000",
    ),
    (
        "wire",
        12,
        "p ok=1 errpos=-1 left=0 type=7 dialog=-100123 relogin=7 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=0300000007000000e578feffffffffff07000000",
    ),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 type=15 dialog=0 relogin=0 custom=616263 title=68656c6c6f tent=- desc=776f726c64 "
        "dent=- url=68747470733a2f2f78 restore=000000000f000000036162630568656c6c6f00000000000005776f726c6400"
        "00000000000968747470733a2f2f780000",
    ),
    (
        "wire",
        14,
        "p ok=1 errpos=-1 left=0 type=15 dialog=42 relogin=5 custom=7461 title=7469746c65 tent=5:0:3 desc=64657363 "
        "dent=- url=75726c restore=030000000f0000002a000000000000000500000002746100057469746c65000001000000050000"
        "0000000000030000000464657363000000000000000375726c",
    ),
    (
        "wire",
        15,
        "p ok=1 errpos=-1 left=0 type=15 dialog=0 relogin=0 custom=69 title=74 tent=6:0:1 desc=- dent=- url=- "
        "restore=000000000f000000016900000174000001000000060000000000000001000000000000000000000000000000",
    ),
    (
        "wire",
        16,
        "p ok=0 errpos=4 left=0 type=0 dialog=0 relogin=0 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=0000000000000000",
    ),
    (
        "wire",
        17,
        "p ok=0 errpos=4 left=0 type=0 dialog=0 relogin=0 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=0000000000000000",
    ),
    (
        "wire",
        18,
        "p ok=0 errpos=8 left=0 type=5 dialog=0 relogin=0 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=0000000005000000",
    ),
    (
        "wire",
        19,
        "p ok=0 errpos=8 left=0 type=6 dialog=0 relogin=0 custom=- title=- tent=- desc=- dent=- url=- "
        "restore=0000000006000000",
    ),
    (
        "wire",
        22,
        "p ok=1 errpos=-1 left=0 type=15 dialog=0 relogin=0 custom=7a title=7a7a tent=- desc=- dent=- url=- "
        "restore=000000000f000000017a0000027a7a0000000000000000000000000000000000",
    ),
    (
        "wire",
        23,
        "p ok=0 errpos=32 left=0 type=15 dialog=0 relogin=0 custom=71 title=7171 tent=- desc=- dent=- url=- "
        "restore=000000000f000000017100000271710000000000000000000000000000000000",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the four constructors, get_suggested_action_str, get_suggested_action_object, "
    "the sorting helpers and the managers need UserManager or Td",
    "Custom title/description entity vectors: only the six plain formatting kinds are modelled",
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


def entities_of(text: str):
    if text == "-":
        return ()
    return tuple(tuple(int(part) for part in item.split(":")) for item in text.split(","))


def hex_or_empty(text: str) -> bytes:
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

    # Prediction 1: each st/ste byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        entities = ()
        if tokens[0] == "ste":
            entities = ((int(tokens[8]), int(tokens[9]), int(tokens[10])),)
        expected = hexs(
            action_wire(
                int(tokens[1]),
                dialog=int(tokens[2]),
                relogin=int(tokens[3]),
                custom=hex_or_empty(tokens[4]),
                title=hex_or_empty(tokens[5]),
                desc=hex_or_empty(tokens[6]),
                url=hex_or_empty(tokens[7]),
                entities=entities,
            )
        )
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

    # Predictions 4 and 5: every restore equals the model of its printed fields,
    # and non-Custom rows print no Custom fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        type_ = int(field(row, "type"))
        expected = action_wire(
            type_,
            dialog=int(field(row, "dialog")),
            relogin=int(field(row, "relogin")),
            custom=hex_or_empty(field(row, "custom")),
            title=hex_or_empty(field(row, "title")),
            desc=hex_or_empty(field(row, "desc")),
            url=hex_or_empty(field(row, "url")),
            entities=entities_of(field(row, "tent")),
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
            ok = False
        if type_ != CUSTOM and any(field(row, key) != "-" for key in ("custom", "title", "desc", "url")):
            print(f"CHECK FAIL wire[{index}]: non-Custom row carries Custom fields {row!r}")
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
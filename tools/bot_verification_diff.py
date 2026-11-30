"""Judge `td/telegram/BotVerification.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/bot_verification_diff.py
    uv run python tools/bot_verification_diff.py --selftest

The oracle is `tools/fixtures/bot_verification_probe.cpp` over `libtdcore.a`
(no `Td`; the object getter needs a live `Td`, `add_dependencies` only touches a
private `Dependencies` set, and `store`/`parse` are never instantiated). The face
is the constructor, the static `get_bot_verification` filter, `is_valid`,
`operator==` and `operator<<`:

  * the constructor returns a default object for a null pointer, otherwise
    copies both ids without validation and builds the description through the
    shared `get_formatted_text` pipeline;
  * `get_bot_verification` returns null for a null pointer and for an invalid
    result;
  * `is_valid()` is `0 < bot <= 2^40-1 && icon != 0` -- a negative custom emoji
    id is valid;
  * the printer is `verified by user <bot> with custom emoji <icon> and
    "<text>" with entities {[Bold, offset = 0, length = 3], ...}`.

Criteria:

  (a) narration line by line over four fixed cases: every validity edge (bot
      0/1/2^40-1/2^40 and icon 0/1/-1/INT64_MAX), four text shapes (empty,
      trailing space, entity, nested entity, invalid UTF-8), the null
      constructor, the factory's rejection of each invalid shape, and six `==`
      shapes including an entity-only difference;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: no judged path has a `CHECK`/`UNREACHABLE`;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- validity is the documented predicate, the printer has the five
      fixed parts plus the entity list, and the factory is null exactly on the
      invalid rows.

Unmeasured (printed below): the `Td` object getter, `add_dependencies`,
`store`/`parse`, entity kinds outside the six the shared grammar builds, and
`get_formatted_text`'s `find_entities` fallback.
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
DEFAULT_CPP = "C:/tmp/td-probe/bot_verification_probe.exe"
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

CASES = [
    ("bv", ["bv " + " ".join(spec) for spec in BV_SPECS]),
    ("bvnull", ["bvnull"]),
    ("get", ["get " + " ".join(spec) for spec in GET_SPECS]),
    ("eq", ["eq " + " ".join(lhs) + " ;; " + " ".join(rhs) for lhs, rhs in EQ_SPECS]),
    ("skips", ["# comment", "", "   # indented", "bv 5 7 61 -", "", "bvnull"]),
]

EXPECTED_ROWS = {"bv": 14, "bvnull": 1, "get": 5, "eq": 6, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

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
]

UNMEASURED = [
    "object_getter: get_bot_verification_object needs a live Td",
    "add_dependencies: only the private user set of Dependencies changes",
    "store_parse: the storer/parser templates are never instantiated here",
    "entity_kinds: only the six the shared grammar builds",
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
    for index, (row, spec) in enumerate(zip(cpp_lines.get("bv", []), BV_SPECS)):
        if field(row, "valid") != ("1" if is_valid(spec[0], spec[1]) else "0"):
            print(f"CHECK FAIL bv[{index}]: validity is not 0 < bot <= 2^40-1 && icon != 0 {row!r}")
            ok = False

    # Prediction 2: the printer has the five fixed parts plus the entity list.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("bv", []), BV_SPECS)):
        if field(row, "print") != expected_print(row, field(row, "bot"), field(row, "icon")):
            print(f"CHECK FAIL bv[{index}]: print is not the documented shape {row!r}")
            ok = False

    # Prediction 3: the factory is null exactly on the invalid inputs.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("get", []), GET_SPECS)):
        got_null = "null=1" in row
        if got_null == is_valid(spec[0], spec[1]):
            print(f"CHECK FAIL get[{index}]: factory nullness is not !is_valid {row!r}")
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

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
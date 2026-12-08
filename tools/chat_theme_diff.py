"""Judge `td/telegram/ChatTheme.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/chat_theme_diff.py
    uv run python tools/chat_theme_diff.py --selftest

The oracle is `tools/fixtures/chat_theme_probe.cpp` over `libtdcore.a` (no
`Td`; the Gift branch constructs `StarGift`/`ThemeSettings` from one and is out
of scope, as are `add_dependencies` and `store`/`parse`). The judged face is the
static `emoji` factory, `is_default`/`is_gift`, `get_chat_theme_object`'s
Default/Emoji branches, `operator==` and `operator<<`:

  * `emoji("")` stays Default, a non-empty string becomes Emoji with the bytes
    moved in unvalidated;
  * `is_default`/`is_gift` are the two `type_` comparisons;
  * the object getter is nullptr for Default and `chatThemeEmoji(name)` for
    Emoji;
  * the printer is `default` or `emoji <bytes>` -- no quotes;
  * `==` conjoins type, emoji, star_gift, light and dark; with no Gift object
    reachable here it is `type && emoji`.

Criteria:

  (a) narration line by line over four fixed cases: the empty string, ASCII,
      multi-byte UTF-8, invalid UTF-8, a space and a long payload; the default
      constructor; and six `==` shapes including Default vs empty-string Emoji;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: the `UNREACHABLE` arms need a Gift object, unreachable
      without a `Td`;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- `default` is exactly the empty payload, `gift` is always 0, and the
      printer/object are the two documented shapes with the raw bytes.

Unmeasured (printed below): the Gift branch (wire constructor,
`get_gift_chat_theme_object`, `add_dependencies`, and the
`star_gift_`/`theme_settings_` equality terms), `store`/`parse`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/chat_theme_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/chat_theme_probe.exe"
WORK = REPO / "work" / "chat_theme"

CHAT_THEME_EMOJI_ID = -1863920197

CT_SPECS = [
    # emoji payloads (`-` is the empty string)
    "-",
    "61",
    "68656c6c6f",
    "f09f9880",
    "00ff",
    "20",
    ("41" * 64),
]

EQ_SPECS = [
    ("-", "-"),
    ("-", "def"),
    ("def", "-"),
    ("-", "61"),
    ("61", "61"),
    ("61", "62"),
    ("00ff", "00ff"),
]

CASES = [
    ("ct", ["ct " + spec for spec in CT_SPECS]),
    ("ctdef", ["ctdef"]),
    ("eq", ["eq " + lhs + " ;; " + rhs for lhs, rhs in EQ_SPECS]),
    ("skips", ["# comment", "", "   # indented", "ct 61", "", "ctdef"]),
]

EXPECTED_ROWS = {"ct": 7, "ctdef": 1, "eq": 7, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

SELFTEST_CELLS = [
    ("ct", 0, "ct default=1 gift=0 print=64656661756c74 obj=null"),
    (
        "ct",
        2,
        "ct default=0 gift=0 print=656d6f6a692068656c6c6f obj=-1863920197 oname=68656c6c6f",
    ),
    (
        "ct",
        4,
        "ct default=0 gift=0 print=656d6f6a692000ff obj=-1863920197 oname=00ff",
    ),
    ("ctdef", 0, "ctdef default=1 gift=0 print=64656661756c74 obj=null"),
    ("eq", 0, "eq eq=1"),
]

UNMEASURED = [
    "gift_branch: the wire constructor and get_gift_chat_theme_object build StarGift/ThemeSettings from a Td",
    "equality_terms: the star_gift/light_theme/dark_theme terms only differ on the unreachable Gift branch",
    "add_dependencies: only the private user set of Dependencies changes",
    "store_parse: the storer/parser templates are never instantiated here",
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


def is_default(spec: str) -> bool:
    return spec in ("-", "def")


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

    # Predictions 1 + 2: `default` is exactly the empty payload and `gift` is
    # always 0 on this half.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("ct", []), CT_SPECS)):
        if field(row, "default") != ("1" if is_default(spec) else "0"):
            print(f"CHECK FAIL ct[{index}]: default is not the empty payload {row!r}")
            ok = False
        if field(row, "gift") != "0":
            print(f"CHECK FAIL ct[{index}]: gift must be 0 without a Td {row!r}")
            ok = False

    # Prediction 3: the printer and the object are the two documented shapes
    # carrying the raw bytes.
    for name, specs in (("ct", CT_SPECS), ("ctdef", ["def"])):
        for index, (row, spec) in enumerate(zip(cpp_lines.get(name, []), specs)):
            raw = decode_hex(spec) if name == "ct" else b""
            expected_print = b"default" if not raw else b"emoji " + raw
            if field(row, "print") != expected_print.hex():
                print(f"CHECK FAIL {name}[{index}]: print is not default/emoji+bytes {row!r}")
                ok = False
            if not raw:
                if field(row, "obj") != "null":
                    print(f"CHECK FAIL {name}[{index}]: default theme has an object {row!r}")
                    ok = False
            else:
                if field(row, "obj") != str(CHAT_THEME_EMOJI_ID) or field(row, "oname") != raw.hex():
                    print(f"CHECK FAIL {name}[{index}]: emoji object is not chatThemeEmoji(name) {row!r}")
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
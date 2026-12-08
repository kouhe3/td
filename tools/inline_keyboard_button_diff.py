"""Judge `td::InlineKeyboardButton` (`td/telegram/InlineKeyboardButton.hpp`): C++ oracle vs Rust.

    uv run python tools/inline_keyboard_button_diff.py
    uv run python tools/inline_keyboard_button_diff.py --selftest

The oracle is `tools/fixtures/inline_keyboard_button_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair plus `KeyboardButtonStyle`'s own pair:

  * `store` always writes a `uint32` of five flags (has_id, has_user_id,
    has_forward_text, has_data, has_style), then `type_` (`int32`), the optional
    `id_`/`user_id_` (`int64`), `text_`, and the optional `forward_text_` /
    `data_` strings and style; the style is two flags plus an optional `int32`
    type and `int64` custom emoji id (valid iff `!= 0`);
  * `parse` has **two layouts**: at `Version::AddKeyboardButtonFlags` (35) it
    reads the flag word, below it reads `type_`, an `id_` only for
    `Type::UrlAuth`, then `text_` and `data_` unconditionally — and the `id_`
    itself is `int64` from `Support64BitIds` (33) but `int32` below;
  * `store` is version-independent, so an old-layout wire re-stores in the flag
    layout (and an `int32` id becomes `int64`);
  * nothing is validated: `type_` and the style type are raw `int32`s.

Criteria:

  (a) narration line by line over one fixed case: seven `st` shapes (empty, all
      five bits, an invalid user id, a `-1` id, a style-only emoji, an
      out-of-range type) and eighteen `p`/`pv` shapes (round-trips, the high
      flag bit, a style whose flag word has an undeclared bit, a truncated style
      payload, and the three old-layout regimes — no id, `int64` id, `int32` id
      — plus the id-zero drop and a truncated old layout);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: neither pair has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every `restore` is at least the twelve bytes of an
      empty button with a flag word inside the five declared bits.

Unmeasured (printed below): the object face (the `telegram_api` and `td_api`
constructors, `get_input_keyboard_inline_button`, the printers) needs a live
`Td` or `UserManager`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/inline_keyboard_button_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/inline_keyboard_button_probe.exe"
WORK = REPO / "work" / "inline_keyboard_button"

WIRE = [
    "st 1 0 0 6869 - - 0 0",
    "st 6 5 7 6869 666f 6461 1 42",
    "st 0 0 0 - - - 0 0",
    "st 11 -1 1099511627776 61 - - 2 0",
    "st 5 0 0 - - - 0 -1",
    "st 99 0 0 61 - - 9 0",
    "st 6 0 0 61 - - 0 0",
    "p 1f00000006000000050000000000000007000000000000000268690002666f0002646100"
    "03000000010000002a00000000000000",
    "p 110000000b000000ffffffffffffffff016100000100000002000000",
    "p 10000000050000000000000002000000ffffffffffffffff",
    "p 000000000000000000000000",
    "p 20000000",
    "p 10000000010000000000000003000000010000002a00000000000000",
    "p 10000000010000000000000004000000",
    "p 10000000010000000000000002000000",
    "pv 34 010000000268690000000000",
    "pv 34 010000000268690001610000",
    "pv 34 0600000005000000000000000268690000000000",
    "pv 32 06000000050000000268690000000000",
    "pv 34 0600000000000000000000000268690000000000",
    "pv 32 06000000000000000268690000000000",
    "pv 34 000000000268690001610000",
    "pv 34 01000000",
    "pv 33 0600000001000000000000000268690000000000",
    "pv 32 06000000010000000268690000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000100000002686900"),
    (
        "wire",
        1,
        "st len=52 bytes=1f00000006000000050000000000000007000000000000000268690002666f0002646100"
        "03000000010000002a00000000000000",
    ),
    ("wire", 3, "st len=28 bytes=110000000b000000ffffffffffffffff016100000100000002000000"),
    ("wire", 5, "st len=20 bytes=1000000063000000016100000100000009000000"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 restore=1f00000006000000050000000000000007000000000000000268690002666f00"
    "0264610003000000010000002a00000000000000"),
    ("wire", 11, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 restore=10000000010000000000000003000000010000002a00000000000000"),
    ("wire", 13, "p ok=0 errpos=16 left=0 restore=000000000100000000000000"),
    ("wire", 16, "p ok=1 errpos=-1 left=0 restore=08000000010000000268690001610000"),
    ("wire", 17, "p ok=1 errpos=-1 left=0 restore=0100000006000000050000000000000002686900"),
    ("wire", 18, "p ok=1 errpos=-1 left=0 restore=0100000006000000050000000000000002686900"),
    ("wire", 21, "p ok=1 errpos=-1 left=0 restore=08000000000000000268690001610000"),
    ("wire", 22, "p ok=0 errpos=4 left=0 restore=000000000100000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the telegram_api/td_api constructors, get_input_keyboard_inline_button, "
    "the button object getter and the printers need a live Td or UserManager",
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

    # Prediction 1: `st` is exactly `len` bytes, hex or not.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("st "):
            continue
        length = int(field(row, "len"))
        if len(field(row, "bytes")) != 2 * length:
            print(f"CHECK FAIL wire[{index}]: store length disagrees with the hex {row!r}")
            ok = False

    # Prediction 2: a parse succeeded exactly when `errpos` is -1.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not (row.startswith("p ") or row.startswith("pv ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False

    # Prediction 3: `store` always writes the flag word and the type, so a
    # restore is at least 12 bytes and its flags never exceed the five bits.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p") else None
        if hex_field is None:
            continue
        text = field(row, hex_field)
        if len(text) < 24:
            print(f"CHECK FAIL wire[{index}]: restore shorter than an empty button {row!r}")
            ok = False
            continue
        flags = int.from_bytes(bytes.fromhex(text[:8]), "little")
        if flags & ~0x1F:
            print(f"CHECK FAIL wire[{index}]: restore flags {flags:#x} carry an undeclared bit {row!r}")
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
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
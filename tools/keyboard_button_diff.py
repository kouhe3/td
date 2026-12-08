"""Judge `td::KeyboardButton` (`td/telegram/KeyboardButton.hpp`): C++ oracle vs Rust.

    uv run python tools/keyboard_button_diff.py
    uv run python tools/keyboard_button_diff.py --selftest

The oracle is `tools/fixtures/keyboard_button_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair of
`KeyboardButton` plus the nested `RequestedDialogType` pair:

  * three computed flags (has_url, has_requested_dialog_type = the pointer is
    non-null, has_style = the style is not default), then the raw `type_`
    (`int32`), `text_`, the optional url, the optional `RequestedDialogType`
    (written with no null marker) and the optional style;
  * `parse` uses the `Version::AddKeyboardButtonFlags` (35) split: below 35 only
    `type_` and `text_` are read;
  * `RequestedDialogType`: fifteen flags — the first ten copied,
    `has_max_quantity = max_quantity_ != 1`, and the two string bits — then the
    type/button id, the two optional `AdministratorRights` payloads (unmeasured
    here), `max_quantity_` and the two suggested strings.

Criteria:

  (a) narration line by line over one fixed case: eight `st` shapes (empty,
      text, url, style, an RDT with defaults, all ten copied bools plus
      `max_quantity = 3`, the two suggested strings, and an out-of-range
      keyboard-button type) and eighteen `p`/`pv` shapes (round-trips, the
      35-old layout, the `max_quantity = 1` collapse, a truncated RDT, an RDT
      bit 15, a `has_url` with no url, a stray outer bit, and three
      truncations);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: the only CHECKs are the unreachable `unique_ptr` guards;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every restore is at least the twelve bytes of an
      empty button with a flag word inside the three declared bits.

Unmeasured (printed below): the two `AdministratorRights` payloads (bits 10/11
of `RequestedDialogType`), which need that class's own pair, and the object face
(`Td`/`UserManager`).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/keyboard_button_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/keyboard_button_probe.exe"
WORK = REPO / "work" / "keyboard_button"

WIRE = [
    "st 0 - - 0 0 0 0 0 1 0000000000 - -",
    "st 0 6869 - 0 0 0 0 0 1 0000000000 - -",
    "st 1 6869 68747470 0 0 0 0 0 1 0000000000 - -",
    "st 7 61 2d 1 42 0 0 0 1 0000000000 - -",
    "st 6 - - 0 0 1 0 5 1 0000000000 - -",
    "st 6 - - 0 0 1 1 5 3 1111111111 - -",
    "st 6 - - 0 0 1 2 7 1 0000000001 666f6f 626172",
    "st 3 - - 0 0 0 0 0 1 0000000000 - -",
    "p 00000000",
    "p 01000000",
    "p 08000000",
    "p 00",
    "p 0c000000",
    "p 10000000",
    "p 000000000000000000000000",
    "pv 34 0100000002686900",
    "p 02000000060000000000000000100000030000000900000002000000",
    "p 02000000060000000000000000100000030000000900000001000000",
    "p 02000000060000000000000000620000020000000700000003666f6f03626172",
    "p 0200000006000000000000000010000003000000",
    "p 02000000060000000000000000800000030000000900000002000000",
    "p 010000000100000000000000",
    "p 08000000",
    "p 00",
    "p 01000000",
    "pv 34 010000000268690000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000000000000000000"),
    ("wire", 2, "st len=20 bytes=0100000001000000026869000468747470000000"),
    ("wire", 3, "st len=32 bytes=050000000700000001610000012d000003000000010000002a00000000000000"),
    ("wire", 5, "st len=28 bytes=020000000600000000000000ff130000010000000500000003000000"),
    ("wire", 6, "st len=32 bytes=02000000060000000000000000620000020000000700000003666f6f03626172"),
    ("wire", 14, "p ok=1 errpos=-1 left=0 restore=000000000000000000000000"),
    ("wire", 15, "p ok=1 errpos=-1 left=0 restore=000000000100000002686900"),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 restore=02000000060000000000000000100000030000000900000002000000",
    ),
    (
        "wire",
        17,
        "p ok=1 errpos=-1 left=0 restore=020000000600000000000000000000000300000009000000",
    ),
    (
        "wire",
        19,
        "p ok=0 errpos=20 left=0 restore=02000000060000000000000000100000030000000000000000000000",
    ),
    ("wire", 20, "p ok=0 errpos=16 left=0 restore=020000000600000000000000000000000000000000000000"),
    ("wire", 21, "p ok=0 errpos=12 left=0 restore=000000000100000000000000"),
    ("wire", 25, "p ok=0 errpos=8 left=0 restore=000000000100000002686900"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "RequestedDialogType administrator rights: the two payloads behind bits 10/11 need "
    "AdministratorRights' own pair",
    "object face: the Td/UserManager constructors, the td_api object and the printers need a live Td",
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

    # Prediction 3: `store` always writes the flag word, the type and the text,
    # so a restore is at least 12 bytes and its flags stay inside the three bits.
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
        if flags & ~0x7:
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
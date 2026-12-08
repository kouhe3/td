"""Judge `td::BotVerifierSettings` (`td/telegram/BotVerifierSettings.hpp`): C++ oracle vs Rust.

    uv run python tools/bot_verifier_settings_diff.py
    uv run python tools/bot_verifier_settings_diff.py --selftest

The oracle is `tools/fixtures/bot_verifier_settings_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair plus
the `MessageEntity` payload it carries:

  * a `uint32` of three flags — bit 0 `has_description`
    (`!description_.text.empty()`), bit 1 `can_modify_custom_description_`
    (copied), bit 2 `has_description_entities`
    (`!description_.entities.empty()`);
  * the icon (`CustomEmojiId`, a bare `int64`, never validated), the company
    string, the optional text and the optional `vector<MessageEntity>`;
  * the fields are written directly, so `FormattedText`'s pair — and its
    `remove_empty_entities` — never runs: an out-of-range or empty-span entity
    survives the round trip;
  * no CHECK: nothing here aborts.

Criteria:

  (a) narration line by line over one fixed case: thirteen `st` shapes (empty,
      icon only, the modify bit, company/text, text plus entity, entities with
      an empty text, everything at once, and one entity of every payload shape)
      and fourteen `p` shapes (round-trips, flag bits above the declared three,
      a missing icon/company/text/entity, the `0x7fffffff` count, a count that
      outruns the bytes and trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the flag word never carries an undeclared bit, every object holds
      at least the flags, the icon and an empty company, and `ok` iff
      `errpos == -1` with no bytes left over.

Unmeasured (printed below): the object face (`is_valid`,
`get_bot_verifier_settings`, `get_bot_verification_parameters_object`, the
`telegram_api` constructor and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/bot_verifier_settings_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/bot_verifier_settings_probe.exe"
WORK = REPO / "work" / "bot_verifier_settings"

WIRE = [
    "st 0 - 0 - -",
    "st 123 - 0 - -",
    "st -1 - 1 - -",
    "st 5 61636d65 0 6869 -",
    "st 5 - 0 6869 5,0,2",
    "st 5 - 0 - 5,0,2",
    "st 5 61636d65 1 6869 5,0,2;22,3,4,100,6",
    "st 0 - 0 - 9,0,2,0301",
    "st 0 - 0 - 20,0,1,42",
    "st 0 - 0 - 11,0,1,33",
    "st 0 - 0 - 99,0,1",
    "st 0 - 0 - 10,0,3,02616200",
    "st 0 - 0 - 18,0,1,7",
    "p 08000000",
    "p 09000000",
    "p 04000000",
    "p 00000000",
    "p 000000000100000000000000",
    "p 00000000010000000000000000000000",
    "p 01000000000000000000000000000000",
    "p 0100000000000000000000000000000002686900",
    "p 0400000000000000000000000000000001000000",
    "p 040000000000000000000000000000007fffffff",
    "p 0400000000000000000000000000000003000000"
    + "050000000000000002000000050000000000000002000000",
    "p 0000000000000000000000000000000000",
    "p 0400000000000000000000000000000001000000140000000000000001",
    "p 02000000000000000000000000000000",
    "p 0700000005000000000000000461636d650000000268690002000000"
    + "0500000000000000020000001600000003000000040000006400000006000000",
    "p 08000000000000000000000000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000000000000000000000000000"),
    ("wire", 1, "st len=16 bytes=000000007b0000000000000000000000"),
    ("wire", 2, "st len=16 bytes=02000000ffffffffffffffff00000000"),
    (
        "wire",
        3,
        "st len=24 bytes=0100000005000000000000000461636d6500000002686900",
    ),
    (
        "wire",
        6,
        "st len=60 bytes=0700000005000000000000000461636d650000000268690002000000"
        "0500000000000000020000001600000003000000040000006400000006000000",
    ),
    (
        "wire",
        7,
        "st len=36 bytes=040000000000000000000000000000000100000009000000000000000200000002030100",
    ),
    ("wire", 13, "p ok=0 errpos=4 left=0 restore=00000000000000000000000000000000"),
    ("wire", 15, "p ok=0 errpos=4 left=0 restore=00000000000000000000000000000000"),
    ("wire", 16, "p ok=0 errpos=4 left=0 restore=00000000000000000000000000000000"),
    ("wire", 17, "p ok=0 errpos=12 left=0 restore=00000000010000000000000000000000"),
    ("wire", 18, "p ok=1 errpos=-1 left=0 restore=00000000010000000000000000000000"),
    ("wire", 19, "p ok=0 errpos=16 left=0 restore=00000000000000000000000000000000"),
    (
        "wire",
        23,
        "p ok=0 errpos=44 left=0 restore=0400000000000000000000000000000003000000"
        "050000000000000002000000050000000000000002000000000000000000000000000000",
    ),
    ("wire", 24, "p ok=0 errpos=16 left=0 restore=00000000000000000000000000000000"),
    (
        "wire",
        25,
        "p ok=0 errpos=28 left=0 restore=0400000000000000000000000000000001000000"
        "1400000000000000000000000000000000000000",
    ),
    (
        "wire",
        27,
        "p ok=1 errpos=-1 left=0 restore=0700000005000000000000000461636d650000000268690002000000"
        "0500000000000000020000001600000003000000040000006400000006000000",
    ),
    ("wire", 28, "p ok=0 errpos=4 left=0 restore=00000000000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: is_valid, get_bot_verifier_settings, get_bot_verification_parameters_object, "
    "the telegram_api constructor and the printers need a live Td",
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

    # Prediction 1: the flag word only ever carries the three declared bits.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p ") else None
        if hex_field is None:
            continue
        flags = int.from_bytes(bytes.fromhex(field(row, hex_field)[:8]), "little")
        if flags & ~0x7:
            print(f"CHECK FAIL wire[{index}]: flags {flags:#x} carry an undeclared bit {row!r}")
            ok = False

    # Prediction 2: flags + the int64 icon + an empty company is the floor.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p ") else None
        if hex_field is None:
            continue
        if len(field(row, hex_field)) < 32:
            print(f"CHECK FAIL wire[{index}]: object shorter than flags + icon + company {row!r}")
            ok = False

    # Prediction 3: `ok` is exactly `errpos == -1`, and a clean parse leaves
    # nothing behind.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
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
"""Judge `td::UnreadMessageReaction` (`td/telegram/MessageReaction.hpp`): C++ oracle vs Rust.

    uv run python tools/unread_message_reaction_diff.py
    uv run python tools/unread_message_reaction_diff.py --selftest

The oracle is `tools/fixtures/unread_message_reaction_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair:

  * a `uint32` flags word with a single declared bit `is_big_`;
  * `reaction_type_` is one TL string — `""`, an emoji, `#` + base64 or `$`;
  * `sender_dialog_id_` is a bare `int64`;
  * `ReactionType::store` starts with `CHECK(!is_empty())`, so an empty reaction
    cannot be written at all — that is the abort pair;
  * `parse` rejects an empty reaction only **after** both fields
    ("Invalid unread message reaction"), so the rejected object can never be
    stored back and the probe prints `restore=-`.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (an emoji, the
      big bit, the paid `$`, a `#` custom reaction, a negative dialog id and the
      zero dialog) and nine `p` shapes (two round-trips, a set undeclared bit
      with and without a payload, the empty reaction, a missing dialog, a
      truncated dialog and trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair `store_empty`: storing a default reaction dies on both
      sides with the same stdout;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the flag word never carries an undeclared bit, every stored object
      has a non-empty reaction string, and `ok` iff `errpos == -1` while `left`
      is always zero and a clean parse restores bytes rather than `-`.

Unmeasured (printed below): the object face (`get_unread_reaction_object`,
`operator==`, `operator<<`) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/unread_message_reaction_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/unread_message_reaction_probe.exe"
WORK = REPO / "work" / "unread_message_reaction"

WIRE = [
    "st 0 6f6b 42",
    "st 1 6f6b 42",
    "st 0 f09f918d 42",
    "st 0 23313233343536373839303132333435 -1000000000005",
    "st 1 24 -42",
    "st 0 6f6b 0",
    "p 01000000026f6b002a00000000000000",
    "p 02000000026f6b002a00000000000000",
    "p 00000000000000002a00000000000000",
    "p 00000000",
    "p 00000000026f6b00",
    "p 00000000026f6b002a000000000000000000",
    "p 80000000026f6b002a00000000000000",
    "p 00000000002a00000000000000",
    "p 00000000026f6b002a000000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = ["store_empty"]

SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000026f6b002a00000000000000"),
    ("wire", 1, "st len=16 bytes=01000000026f6b002a00000000000000"),
    ("wire", 2, "st len=20 bytes=0000000004f09f918d0000002a00000000000000"),
    (
        "wire",
        3,
        "st len=32 bytes=000000001023313233343536373839303132333435000000fbef5a2b17ffffff",
    ),
    ("wire", 4, "st len=16 bytes=0100000001240000d6ffffffffffffff"),
    ("wire", 5, "st len=16 bytes=00000000026f6b000000000000000000"),
    ("wire", 6, "p ok=1 errpos=-1 left=0 restore=01000000026f6b002a00000000000000"),
    ("wire", 7, "p ok=0 errpos=4 left=0 restore=-"),
    ("wire", 8, "p ok=0 errpos=16 left=0 restore=-"),
    ("wire", 9, "p ok=0 errpos=4 left=0 restore=-"),
    ("wire", 10, "p ok=0 errpos=8 left=0 restore=00000000026f6b000000000000000000"),
    ("wire", 11, "p ok=0 errpos=16 left=0 restore=00000000026f6b002a00000000000000"),
    ("wire", 12, "p ok=0 errpos=4 left=0 restore=-"),
    ("wire", 14, "p ok=0 errpos=8 left=0 restore=00000000026f6b000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_unread_reaction_object, operator== and operator<< need a live Td",
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)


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


def run_check(exe: Path, case: str, env: dict):
    proc = subprocess.run([str(exe), "--check", case], capture_output=True, text=True, env=env, timeout=120)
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


def check_abort_pair(args, env) -> bool:
    for case in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {case}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {case} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {case}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc} {cpp_err[:40]!r})")
    return True


def string_size(prefix: int, length: int) -> int:
    if length < 254:
        stored = length + 1
    elif length < (1 << 24):
        stored = length + 4
    else:
        stored = length + 8
    return (stored + 3) & ~3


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

    # Prediction 1: the flag word only ever carries `is_big`.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if row.startswith("st "):
            text = field(row, "bytes")
        elif row.startswith("p ") and field(row, "restore") != "-":
            text = field(row, "restore")
        else:
            continue
        flags = int.from_bytes(bytes.fromhex(text[:8]), "little")
        if flags & ~0x1:
            print(f"CHECK FAIL wire[{index}]: flags {flags:#x} carry an undeclared bit {row!r}")
            ok = False

    # Prediction 2: a stored object always carries a non-empty reaction string.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("st "):
            continue
        data = bytes.fromhex(field(row, "bytes"))
        if len(data) < 16:
            print(f"CHECK FAIL wire[{index}]: object shorter than flags + string + id {row!r}")
            ok = False
            continue
        prefix = data[4]
        length = prefix if prefix < 254 else data[5]
        if length == 0 or 4 + string_size(prefix, length) + 8 != len(data):
            print(f"CHECK FAIL wire[{index}]: reaction string is empty or misframed {row!r}")
            ok = False

    # Prediction 3: `ok` is exactly `errpos == -1`, a clean parse restores bytes,
    # and `fetch_end` never leaves a byte behind.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False
        if field(row, "ok") == "1" and field(row, "restore") == "-":
            print(f"CHECK FAIL wire[{index}]: a clean parse produced an unstoreable object {row!r}")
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

    disable_error_dialogs()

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

    if not check_abort_pair(args, env):
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
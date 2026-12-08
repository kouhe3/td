"""Judge `td::TempPasswordState` (`td/telegram/TempPasswordState.hpp`): C++ oracle vs Rust.

    uv run python tools/temp_password_state_diff.py
    uv run python tools/temp_password_state_diff.py --selftest

The oracle is `tools/fixtures/temp_password_state_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair:

  * the wire is `temp_password` (one TL string) plus `valid_until` (`int32`);
    there is no flag word;
  * `store` starts with `CHECK(has_temp_password)`, which is the abort pair;
  * `parse` sets the flag unconditionally and never validates the password, so
    an empty password round-trips and even a failed parse leaves a writable
    object — every `p` row prints `restore`.

Criteria:

  (a) narration line by line over one fixed case: five `st` shapes (empty, `abc`,
      `-1`, `INT32_MAX` and a one-byte password) and eight `p` shapes (two
      round-trips, a truncated tail byte, a missing `valid_until`, a one-byte
      and a three-byte string header, ten bytes of trailing junk and a negative
      `valid_until`);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair `store_empty`: storing a default state dies on both sides
      with the same stdout;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the object is exactly one TL string plus four bytes, every object is
      at least 8 bytes, and `ok` iff `errpos == -1` with nothing left over.

Unmeasured (printed below): the object face (`get_temporary_password_state_object`
and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/temp_password_state_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/temp_password_state_probe.exe"
WORK = REPO / "work" / "temp_password_state"

WIRE = [
    "st - 0",
    "st 616263 1700000000",
    "st - -1",
    "st 6869 2147483647",
    "st 04 2000000000",
    "p 0000000000000000",
    "p 036162630000000000",
    "p 000000000000000000",
    "p 00000000",
    "p 00",
    "p 036162",
    "p 00000000000000000000",
    "p 01610000ffffffff",
]

CASES = [("wire", WIRE)]

CHECK_CASES = ["store_empty"]

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=0000000000000000"),
    ("wire", 1, "st len=8 bytes=0361626300f15365"),
    ("wire", 2, "st len=8 bytes=00000000ffffffff"),
    ("wire", 3, "st len=8 bytes=02686900ffffff7f"),
    ("wire", 4, "st len=8 bytes=0104000000943577"),
    ("wire", 5, "p ok=1 errpos=-1 left=0 restore=0000000000000000"),
    ("wire", 6, "p ok=0 errpos=8 left=0 restore=0361626300000000"),
    ("wire", 7, "p ok=0 errpos=8 left=0 restore=0000000000000000"),
    ("wire", 8, "p ok=0 errpos=4 left=0 restore=0000000000000000"),
    ("wire", 9, "p ok=0 errpos=0 left=0 restore=0000000000000000"),
    ("wire", 10, "p ok=0 errpos=0 left=0 restore=0000000000000000"),
    ("wire", 11, "p ok=0 errpos=8 left=0 restore=0000000000000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 restore=01610000ffffffff"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_temporary_password_state_object and the printers need a live Td",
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

    def rows():
        for index, row in enumerate(cpp_lines.get("wire", [])):
            if row.startswith("st "):
                yield index, row, field(row, "bytes")
            elif row.startswith("p "):
                yield index, row, field(row, "restore")

    # Prediction 1: one TL string plus the four bytes of `valid_until`.
    for index, row, text in rows():
        data = bytes.fromhex(text)
        if len(data) < 4:
            print(f"CHECK FAIL wire[{index}]: no string header {row!r}")
            ok = False
            continue
        prefix = data[0]
        if prefix < 254:
            length = prefix
        elif prefix == 254:
            length = data[1] | (data[2] << 8) | (data[3] << 16)
        else:
            length = int.from_bytes(data[1:8], "little")
        if string_size(prefix, length) + 4 != len(data):
            print(f"CHECK FAIL wire[{index}]: string + int32 do not fill the buffer {row!r}")
            ok = False

    # Prediction 2: the object is never shorter than the empty form.
    for index, row, text in rows():
        if len(text) < 16:
            print(f"CHECK FAIL wire[{index}]: object shorter than an empty state {row!r}")
            ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves
    # a byte behind.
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
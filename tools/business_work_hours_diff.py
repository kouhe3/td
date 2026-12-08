"""Judge `td::BusinessWorkHours` (`td/telegram/BusinessWorkHours.hpp`): C++ oracle vs Rust.

    uv run python tools/business_work_hours_diff.py
    uv run python tools/business_work_hours_diff.py --selftest

The oracle is `tools/fixtures/business_work_hours_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair of
`BusinessWorkHours` plus the private nested `WorkHoursInterval` pair:

  * a `uint32` flag word with **zero** declared bits: `store` always writes 0,
    `parse` rejects any set bit at offset 4 (`END_PARSE_FLAGS` with
    `bit_offset_parse == 0`);
  * `vector<WorkHoursInterval>` — an `int32` count, each interval two `int32`,
    and the reader compares the count against the remaining **byte** count, not
    against `count * 8`;
  * the `time_zone_id` TL string (`< 254` one-byte length, `fe` + 3 bytes,
    `ff` + 7 bytes, padded to a multiple of 4);
  * no sanitizing on this path: `sanitize_work_hours` and
    `combine_work_hour_intervals` only run in the constructors, so negative,
    out-of-order and overlapping intervals round-trip unchanged.

Criteria:

  (a) narration line by line over one fixed case: four `sti` shapes (zero,
      a real day, negatives, the `int32` extremes), five `st` shapes (empty,
      one interval, a real schedule, negatives, out-of-order and overlapping)
      and seventeen `p` shapes (round-trips, a set flag bit, a missing count, a
      missing time zone, a truncated interval, the `0x7fffffff`/`0x80000000`
      counts, a count that outruns the bytes, the `fe`/`ff` length forms,
      trailing bytes and a truncated flag word);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — an `sti` is always 8 bytes, the `st` count field agrees with the
      interval bytes and the trailing string, and `ok` iff `errpos == -1` while
      every restore writes the zero flag word.

Unmeasured (printed below): the object face (`is_empty`, `sanitize_work_hours`,
`combine_work_hour_intervals`, the `telegram_api`/`td_api` constructors and
`get_next_open_close_in`) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_work_hours_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_work_hours_probe.exe"
WORK = REPO / "work" / "business_work_hours"

WIRE = [
    "sti 0 0",
    "sti 90 1020",
    "sti -1 -2",
    "sti 2147483647 -2147483648",
    "st - 0",
    "st UTC 0",
    "st UTC 2 0 60 120 180",
    "st Europe/Moscow 1 -1 -2",
    "st - 2 600 100 0 0",
    "p 00000000",
    "p 01000000",
    "p 03000000",
    "p 0000000000000000",
    "p 000000000000000000000000",
    "p 00000000010000005a000000fc03000003555443",
    "p 00000000010000005a000000",
    "p 000000007fffffff",
    "p 0000000080000000",
    "p 0000000005000000" + "000000003c000000" * 4,
    "p 0000000000000000fe000100",
    "p 0000000000000000ff00000000",
    "p 000000000000000002686900",
    "p 000000000000000000000000" + "00",
    "p 000000",
    "p 02000000",
    "p 00000000000000000d4575726f70652f4d6f73636f770000",
    "p 020000000000000000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "sti len=8 bytes=0000000000000000"),
    ("wire", 1, "sti len=8 bytes=5a000000fc030000"),
    ("wire", 2, "sti len=8 bytes=fffffffffeffffff"),
    ("wire", 4, "st len=12 bytes=000000000000000000000000"),
    ("wire", 5, "st len=12 bytes=000000000000000003555443"),
    (
        "wire",
        6,
        "st len=28 bytes=0000000002000000000000003c00000078000000b400000003555443",
    ),
    (
        "wire",
        7,
        "st len=32 bytes=0000000001000000fffffffffeffffff0d4575726f70652f4d6f73636f770000",
    ),
    (
        "wire",
        8,
        "st len=28 bytes=00000000020000005802000064000000000000000000000000000000",
    ),
    ("wire", 9, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 12, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    (
        "wire",
        15,
        "p ok=0 errpos=12 left=0 restore=00000000010000005a0000000000000000000000",
    ),
    ("wire", 16, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    (
        "wire",
        18,
        "p ok=0 errpos=40 left=0 restore=0000000005000000000000003c000000000000003c000000"
        "000000003c000000000000003c000000000000000000000000000000",
    ),
    ("wire", 21, "p ok=1 errpos=-1 left=0 restore=000000000000000002686900"),
    ("wire", 23, "p ok=0 errpos=0 left=0 restore=000000000000000000000000"),
    ("wire", 24, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 25, "p ok=1 errpos=-1 left=0 restore=00000000000000000d4575726f70652f4d6f73636f770000"),
    ("wire", 26, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: is_empty, sanitize_work_hours, combine_work_hour_intervals, the "
    "telegram_api/td_api constructors and get_next_open_close_in need a live Td",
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


def string_size(prefix: int, length: int) -> int:
    """`tl_storers.h:47-88`: prefix + payload, padded to a multiple of 4."""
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

    # Prediction 1: an interval is two `int32`, so `sti` is always 8 bytes.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("sti "):
            continue
        if field(row, "len") != "8" or len(field(row, "bytes")) != 16:
            print(f"CHECK FAIL wire[{index}]: interval is not two int32 {row!r}")
            ok = False

    # Prediction 2: `st` really is flags + count + count*8 bytes + the trailing
    # string, so the count field, the buffer length and the string header agree.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("st "):
            continue
        data = bytes.fromhex(field(row, "bytes"))
        count = int.from_bytes(data[4:8], "little", signed=False)
        string_start = 8 + 8 * count
        if len(data) <= string_start:
            print(f"CHECK FAIL wire[{index}]: no time zone after {count} intervals {row!r}")
            ok = False
            continue
        prefix = data[string_start]
        if prefix < 254:
            length = prefix
        elif prefix == 254:
            length = data[string_start + 1] | (data[string_start + 2] << 8) | (data[string_start + 3] << 16)
        else:
            length = int.from_bytes(data[string_start + 1 : string_start + 8], "little")
        if string_start + string_size(prefix, length) != len(data):
            print(f"CHECK FAIL wire[{index}]: count/string disagree with the length {row!r}")
            ok = False

    # Prediction 3: `ok` is exactly `errpos == -1`, every restore starts with the
    # zero flag word, and a clean parse consumes every byte.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if not field(row, "restore").startswith("00000000"):
            print(f"CHECK FAIL wire[{index}]: restore has a non-zero flag word {row!r}")
            ok = False
        if field(row, "ok") == "1" and field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: a clean parse left bytes behind {row!r}")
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
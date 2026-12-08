"""Judge `td/telegram/GroupCallMessageLimit.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/group_call_message_limit_diff.py
    uv run python tools/group_call_message_limit_diff.py --selftest

The oracle is `tools/fixtures/group_call_message_limit_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock; the fixtures are wire JSON objects
built by the probe from a compact spec). The face is the whole file:

  * `GroupCallMessageLimit(JSONValue&&)` -- a non-object is rejected with a log
    and leaves all seven fields at zero; inside an object the seven known keys
    are read in member order, so a duplicate key lets the LAST one win. The
    wire key for `max_text_length_` is `text_length_max`, and the key
    `max_text_length` is silently ignored;
  * `stars` goes string -> `to_integer<int64>` (stream semantics) or number ->
    `static_cast<int64>` (the `cvttsd2si` INT64_MIN sentinel for NaN/inf/2^63),
    then through `StarManager::get_star_count` (negative -> 0, clamp at 2^51);
  * the three int fields are `static_cast<int32>` of the number (INT32_MIN
    sentinel outside the range); the three colors are a string through
    `hex_to_integer_safe<uint32>`, with a bad hex or a value above 0xFFFFFF
    becoming 0;
  * `basic()` is text 30 and colors 9788635/9788635/4786075, the rest zero;
  * `is_valid()` is `stars >= 0 && pin >= 0 && text > 0 && emoji >= 0` and all
    three colors in `[0, 0xFFFFFF]` (the constructor can never leave a
    negative star count, so the first clause is dead for this path);
  * `operator==` compares the seven fields, `operator<` compares ONLY the star
    count and is reversed (`lhs.star_count_ > rhs.star_count_`);
  * `GroupCallMessageLimits(JSONValue&&)` -- a non-array (null included)
    returns with an EMPTY vector; an array keeps the valid entries that are
    strictly decreasing in star count (the earlier duplicate wins) and then
    appends `basic()` unless the last entry already has star 0;
  * `get_level(star)` returns `size - index - 1` of the first level with
    `star >= min`; a miss is `UNREACHABLE` (an abort pair here).

Criteria:

  (a) narration line by line over nine fixed cases, including the five
      non-object constructor arms, the wrong-key arm, duplicate keys, the
      `cvttsd2si` sentinels for int32/int64, the 2^51 clamp, NaN/inf, hex
      overflow, the ordering/invalid/basic-append rules and a stateful level
      probe;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) four abort pairs (`--check`): a null limit pointer, `get_level(-1)` on
      `basic()`, `get_level(0)` on a default (empty) limits object and on one
      built from a null array;
  (d) `--selftest`: hand-computed cells for the seven field values and the
      validity flag, plus three derived mutual predictions over every row --
      the printed `valid` flag equals the documented predicate recomputed from
      the printed fields, every levels list is strictly decreasing and ends at
      star 0, and every `lvl n=` answer equals the index rule applied to the
      printed levels above it.

Unmeasured (printed below): `store`/`parse` (off-lane TL round trips) and the
`LOG(ERROR)` stderr text.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/group_call_message_limit_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/group_call_message_limit_probe.exe"
WORK = REPO / "work" / "group_call_message_limit"

LEVEL_ID = "994685918"
UPDATE_ID = "-882998951"

INT32_MIN = -2147483648
INT64_MIN = -9223372036854775808
STAR_MAX = 1 << 51

CASES = [
    (
        "lim",
        [
            # The five non-object arms: all zeros, invalid.
            "lim null",
            "lim true",
            "lim string",
            "lim number",
            "lim array",
            # Every key at once; color2 and color_bg are rejected.
            "lim stars:s:123 pin_period:n:5.9 text_length_max:n:30 emoji_max:n:2 "
            "color1:s:FFAA00 color2:s:zz color_bg:s:1000000",
            # A duplicate key: the last one wins (5 then 7).
            "lim stars:n:5 stars:n:7",
            # The field is `text_length_max`; the key `max_text_length` is ignored.
            "lim max_text_length:n:30",
            # A string where an int is expected takes the type-miss arm.
            "lim text_length_max:s:30",
            # Negative stars are clamped to 0 by get_star_count.
            "lim stars:n:-3",
            # 2^53 is a plain number; the clamp stops at 2^51.
            "lim stars:n:9007199254740992",
            # The string arm runs to_integer<int64> first.
            "lim stars:s:-5",
            "lim stars:s:12abc",
            "lim stars:s:9223372036854775807",
            # The number arm is cvttsd2si: 2^63-like values hit INT64_MIN.
            "lim stars:n:9223372036854775807",
            "lim stars:n:inf",
            "lim stars:n:-inf",
            "lim stars:n:nan",
            # Hex colors: ffffff fits, 1000000 is above 0xFFFFFF, -1 is not hex.
            "lim color1:s:ffffff color2:s:0 color_bg:s:-1",
            "lim color1:s:1000000",
            "lim color1:s:FFFFF",
            "lim color1:s:abcdef",
            # A bool for a color takes the string type-miss arm.
            "lim color1:b:1",
            # cvttsd2si truncates toward zero.
            "lim emoji_max:n:2.9",
            # Out-of-range ints take the INT32_MIN sentinel.
            "lim pin_period:n:-1 text_length_max:n:1",
            "lim pin_period:n:2147483648",
            "lim text_length_max:n:4294967296",
            # The one valid limit: every predicate clause satisfied.
            "lim text_length_max:n:30 color1:s:ff0000 color2:s:00ff00 color_bg:s:0000ff "
            "stars:n:5 pin_period:n:60 emoji_max:n:3",
        ],
    ),
    ("basic", ["basic"]),
    (
        "cmp",
        [
            # 100 < 50 because operator< is reversed on the star count.
            "cmp stars:n:100 ;; stars:n:50",
            "cmp stars:n:50 ;; stars:n:100",
            # Same star count, different pin: neither less, not equal either.
            "cmp stars:n:5 pin_period:n:1 ;; stars:n:5 pin_period:n:2",
            "cmp stars:n:5 pin_period:n:1 ;; stars:n:5 pin_period:n:1",
            # The int fields participate in == but never in <.
            "cmp text_length_max:n:30 ;; text_length_max:n:29",
            # A negative star is clamped to 0 in both sides.
            "cmp stars:n:-1 ;; stars:n:5",
        ],
    ),
    (
        "limits_shape",
        [
            # Non-array arms return empty, before the basic() append.
            "limits null",
            "limits true",
            "limits number",
            "limits string",
            "limits object",
            # An empty array does append basic().
            "limits array",
        ],
    ),
    (
        "limits_order",
        [
            # 100 then 10 then the appended basic: three levels.
            "limits stars:n:100+text_length_max:n:30,stars:n:10+text_length_max:n:20",
            # Out of order: the 100 after the 10 is dropped.
            "limits stars:n:10+text_length_max:n:30,stars:n:100+text_length_max:n:30",
            # Equal star counts are not strictly decreasing: the second is dropped.
            "limits stars:n:10+text_length_max:n:30,stars:n:10+text_length_max:n:20",
            # An explicit star 0 is the last level, so no basic is appended.
            "limits stars:n:10+text_length_max:n:30,stars:n:0+text_length_max:n:30",
            "limits stars:n:0+text_length_max:n:5",
            # A duplicate key inside one element: the last one wins again.
            "limits stars:n:5+stars:n:7+text_length_max:n:30",
        ],
    ),
    (
        "limits_invalid",
        [
            # A negative pin makes the entry invalid: dropped, then 10, then basic.
            "limits pin_period:n:-1,stars:n:10+text_length_max:n:30",
            # Non-object elements are invalid: only the final object survives.
            "limits -,!,?,#,stars:n:10+text_length_max:n:30",
            # A color above 0xFFFFFF makes the entry invalid: only basic remains.
            "limits color1:s:1000000+text_length_max:n:30",
            # A clamped negative star is a valid 0 and the whole list.
            "limits stars:n:-1+text_length_max:n:30",
        ],
    ),
    (
        "level",
        [
            "limits stars:n:100+text_length_max:n:30,stars:n:10+text_length_max:n:20",
            "lvl 100",
            "lvl 99",
            "lvl 11",
            "lvl 10",
            "lvl 9",
            "lvl 0",
            "lvl 9223372036854775807",
            "lvln 100",
            "limits stars:n:10+text_length_max:n:30",
            "lvl 0",
            "lvl 10",
        ],
    ),
    (
        "skips",
        ["# comment", "", "   # indented comment", "lim text_length_max:n:30", "", "basic"],
    ),
]

CHECK_CASES = ["null_limit", "lvl_negative", "lvl_empty", "lvl_null"]

# Hand-computed cells: (case, 0-based line index, expected text). Values are
# derived from the .cpp's own conversions, not copied from a run: the 2^51
# clamp (2^53 and INT64_MAX both stop at 2251799813685248), the two cvttsd2si
# sentinels, to_integer's prefix rule (`12abc` -> 12), the reversed `<`, and
# the basic/append rule.
SELFTEST_CELLS = [
    ("lim", 0, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 1, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 5, f"lim valid=1 obj={LEVEL_ID} min=123 pin=5 text=30 emoji=2 c1=16755200 c2=0 cb=0"),
    ("lim", 6, f"lim valid=0 obj={LEVEL_ID} min=7 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 7, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 8, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 9, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 10, f"lim valid=0 obj={LEVEL_ID} min={STAR_MAX} pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 11, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 12, f"lim valid=0 obj={LEVEL_ID} min=12 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 13, f"lim valid=0 obj={LEVEL_ID} min={STAR_MAX} pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 14, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 15, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 16, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 17, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    (
        "lim",
        18,
        f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=16777215 c2=0 cb=0",
    ),
    ("lim", 19, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    (
        "lim",
        20,
        f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=1048575 c2=0 cb=0",
    ),
    (
        "lim",
        21,
        f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=11259375 c2=0 cb=0",
    ),
    ("lim", 22, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=0 c1=0 c2=0 cb=0"),
    ("lim", 23, f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text=0 emoji=2 c1=0 c2=0 cb=0"),
    (
        "lim",
        24,
        f"lim valid=0 obj={LEVEL_ID} min=0 pin=-1 text=1 emoji=0 c1=0 c2=0 cb=0",
    ),
    (
        "lim",
        25,
        f"lim valid=0 obj={LEVEL_ID} min=0 pin={INT32_MIN} text=0 emoji=0 c1=0 c2=0 cb=0",
    ),
    (
        "lim",
        26,
        f"lim valid=0 obj={LEVEL_ID} min=0 pin=0 text={INT32_MIN} emoji=0 c1=0 c2=0 cb=0",
    ),
    (
        "lim",
        27,
        f"lim valid=1 obj={LEVEL_ID} min=5 pin=60 text=30 emoji=3 c1=16711680 c2=65280 cb=255",
    ),
    ("basic", 0, f"basic valid=1 obj={LEVEL_ID} min=0 pin=0 text=30 emoji=0 c1=9788635 c2=9788635 cb=4786075"),
    ("cmp", 0, "cmp eq=0 lt=1 gt=0"),
    ("cmp", 1, "cmp eq=0 lt=0 gt=1"),
    ("cmp", 2, "cmp eq=0 lt=0 gt=0"),
    ("cmp", 3, "cmp eq=1 lt=0 gt=0"),
    ("cmp", 5, "cmp eq=0 lt=0 gt=1"),
    ("limits_shape", 0, f"limits obj={UPDATE_ID} n=0"),
    ("limits_shape", 5, f"limits obj={UPDATE_ID} n=1"),
    (
        "limits_shape",
        6,
        f"lvl i=0 min=0 pin=0 text=30 emoji=0 c1=9788635 c2=9788635 cb=4786075",
    ),
    ("limits_order", 0, f"limits obj={UPDATE_ID} n=3"),
    ("limits_order", 3, f"lvl i=2 min=0 pin=0 text=30 emoji=0 c1=9788635 c2=9788635 cb=4786075"),
    ("limits_order", 8, f"lvl i=0 min=10 pin=0 text=30 emoji=0 c1=0 c2=0 cb=0"),
    ("limits_order", 15, f"limits obj={UPDATE_ID} n=2"),
    ("level", 0, f"limits obj={UPDATE_ID} n=3"),
    ("level", 1, f"lvl i=0 min=100 pin=0 text=30 emoji=0 c1=0 c2=0 cb=0"),
    ("level", 2, f"lvl i=1 min=10 pin=0 text=20 emoji=0 c1=0 c2=0 cb=0"),
    ("level", 5, "lvl n=99 value=1"),
    ("level", 7, "lvl n=10 value=1"),
    ("level", 8, "lvl n=9 value=0"),
    ("level", 10, "lvl n=9223372036854775807 value=2"),
    ("level", 11, "lvln n=100 value=2"),
    ("skips", 0, f"lim valid=1 obj={LEVEL_ID} min=0 pin=0 text=30 emoji=0 c1=0 c2=0 cb=0"),
    ("skips", 1, f"basic valid=1 obj={LEVEL_ID} min=0 pin=0 text=30 emoji=0 c1=9788635 c2=9788635 cb=4786075"),
]

EXPECTED_ROWS = {
    "lim": 28,
    "basic": 1,
    "cmp": 6,
    "limits_shape": 7,
    "limits_order": 18,
    "limits_invalid": 10,
    "level": 17,
    "skips": 2,
}

# Three derived predictions over every row, not single cells:
#   * the printed validity flag equals the documented predicate recomputed
#     from the printed seven fields;
#   * every levels list is strictly decreasing and its last star count is 0;
#   * every `lvl n=` answer equals `size - first index whose min <= n - 1`.
DERIVED_CELLS = 3

UNMEASURED = [
    "store_parse: the TL storer/parser templates on both structs are off-lane; "
    "no command drives them and the seven fields are the whole state",
    "stderr: the LOG(ERROR) text for rejected members/levels is not judged",
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
    if sys.platform != "win32":
        return
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)


def run(exe: Path, script: Path, env: dict):
    proc = subprocess.run(
        [str(exe), str(script)],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def run_check(exe: Path, case: str, env: dict):
    proc = subprocess.run([str(exe), "--check", case], capture_output=True, text=True, env=env)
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


def level_row_fields(line: str) -> dict[str, int]:
    """The seven values of a `lim`/`basic`/`lvl i=` row."""
    return {
        "min": int(line.split(" min=")[1].split(" ")[0]),
        "pin": int(line.split(" pin=")[1].split(" ")[0]),
        "text": int(line.split(" text=")[1].split(" ")[0]),
        "emoji": int(line.split(" emoji=")[1].split(" ")[0]),
        "c1": int(line.split(" c1=")[1].split(" ")[0]),
        "c2": int(line.split(" c2=")[1].split(" ")[0]),
        "cb": int(line.split(" cb=")[1].split(" ")[0]),
    }


def predicate_valid(fields: dict[str, int]) -> bool:
    return (
        fields["min"] >= 0
        and fields["pin"] >= 0
        and fields["text"] > 0
        and fields["emoji"] >= 0
        and all(0 <= fields[key] <= 0xFFFFFF for key in ("c1", "c2", "cb"))
    )


def check_abort_pair(args, env) -> bool:
    ok = True
    for case in CHECK_CASES:
        cpp_rc, cpp_out, _ = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, _ = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {case}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            ok = False
            continue
        if cpp_out != rs_out:
            print(f"DIFF check {case} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            ok = False
            continue
        print(f"  check {case}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc})")
    return ok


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

    # Prediction 1: the validity flag is the documented predicate over the
    # printed fields, on every lim/basic row.
    for name in ("lim", "basic"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            fields = level_row_fields(row)
            if field(row, "valid") != ("1" if predicate_valid(fields) else "0"):
                print(f"CHECK FAIL {name}[{index}]: valid disagrees with the predicate {row!r}")
                ok = False

    # Prediction 2 and 3: walk the level case. Each `limits n=` opens a list;
    # `lvl i=` rows extend it; `lvl n=` rows are answered from it.
    levels: list[int] = []
    for index, row in enumerate(cpp_lines.get("level", [])):
        if row.startswith("limits "):
            levels = []
        elif row.startswith("lvl i="):
            levels.append(int(row.split(" min=")[1].split(" ")[0]))
        elif row.startswith("lvl n=") or row.startswith("lvln n="):
            n = int(row.split(" n=")[1].split(" ")[0])
            expected = next(
                (len(levels) - i - 1 for i, min_star in enumerate(levels) if n >= min_star),
                None,
            )
            if expected is None:
                print(f"CHECK FAIL level[{index}]: no level matches n={n} {row!r}")
                ok = False
            elif field(row, "value") != str(expected):
                print(f"CHECK FAIL level[{index}]: value is not the index rule {row!r}")
                ok = False

    for name in ("limits_shape", "limits_order", "limits_invalid", "level"):
        mins: list[int] = []
        for row in cpp_lines.get(name, []):
            if row.startswith("limits "):
                if mins:
                    for left, right in zip(mins, mins[1:]):
                        if not left > right:
                            print(f"CHECK FAIL {name}: levels are not strictly decreasing {mins}")
                            ok = False
                    if mins[-1] != 0:
                        print(f"CHECK FAIL {name}: the last level is not star 0 {mins}")
                        ok = False
                mins = []
            elif row.startswith("lvl i="):
                mins.append(int(row.split(" min=")[1].split(" ")[0]))
        if mins:
            for left, right in zip(mins, mins[1:]):
                if not left > right:
                    print(f"CHECK FAIL {name}: levels are not strictly decreasing {mins}")
                    ok = False
            if mins[-1] != 0:
                print(f"CHECK FAIL {name}: the last level is not star 0 {mins}")
                ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def main() -> int:
    disable_error_dialogs()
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

    if not check_abort_pair(args, env):
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(
        f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} "
        f"elapsed={elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
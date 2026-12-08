"""Judge `td/telegram/StarGiftBackground.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/star_gift_background_diff.py
    uv run python tools/star_gift_background_diff.py --selftest

The oracle is `tools/fixtures/star_gift_background_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is the struct
`td::StarGiftBackground`, whose constructor copies the three `int32` colors of
`telegram_api::starGiftBackground` with **no validation at all**, plus
`get_gift_background_object()`, `operator==`/`operator!=` and `operator<<`:

  * no clamping and no range check, so `-1`, `INT32_MIN`/`INT32_MAX` and
    values above `0xFFFFFF` survive the copy, the print and the object;
  * `operator<<` is decimal `GiftBackground[<center>/<edge>/<text>]`;
  * the td_api object is `giftBackground` (class id 269232091) with the same
    three values in the same order;
  * `operator==` compares exactly the three fields, `operator!=` negates it.

Criteria:

  (a) narration line by line: `sgb <c> <e> <t>` prints the three inputs back,
      the `operator<<` text and the td_api object's class id plus its three
      fields; `cmp` prints `eq`/`ne` for two backgrounds;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells for `0/0/0`, `-1/-1/-1`,
      `INT32_MIN/0/INT32_MAX`, `0xFFFFFF`/`0x1000000`/`-1` and `1/2/3`, the
      three `cmp` groups (identical, one field differs in every position plus
      the swapped pair, all three differ in both orders), and the comment/blank
      skip rows; plus three derived mutual predictions -- the echo equals the
      script's integers, the print string is exactly `GiftBackground[c/e/t]`
      in decimal (never hex, never clamped), and the object is the fixed class
      id with `oc/oe/ot == c/e/t`, while `eq` is exactly the script's
      all-three-equal and `ne = 1 - eq`;
  (d) no abort pair: the constructor, the object builder, `==` and `<<` have
      no `CHECK`/`UNREACHABLE` and the grammar has no aborting input, so
      `CHECK_CASES` is empty.

Not measurable through this script grammar (`unmeasured`, printed below):

  * the default constructor (`StarGiftBackground()` is three zeros and equal
    to an explicit `(0,0,0)`) -- the grammar only builds from explicit colors,
    so the field defaults are read from the header, never observed here;
  * `store`/`parse` (`StarGiftBackground.hpp`): an off-lane TL round trip that
    no command drives; the three fields are the only state, so the round trip
    carries no new behaviour beyond what `sgb` already judges.

The corpus is fixed: every row is a literal below, nothing is generated at run
time.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/star_gift_background_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_gift_background_probe.exe"
WORK = REPO / "work" / "star_gift_background"

GIFT_BACKGROUND_ID = "269232091"

CASES = [
    # The all-zero row: also the value of the default constructor.
    ("zeros", ["sgb 0 0 0"]),
    # Negative values are copied, printed and objectified as they are.
    ("negatives", ["sgb -1 -1 -1"]),
    # Both extremes at once: the print must not clamp on either side.
    ("extremes", ["sgb -2147483648 0 2147483647"]),
    # The RGB boundary: 0xFFFFFF fits, 0x1000000 is above it and survives.
    ("above_ff", ["sgb 16777215 16777216 -1"]),
    ("golden", ["sgb 1 2 3"]),
    # Identical trips, including the INT32 extremes.
    ("cmp_same", ["cmp 1 2 3 1 2 3", "cmp -2147483648 0 2147483647 -2147483648 0 2147483647"]),
    # One field differs -- center, edge, text in turn -- and a swapped pair, so
    # the comparison is symmetric and reads every position.
    (
        "cmp_one_differs",
        ["cmp 1 2 3 1 9 3", "cmp 1 2 3 4 2 3", "cmp 1 2 3 1 2 4", "cmp 4 2 3 1 2 3"],
    ),
    # All three differ, in both operand orders.
    ("cmp_all_differ", ["cmp 0 0 0 7 8 9", "cmp 7 8 9 0 0 0"]),
    # Comments and blank/whitespace-only lines are skipped without disturbing
    # the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "sgb 0 0 0", "", "sgb 1 2 3"]),
]

# Nothing aborts: three plain assignment copies, an object builder, a
# three-field comparison and a print.
CHECK_CASES = [
]

# Hand-computed cells: (case, 0-based line index, expected text). The three
# no-validation quirks are pinned: negatives survive (`negatives`), INT32_MIN
# survives (`extremes`), and `0x1000000` survives next to `0xFFFFFF`
# (`above_ff`). The `cmp` groups pin that every field position is compared and
# that the answer is symmetric.
SELFTEST_CELLS = [
    ("zeros", 0, "sgb c=0 e=0 t=0 print=GiftBackground[0/0/0] obj=269232091 oc=0 oe=0 ot=0"),
    ("negatives", 0, "sgb c=-1 e=-1 t=-1 print=GiftBackground[-1/-1/-1] obj=269232091 oc=-1 oe=-1 ot=-1"),
    (
        "extremes",
        0,
        "sgb c=-2147483648 e=0 t=2147483647 print=GiftBackground[-2147483648/0/2147483647] "
        "obj=269232091 oc=-2147483648 oe=0 ot=2147483647",
    ),
    (
        "above_ff",
        0,
        "sgb c=16777215 e=16777216 t=-1 print=GiftBackground[16777215/16777216/-1] "
        "obj=269232091 oc=16777215 oe=16777216 ot=-1",
    ),
    ("golden", 0, "sgb c=1 e=2 t=3 print=GiftBackground[1/2/3] obj=269232091 oc=1 oe=2 ot=3"),
    ("cmp_same", 0, "cmp eq=1 ne=0"),
    ("cmp_same", 1, "cmp eq=1 ne=0"),
    ("cmp_one_differs", 0, "cmp eq=0 ne=1"),
    ("cmp_one_differs", 1, "cmp eq=0 ne=1"),
    ("cmp_one_differs", 2, "cmp eq=0 ne=1"),
    ("cmp_one_differs", 3, "cmp eq=0 ne=1"),
    ("cmp_all_differ", 0, "cmp eq=0 ne=1"),
    ("cmp_all_differ", 1, "cmp eq=0 ne=1"),
    ("skips", 0, "sgb c=0 e=0 t=0 print=GiftBackground[0/0/0] obj=269232091 oc=0 oe=0 ot=0"),
    ("skips", 1, "sgb c=1 e=2 t=3 print=GiftBackground[1/2/3] obj=269232091 oc=1 oe=2 ot=3"),
]

DERIVED_CELLS = 3

EXPECTED_ROWS = {
    "zeros": 1,
    "negatives": 1,
    "extremes": 1,
    "above_ff": 1,
    "golden": 1,
    "cmp_same": 2,
    "cmp_one_differs": 4,
    "cmp_all_differ": 2,
    "skips": 2,
}

UNMEASURED = [
    "default_ctor: the grammar only builds from explicit colors, so "
    "`StarGiftBackground()` == (0,0,0) is not observed here",
    "store_parse: the tl_helpers round trip in StarGiftBackground.hpp is off-lane; "
    "no command drives it and the three fields are the whole state",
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


def commands_of(body) -> list[str]:
    """The body lines that reach the probe: no blanks, no comments."""
    return [line for line in body if line.strip() and not line.lstrip().startswith("#")]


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

    # Mutual predictions over every case: the row must be the script's own
    # integers run through an unvalidated copy.
    for name, body in CASES:
        lines = cpp_lines.get(name, [])
        commands = commands_of(body)
        if len(commands) != len(lines):
            print(f"CHECK FAIL {name}: {len(commands)} commands produced {len(lines)} rows")
            ok = False
            continue
        for index, (command, line) in enumerate(zip(commands, lines)):
            tokens = command.split()
            values = [int(token) for token in tokens[1:]]
            if tokens[0] == "sgb":
                center, edge, text = values
                if (field(line, "c"), field(line, "e"), field(line, "t")) != (
                    str(center),
                    str(edge),
                    str(text),
                ):
                    print(f"CHECK FAIL {name}[{index}]: the echo is not the input {line!r}")
                    ok = False
                # Prediction 1: the print is decimal `GiftBackground[c/e/t]`.
                if field(line, "print") != f"GiftBackground[{center}/{edge}/{text}]":
                    print(f"CHECK FAIL {name}[{index}]: print is not decimal GiftBackground[] {line!r}")
                    ok = False
                # Prediction 2: the object is giftBackground with the same
                # three values in the same order (no clamp anywhere).
                if (
                    field(line, "obj") != GIFT_BACKGROUND_ID
                    or (field(line, "oc"), field(line, "oe"), field(line, "ot"))
                    != (str(center), str(edge), str(text))
                ):
                    print(f"CHECK FAIL {name}[{index}]: object is not a transparent copy {line!r}")
                    ok = False
            elif tokens[0] == "cmp":
                lhs, rhs = values[:3], values[3:]
                equal = lhs == rhs
                # Prediction 3: eq is the all-three-equal of the script, and
                # ne is its negation.
                if field(line, "eq") != ("1" if equal else "0"):
                    print(f"CHECK FAIL {name}[{index}]: eq disagrees with {lhs} vs {rhs} {line!r}")
                    ok = False
                if field(line, "ne") != ("0" if equal else "1"):
                    print(f"CHECK FAIL {name}[{index}]: ne is not !eq {line!r}")
                    ok = False
            else:
                print(f"CHECK FAIL {name}[{index}]: unknown command {command!r}")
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
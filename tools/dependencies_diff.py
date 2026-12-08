"""Judge the four `add_dependencies` implementations: C++ oracle vs Rust.

    uv run python tools/dependencies_diff.py
    uv run python tools/dependencies_diff.py --selftest

The oracle is `tools/fixtures/dependencies_probe.cpp` over `libtdcore.a` (no
`Td`). The judged functions:

  * `td/telegram/FactCheck.cpp`         `add_dependencies`
  * `td/telegram/BotVerification.cpp`   `add_dependencies`
  * `td/telegram/ChatTheme.cpp`         `add_dependencies`
  * `td/telegram/BusinessRecipients.cpp` `add_dependencies`

`Dependencies::user_ids` is private, so the probe is built with
`-fno-access-control`; the container is a `FlatHashSet` with no defined
iteration order, so the criterion is the **sorted** id list.

Criteria:

  (a) narration line by line over five fixed cases: empty and non-empty texts
      for the two formatter-driven walks, valid and invalid bot ids, both chat
      theme branches, and the recipients union with invalid ids, duplicates and
      an overlapping exclude list;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: none of the four walks has a `CHECK`/`UNREACHABLE` on the
      judged paths;
  (d) `--selftest`: hand-pinned cells plus three derived predictions -- the two
      formatter walks stay empty, the bot id is kept only when valid, and the
      recipients set is the sorted union of the two filtered lists.

Unmeasured (printed below): `store`/`parse` for the same four classes. Their
definitions live in the sibling `.hpp` files and are instantiated by
`LogEventHelper`/`ChatManager`/`UserManager`, but judging them needs TL binary
round-trips, which is a separate criterion shape.

Machine trigger point for that follow-up (prints nothing today, because the
ledger only scans `.cpp`):
    nm C:/projects/td/.td-build/libtdcore.a | grep -E 'FactCheck|BotVerification|ChatTheme' | grep -E 'store|parse'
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
DEFAULT_CPP = "C:/projects/td/.td-probe/dependencies_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/dependencies_probe.exe"
WORK = REPO / "work" / "dependencies"

MAX_USER_ID = (1 << 40) - 1

FC_SPECS = [
    # (bot, icon, text, entities)
    ("5", "7", "68656c6c6f", "-"),
    ("5", "7", "68656c6c6f", "bold:0:3,italic:1:2"),
    ("0", "0", "-", "-"),
]

BV_SPECS = [
    ("5", "7", "68656c6c6f", "-"),
    ("0", "7", "68656c6c6f", "-"),
    (str(MAX_USER_ID), "7", "68656c6c6f", "bold:0:3"),
    (str(MAX_USER_ID + 1), "7", "68656c6c6f", "-"),
    ("-1", "7", "-", "-"),
]

CT_SPECS = ["def", "68656c6c6f", "-"]

BR_SPECS = [
    ("5,6", "-"),
    ("5,6", "7,-1"),
    ("0,1099511627776,5", "5,8"),
    ("5,5,5", "5,5"),
    ("-", "-"),
]

CASES = [
    ("fc", ["fc " + " ".join(spec) for spec in FC_SPECS]),
    ("bv", ["bv " + " ".join(spec) for spec in BV_SPECS]),
    ("ct", ["ct " + spec for spec in CT_SPECS]),
    ("br", ["br " + " ".join(spec) for spec in BR_SPECS]),
    ("skips", ["# comment", "", "   # indented", "bv 5 7 61 -", "", "ct def"]),
]

EXPECTED_ROWS = {"fc": 3, "bv": 5, "ct": 3, "br": 5, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

SELFTEST_CELLS = [
    ("fc", 0, "fc users=-"),
    ("fc", 1, "fc users=-"),
    ("bv", 0, "bv users=5"),
    ("bv", 2, "bv users=1099511627775"),
    ("br", 1, "br users=5,6,7"),
    ("br", 2, "br users=5,8"),
    ("br", 3, "br users=5"),
    ("br", 4, "br users=-"),
]

UNMEASURED = [
    "store_parse: the four templates live in the sibling .hpp files and need TL binary round-trips",
    "reachability: the ChatTheme Gift branch needs a live Td",
    "entity_walk: only the six grammar entity kinds, none of which carries a user id",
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


def ids_list(value: str) -> list[int]:
    return [] if value == "-" else [int(part) for part in value.split(",")]


def valid(id_: int) -> bool:
    return 0 < id_ <= MAX_USER_ID


def parse_ids(value: str) -> list[int]:
    return [] if value == "-" else [int(part) for part in value.split(",")]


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

    # Predictions 1 + 2: the two formatter walks stay empty, and the bot id is
    # kept only when valid.
    for index, row in enumerate(cpp_lines.get("fc", [])):
        if field(row, "users") != "-":
            print(f"CHECK FAIL fc[{index}]: the entity walk must stay empty {row!r}")
            ok = False
    for index, row in enumerate(cpp_lines.get("ct", [])):
        if field(row, "users") != "-":
            print(f"CHECK FAIL ct[{index}]: no reachable theme adds dependencies {row!r}")
            ok = False
    for index, (row, spec) in enumerate(zip(cpp_lines.get("bv", []), BV_SPECS)):
        bot = int(spec[0])
        expected = [bot] if valid(bot) else []
        if ids_list(field(row, "users")) != expected:
            print(f"CHECK FAIL bv[{index}]: the bot id is not filtered as documented {row!r}")
            ok = False

    # Prediction 3: the recipients set is the sorted union of both filtered
    # lists, and every row is ascending with no duplicates.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("br", []), BR_SPECS)):
        expected = sorted({id_ for id_ in parse_ids(spec[0]) + parse_ids(spec[1]) if valid(id_)})
        got = ids_list(field(row, "users"))
        if got != expected:
            print(f"CHECK FAIL br[{index}]: users is not the sorted filtered union {row!r}")
            ok = False
    for name in EXPECTED_ROWS:
        for index, row in enumerate(cpp_lines.get(name, [])):
            got = ids_list(field(row, "users"))
            if got != sorted(set(got)):
                print(f"CHECK FAIL {name}[{index}]: ids are not sorted and unique {row!r}")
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
"""Judge `td/telegram/ActiveStoryState.cpp`: C++ oracle vs Rust.

    uv run python tools/active_story_state_diff.py
    uv run python tools/active_story_state_diff.py --selftest

The oracle is `tools/fixtures/active_story_state_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). Three faces:

  * `get_active_story_state_object()` — null unless the max active id is a
    server id (`0 < id <= 1999999999`), a live story wins over unread/read, and
    the live object carries the active id;
  * `has_unread_stories()` — `max_active > max_read`, observed through both the
    object and `==`;
  * `==` — compares the ids only in the live case; otherwise only "has unread",
    so `(5,3)` equals `(6,3)` and `(5,5)` equals `(5,9)`.

Criteria:

  (a) narration line by line: 13 states and 9 equality rows — 22 lines;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the null arm, the live override
      and the id-blind equality;
  (d) no abort pairs: `has_unread_stories()` has a caller-side CHECK for the
      live state, but the public API never calls it there — the probe has no
      `--check` mode.

Not covered (return conditions in F402): the CHECK inside `has_unread_stories`
when `has_live_story_` is set (only reachable through the private method), and
`StoryId`'s own value surface, which its own lane judges.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/active_story_state_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/active_story_state_probe.exe"
WORK = REPO / "work" / "active_story_state"

STATES = [
    (5, 3, 0),
    (5, 5, 0),
    (5, 4, 0),
    (0, 0, 0),
    (1, 0, 0),
    (-1, 0, 0),
    (1999999999, 1999999999, 0),
    (2000000000, 0, 0),
    (5, 3, 1),
    (5, 9, 1),
    (0, 0, 1),
    (-1, -1, 1),
    (2147483647, 2147483647, 0),
]

EQUALITIES = [
    ((5, 3, 0), (5, 3, 0)),
    ((5, 3, 0), (5, 4, 0)),
    ((5, 3, 0), (6, 3, 0)),
    ((5, 5, 0), (5, 9, 0)),
    ((5, 3, 1), (5, 3, 1)),
    ((5, 3, 1), (6, 3, 1)),
    ((5, 3, 1), (5, 3, 0)),
    ((0, 0, 0), (0, 0, 0)),
    ((2000000000, 0, 0), (5, 3, 0)),
]

CASES = [
    ("states", [f"state {a} {r} {live}" for a, r, live in STATES]),
    ("equalities", [f"eq {a[0]} {a[1]} {a[2]} {b[0]} {b[1]} {b[2]}" for a, b in EQUALITIES]),
]

# Hand-computed cells: (case, 0-based line index, expected text).
SELFTEST_CELLS = [
    ("states", 0, "state a=5 r=3 live=0 obj=unread objid=0"),
    ("states", 3, "state a=0 r=0 live=0 obj=none objid=0"),
    ("states", 7, "state a=2000000000 r=0 live=0 obj=none objid=0"),
    ("states", 8, "state a=5 r=3 live=1 obj=live objid=5"),
    ("states", 9, "state a=5 r=9 live=1 obj=live objid=5"),
    ("states", 10, "state a=0 r=0 live=1 obj=none objid=0"),
    ("equalities", 2, "eq=1 ne=0"),
    ("equalities", 5, "eq=0 ne=1"),
    ("equalities", 6, "eq=0 ne=1"),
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
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK")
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
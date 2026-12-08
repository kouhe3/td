"""Judge `td/telegram/ForumTopicIcon.cpp`: C++ oracle vs Rust.

    uv run python tools/forum_topic_icon_diff.py
    uv run python tools/forum_topic_icon_diff.py --selftest

The oracle is `tools/fixtures/forum_topic_icon_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). One small class with three faces:

  * the constructor masks the color with `0xFFFFFF` (a negative color becomes
    16777215, `0x1000000` becomes 0) while the emoji id is stored unmasked;
  * `edit_custom_emoji_id` is the state transition: it returns whether the id
    actually changed, so calling it twice with the same value answers 1 then 0;
  * the print appends ` and custom emoji <n>` only when the id is not 0;
  * `==` compares both fields after masking.

Criteria:

  (a) narration line by line: 9 constructors, 6 edit sequences and 5 equality
      rows — 33 lines per run;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the mask, the idempotent edit
      and the print's two forms;
  (d) no abort pairs: the class has no `CHECK`/`UNREACHABLE` path.

Not covered (return conditions in F399): `store`/`parse` (templates over the
log-event storer, reached only through `Td`), and the default constructor's
`0x6FB9F0` color, which no command builds — the probe always goes through the
two-argument constructor.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/forum_topic_icon_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/forum_topic_icon_probe.exe"
WORK = REPO / "work" / "forum_topic_icon"

CONSTRUCTORS = [
    (0, 0),
    (-1, 0),
    (0x1000000, 0),
    (0x1234567, 0),
    (0x6FB9F0, 0),
    (0, 5368324170671202286),
    (-1, -5),
    (2147483647, 9223372036854775807),
    (0xFFFFFF, 1),
]

EDITS = [
    (0, 0, 5, 3),
    (0, 5, 5, 2),
    (0, 5, 6, 1),
    (5, 0, 0, 2),
    (-1, -5, -5, 1),
    (0x1234567, 7, 8, 4),
]

EQUALITIES = [
    ((0, 0), (0, 0)),
    ((0, 0), (1, 0)),
    ((0, 0), (0, 1)),
    ((0x1234567, 0), (0x234567, 0)),
    ((-1, 0), (0xFFFFFF, 0)),
]

CASES = [
    ("icons", [f"icon {color} {emoji}" for color, emoji in CONSTRUCTORS]),
    ("edits", [f"edit {color} {emoji} {new} {times}" for color, emoji, new, times in EDITS]),
    ("equalities", [f"eq {a[0]} {a[1]} {b[0]} {b[1]}" for a, b in EQUALITIES]),
]

# Hand-computed cells: (case, 0-based line index, expected text).
SELFTEST_CELLS = [
    ("icons", 0, "icon color=0 emoji=0 print=icon color 0"),
    ("icons", 1, "icon color=16777215 emoji=0 print=icon color 16777215"),
    ("icons", 2, "icon color=0 emoji=0 print=icon color 0"),
    ("icons", 3, "icon color=2311527 emoji=0 print=icon color 2311527"),
    ("icons", 6, "icon color=16777215 emoji=-5 print=icon color 16777215 and custom emoji -5"),
    ("edits", 0, "edit color=0 step0=1 step1=0 step2=0 final=5 print=icon color 0 and custom emoji 5"),
    ("edits", 3, "edit color=5 step0=0 step1=0 final=0 print=icon color 5"),
    ("equalities", 3, "eq=1 ne=0"),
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
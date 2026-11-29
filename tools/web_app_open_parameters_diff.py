"""Judge `td/telegram/WebAppOpenParameters.cpp`: C++ oracle vs Rust.

    uv run python tools/web_app_open_parameters_diff.py
    uv run python tools/web_app_open_parameters_diff.py --selftest

The oracle is `tools/fixtures/web_app_open_parameters_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). Three faces:

  * the constructor from `td_api::webAppOpenParameters` — a null object leaves
    compact/full-screen false and the name empty;
  * the three-way mode switch: `Compact` sets compact, `FullSize` sets neither,
    `FullScreen` sets full screen;
  * `clean_input_string` on the application name: invalid UTF-8 clears the whole
    string, bytes `0..=9` and `11..=32` become a space (a newline is kept),
    `\\r` is dropped, U+2028..U+202E and U+0333/U+033F/U+030A are dropped.

The name travels as hex, so every byte sequence is expressible.

Criteria:

  (a) narration line by line: 26 `params` rows (4 modes x 6 names, then the
      cleaning matrix) and one `null` row — 39 lines;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the mode matrix, the clearing
      of invalid UTF-8, and the control-character rewrite;
  (d) no abort pairs: no `CHECK`/`UNREACHABLE` is reachable (the mode switch's
      `UNREACHABLE` needs a class id outside the three).

Not covered (return conditions in F406): the truncation's **multi-byte straddle** —
when the cut falls inside a 2..4-byte character the C++ side pops the whole
character and then runs `replace_offending_characters`, which this lane does not
transcribe; and `get_input_theme_parameters`, which goes through `ThemeManager`.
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
DEFAULT_CPP = "C:/tmp/td-probe/web_app_open_parameters_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/web_app_open_parameters_probe.exe"
WORK = REPO / "work" / "web_app_open_parameters"

MODES = ["-", "compact", "fullsize", "fullscreen"]

# Hex-encoded names. `-` is the empty string.
NAMES = [
    "-",
    "616263",
    "e4bda0",
    "00",
    "ff",
    "c3",
    "e4bda0ff",
    "0a0d09",
    "7f",
    "1f",
    "61e2808b62",
    "61ccb362",
    "e280a8",
    "20",
    "0b0c",
    "7f00",
]

TRUNCATION_LENGTHS = [34994, 34995, 34996, 34997, 34998, 35010]

CASES = [
    ("modes", [f"params {mode} {name}" for mode in MODES for name in NAMES[:4] + ["ff", "0a0d09"]]),
    ("names", [f"params - {name}" for name in NAMES]),
    ("truncation", [f"params - {'61' * length}" for length in TRUNCATION_LENGTHS]),
    ("nulls", ["null"]),
]

# Hand-computed cells: (case, 0-based line index, expected text).
SELFTEST_CELLS = [
    ("modes", 0, "params mode=plain compact=0 full=0 name=-"),
    ("modes", 6, "params mode=compact compact=1 full=0 name=-"),
    ("modes", 12, "params mode=plain compact=0 full=0 name=-"),
    ("modes", 18, "params mode=fullscreen compact=0 full=1 name=-"),
    ("modes", 3, "params mode=plain compact=0 full=0 name=20"),
    ("names", 4, "params mode=plain compact=0 full=0 name=-"),
    ("names", 7, "params mode=plain compact=0 full=0 name=0a20"),
    ("names", 9, "params mode=plain compact=0 full=0 name=20"),
    ("truncation", 2, "params mode=plain compact=0 full=0 name=" + "61" * 34996),
    ("nulls", 0, "null mode=plain compact=0 full=0 name=-"),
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
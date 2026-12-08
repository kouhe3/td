"""Judge `td/telegram/TonAmount.cpp` and `MessageTtl.cpp`: C++ oracle vs Rust.

    uv run python tools/ton_amount_ttl_diff.py
    uv run python tools/ton_amount_ttl_diff.py --selftest

The oracle is `tools/fixtures/ton_amount_ttl_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). Two faces, both "clamp an out-of-range value on the way in":

  * `TonAmount::get_ton_count(amount, allow_negative)` — the bounds are
    `+-1<<51 = +-2251799813685248`, a **closed** interval; a negative amount that
    is not allowed collapses to 0 (with `LOG(ERROR)` on stderr); the
    `starsTonAmount` constructor leaves a null object at 0, and the print is
    `"<n> TON"`;
  * `MessageTtl(period, source)` — a negative period is zeroed **inside the
    constructor**, so `is_empty`, `get_message_auto_delete_time_object` and
    `get_input_ttl_period` all read 0 afterwards; the print is `MessageTtl[<n>]`.

Criteria:

  (a) narration line by line: 10 amounts x 2 `allow` values x 2 entry points,
      plus `tonnull`, three equality rows, six TTL periods and three TTL
      equality rows — 51 lines per run;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the closed bounds (`max` passes,
      `max + 1` clamps), the `-max` lower clamp, and the constructor zeroing;
  (d) no abort pairs: neither face has a `CHECK`/`UNREACHABLE` path — asserted by
      the probe having no `--check` mode at all.

Not covered (return conditions in F391): `store`/`parse` of both classes (they are
templates over the storer/parser families and only exercised through `TdDb`).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/ton_amount_ttl_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/ton_amount_ttl_probe.exe"
WORK = REPO / "work" / "ton_amount_ttl"

MAX_TON = 1 << 51
INT64_MAX = (1 << 63) - 1
INT64_MIN = -(1 << 63)

AMOUNTS = [0, 1, -1, MAX_TON, MAX_TON + 1, MAX_TON - 1, -MAX_TON, -MAX_TON - 1, INT64_MAX, INT64_MIN]
PERIODS = [0, 1, -1, 2147483647, -2147483648, 100]

CASES = [
    ("ton_count", [f"toncount {amount} {allow}" for amount in AMOUNTS for allow in (0, 1)]),
    ("ton_object", [f"tonobj {amount} {allow}" for amount in AMOUNTS for allow in (0, 1)]),
    ("ton_null", ["tonnull"]),
    ("ton_equal", ["toneq 5 5", "toneq 5 -5", "toneq 0 0"]),
    ("ttl", [f"ttl {period}" for period in PERIODS]),
    ("ttl_equal", ["ttleq 5 5", "ttleq -1 0", "ttleq 7 8"]),
]

# Hand-computed cells: (case, 0-based line index, expected text). The bound rows
# pin the closed interval, and the TTL rows pin the constructor zeroing.
SELFTEST_CELLS = [
    ("ton_count", 6, "toncount=2251799813685248 allow=0 count=2251799813685248"),
    ("ton_count", 8, "toncount=2251799813685249 allow=0 count=2251799813685248"),
    ("ton_count", 15, "toncount=-2251799813685249 allow=1 count=-2251799813685248"),
    ("ton_count", 4, "toncount=-1 allow=0 count=0"),
    ("ton_object", 5, "tonobj=-1 allow=1 value=-1 positive=0 print=-1 TON"),
    ("ton_object", 0, "tonobj=0 allow=0 value=0 positive=0 print=0 TON"),
    ("ton_null", 0, "tonnull value=0 positive=0 print=0 TON"),
    ("ton_equal", 1, "toneq=5,-5 eq=0 ne=1"),
    ("ttl", 2, "ttl=-1 empty=1 obj=0 input=0 print=MessageTtl[0]"),
    ("ttl", 3, "ttl=2147483647 empty=0 obj=2147483647 input=2147483647 print=MessageTtl[2147483647]"),
    ("ttl", 4, "ttl=-2147483648 empty=1 obj=0 input=0 print=MessageTtl[0]"),
    ("ttl_equal", 1, "ttleq=-1,0 eq=1"),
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
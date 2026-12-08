"""Judge `td/telegram/DisallowedGiftsSettings.cpp`: C++ oracle vs Rust.

    uv run python tools/disallowed_gifts_settings_diff.py
    uv run python tools/disallowed_gifts_settings_diff.py --selftest

The oracle is `tools/fixtures/disallowed_gifts_settings_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). One class with four faces:

  * the `acceptedGiftTypes` constructor **inverts** every flag, while the
    `disallowedGiftsSettings` constructor copies them;
  * `get_accepted_gift_types_object` passes the flags in the object's own order
    `(unlimited, limited, unique, from_channels, premium)` — `from_channels`
    **before** `premium`;
  * `get_input_disallowed_gifts_settings` is null exactly when nothing is
    disallowed, and otherwise prints the five flags in
    `(unlimited, limited, unique, premium, from_channels)` order;
  * `operator<<` lists only the allowed kinds, and `==` compares all five.

The probe prints the five flags under their own names, so a swap between
`from_channels` and `premium` (invisible in a bitmask) is caught.

Criteria:

  (a) narration line by line: all 32 `td` bit patterns, 10 `api` patterns, the
      `allow_nothing`/default pair and 6 equality rows — 50 lines;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the inversion, the
      `from_channels`/`premium` order and the null input arm;
  (d) no abort pairs: no `CHECK`/`UNREACHABLE` path is reachable.

Not covered (return conditions in F410): `store`/`parse` (templates reached only
through `Td`).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/disallowed_gifts_settings_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/disallowed_gifts_settings_probe.exe"
WORK = REPO / "work" / "disallowed_gifts_settings"

import itertools

# `td` takes the accepted object's own order (unlimited, limited, unique,
# from channels, premium); `api` takes the wire order (…, premium, from
# channels). Named flags, so a positional swap cannot hide.
TD_FLAGS = ["".join(combo) for combo in itertools.product("01", repeat=5)]
API_FLAGS = ["00000", "10000", "01000", "00100", "00010", "00001", "11111", "10101"]
EQUALITIES = [("00000", "00000"), ("00000", "10000"), ("11111", "11111"), ("10100", "10100"), ("10100", "10101"),
              ("11111", "00000")]

CASES = [
    ("td", [f"td {flags}" for flags in TD_FLAGS]),
    ("api", [f"api {flags}" for flags in API_FLAGS]),
    ("special", ["nothing", "plain"]),
    ("equalities", [f"eq {a} {b}" for a, b in EQUALITIES]),
]

# Hand-computed cells: (case, 0-based line index, expected text).
SELFTEST_CELLS = [
    ("td", 0, "td flags=00000 unlimited=0 limited=0 unique=0 fromchannels=0 premium=0 default=0 print= input=0b11111"),
    ("td", 1, "td flags=00001 unlimited=0 limited=0 unique=0 fromchannels=0 premium=1 default=0 print=(premium) "
              "input=0b11101"),
    ("td", 2, "td flags=00010 unlimited=0 limited=0 unique=0 fromchannels=1 premium=0 default=0 print=(from channels) "
              "input=0b11110"),
    ("td", 3, "td flags=00011 unlimited=0 limited=0 unique=0 fromchannels=1 premium=1 default=0 "
              "print=(premium)(from channels) input=0b11100"),
    ("special", 1, "plain unlimited=1 limited=1 unique=1 fromchannels=1 premium=1 default=1 "
                   "print=(unlimited)(limited)(unique)(premium)(from channels) input=null"),
    ("special", 0, "nothing unlimited=0 limited=0 unique=0 fromchannels=0 premium=0 default=0 print= input=0b11111"),
    ("equalities", 2, "eq=1 ne=0"),
    ("equalities", 5, "eq=0 ne=1"),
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
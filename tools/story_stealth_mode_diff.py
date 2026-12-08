"""Judge `td::StoryStealthMode`: C++ oracle vs Rust.

    uv run python tools/story_stealth_mode_diff.py
    uv run python tools/story_stealth_mode_diff.py --selftest
    uv run python tools/story_stealth_mode_diff.py --dump

The oracle is `tools/fixtures/story_stealth_mode_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`StoryStealthMode.hpp:14-47`) plus the pure `get_update_date`:

  * a `uint32` flag word with two **derived** bits
    (`has_active_until_date = active_until_date != 0`,
    `has_cooldown_until_date = cooldown_until_date != 0`; parse refuses a
    nonzero higher bit but keeps reading), then the two `int32` dates in that
    order, each only when its bit is set;
  * the default object is 4 zero bytes and `store` is version-independent;
  * `get_update_date()` is the minimum of the two positive dates, the other
    positive one, or 0 — non-positive dates are skipped;
  * `update()` needs `G()->unix_time()` and is not driven.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (default,
      each date alone, both, two negatives, the int32 extremes) and eleven `p`
      shapes (canonical round-trips, an unknown flag bit, truncations at each
      date, a zero date behind a set flag, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore equals the model of its printed dates, and every `gd`
      row equals the Python `get_update_date` model.

Unmeasured (printed below): `update()`, the `telegram_api` constructor,
`get_update_story_stealth_mode_object` and the printers; `is_empty` is trivial.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/story_stealth_mode_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/story_stealth_mode_probe.exe"
WORK = REPO / "work" / "story_stealth_mode"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def mode_wire(active: int, cooldown: int) -> bytes:
    flags = (1 if active else 0) | (2 if cooldown else 0)
    data = le32(flags)
    if active:
        data += le32(active)
    if cooldown:
        data += le32(cooldown)
    return data


def update_date(active: int, cooldown: int) -> int:
    if active > 0:
        if cooldown > 0:
            return min(active, cooldown)
        return active
    if cooldown > 0:
        return cooldown
    return 0


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0",  # default object
    "st 100 0",  # active only
    "st 0 200",  # cooldown only
    "st 100 200",  # both
    "st -5 -7",  # negatives are still nonzero on the wire
    f"st {I32_MAX} {I32_MIN}",  # int32 extremes
]

# Raw wires the probe parses.
P_WIRES = [
    le32(0),  # default: 4 bytes
    le32(1) + le32(100),  # active only
    le32(2) + le32(200),  # cooldown only
    le32(3) + le32(100) + le32(200),  # both, active first
    le32(4),  # unknown flag bit2 -> errpos 4
    le32(1),  # flag set, date missing -> errpos 8
    le32(3) + le32(100),  # active present, cooldown missing -> errpos 12
    le32(0) + le32(0),  # trailing -> errpos 4
    b"",  # empty
    le32(3),  # both flags, no dates -> errpos 8
    le32(1) + le32(0),  # flag set with a zero date -> re-stores the zero flag
]

# gd (get_update_date) cases.
GD_SPECS = [
    "gd 0 0",
    "gd 100 200",
    "gd 200 100",
    "gd -5 -7",
    "gd -5 100",
    "gd 100 -7",
    f"gd {I32_MAX} {I32_MAX}",
]

WIRE = (
    ["# st"]
    + ST_SPECS
    + ["# p"]
    + [f"p {hexs(data)}" for data in P_WIRES]
    + ["# gd"]
    + GD_SPECS
)

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    ("wire", 1, "st len=8 bytes=0100000064000000"),
    ("wire", 2, "st len=8 bytes=02000000c8000000"),
    ("wire", 3, "st len=12 bytes=0300000064000000c8000000"),
    ("wire", 4, "st len=12 bytes=03000000fbfffffff9ffffff"),
    ("wire", 5, "st len=12 bytes=03000000ffffff7f00000080"),
    ("wire", 6, "p ok=1 errpos=-1 left=0 active=0 cooldown=0 restore=00000000"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 active=100 cooldown=0 restore=0100000064000000"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 active=100 cooldown=200 restore=0300000064000000c8000000"),
    ("wire", 10, "p ok=0 errpos=4 left=0 active=0 cooldown=0 restore=00000000"),
    ("wire", 11, "p ok=0 errpos=4 left=0 active=0 cooldown=0 restore=00000000"),
    ("wire", 12, "p ok=0 errpos=8 left=0 active=100 cooldown=0 restore=0100000064000000"),
    ("wire", 13, "p ok=0 errpos=4 left=0 active=0 cooldown=0 restore=00000000"),
    ("wire", 14, "p ok=0 errpos=0 left=0 active=0 cooldown=0 restore=00000000"),
    ("wire", 16, "p ok=1 errpos=-1 left=0 active=0 cooldown=0 restore=00000000"),
    ("wire", 17, "gd date=0"),
    ("wire", 18, "gd date=100"),
    ("wire", 20, "gd date=0"),
    ("wire", 21, "gd date=100"),
    ("wire", 23, "gd date=2147483647"),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "update(), the telegram_api constructor, get_update_story_stealth_mode_object "
    "and the printers need G() or generated API objects",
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

    rows = cpp_lines.get("wire", [])

    # Prediction 1: each `st` byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        expected = hexs(mode_wire(int(tokens[1]), int(tokens[2])))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 4 zero bytes.
    if rows[0] != "st len=4 bytes=" + "00" * 4:
        print(f"CHECK FAIL wire[0]: default object is not 4 zero bytes {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Predictions 4 and 5: every restore equals the model of its printed dates,
    # and every gd row equals the Python get_update_date model.
    for index, row in enumerate(rows):
        if row.startswith("p "):
            active = int(field(row, "active"))
            cooldown = int(field(row, "cooldown"))
            if field(row, "restore") != hexs(mode_wire(active, cooldown)):
                print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
                ok = False
        elif row.startswith("gd "):
            gd_index = index - (len(ST_SPECS) + len(P_WIRES))
            spec = GD_SPECS[gd_index].split(" ")
            expected = update_date(int(spec[1]), int(spec[2]))
            if field(row, "date") != str(expected):
                print(f"CHECK FAIL wire[{index}]: get_update_date disagrees {row!r} != {expected}")
                ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def dump(cpp_lines: dict[str, list[str]]) -> None:
    for index, row in enumerate(cpp_lines.get("wire", [])):
        print(f"[{index}] {row}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--dump", action="store_true")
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
        if args.dump:
            dump(cpp_lines)
            return 0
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
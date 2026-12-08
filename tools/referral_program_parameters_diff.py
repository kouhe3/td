"""Judge `td::ReferralProgramParameters`: C++ oracle vs Rust.

    uv run python tools/referral_program_parameters_diff.py
    uv run python tools/referral_program_parameters_diff.py --selftest
    uv run python tools/referral_program_parameters_diff.py --dump

The oracle is `tools/fixtures/referral_program_parameters_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`ReferralProgramParameters.hpp:14-36`):

  * a `uint32` flag word with one **derived** bit
    (`has_month_count = month_count != 0`; parse refuses a nonzero higher bit
    but keeps reading), then `commission` (`int32`), then `month_count`
    (`int32`) only when the flag is set;
  * `store` does **not** validate: any `int32` pair is writable;
  * `parse` validates afterwards and calls `set_error` when
    `is_valid() = 1 <= commission <= 999 && 0 <= month_count <= 36` fails, so
    the error position is after the last field read (8 or 12) and the first
    error wins;
  * nothing CHECKs.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (both zeros,
      a valid commission without months, the 999/36 upper bounds, 1000, 37 and
      two negatives) and twelve `p` shapes (invalid zeros, a valid round-trip,
      1000 and 37, a zero month behind a set flag, an unknown flag bit,
      truncations, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every printed `valid` equals the Python `is_valid()` model, and
      every restore equals the model of its printed fields.

Unmeasured (printed below): the constructors, `get_affiliate_program_parameters_object`
and the printers need generated API objects; the validation *message* text is
not compared (only its presence/position).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/referral_program_parameters_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/referral_program_parameters_probe.exe"
WORK = REPO / "work" / "referral_program_parameters"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def parameters_wire(commission: int, months: int) -> bytes:
    data = le32(1 if months else 0) + le32(commission)
    if months:
        data += le32(months)
    return data


def is_valid(commission: int, months: int) -> bool:
    return 1 <= commission <= 999 and 0 <= months <= 36


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0",  # default object (invalid on parse)
    "st 1 0",  # the smallest valid commission, no months
    "st 999 36",  # the upper bounds
    "st 1000 0",  # one past the commission bound, still stored
    "st 1 37",  # one past the month bound
    "st -5 -7",  # negatives
]

# Raw wires the probe parses.
P_WIRES = [
    le32(0) + le32(0),  # commission 0: invalid, errpos 8
    le32(0) + le32(1),  # valid round-trip
    le32(0) + le32(1000),  # commission bound: errpos 8
    le32(1) + le32(1) + le32(37),  # month bound: errpos 12
    le32(1) + le32(1) + le32(0),  # month 0 behind a set flag: errpos 12, re-stores without it
    le32(2) + le32(1),  # unknown flag bit -> errpos 4
    le32(0),  # commission missing -> errpos 4
    le32(1) + le32(1),  # month claimed, missing -> errpos 8
    le32(1) + le32(1) + le32(2) + b"\x00\x00\x00\x00",  # trailing -> errpos 12
    b"",  # empty
    le32(0) + le32(-1),  # negative commission: errpos 8
    le32(1) + le32(-1) + le32(-1),  # both negative: errpos 12
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=" + "00" * 8),
    ("wire", 1, "st len=8 bytes=0000000001000000"),
    ("wire", 2, "st len=12 bytes=01000000e703000024000000"),
    ("wire", 3, "st len=8 bytes=00000000e8030000"),
    ("wire", 4, "st len=12 bytes=010000000100000025000000"),
    ("wire", 5, "st len=12 bytes=01000000fbfffffff9ffffff"),
    (
        "wire",
        6,
        "p ok=0 errpos=8 left=0 commission=0 months=0 valid=0 restore=0000000000000000",
    ),
    (
        "wire",
        7,
        "p ok=1 errpos=-1 left=0 commission=1 months=0 valid=1 restore=0000000001000000",
    ),
    (
        "wire",
        8,
        "p ok=0 errpos=8 left=0 commission=1000 months=0 valid=0 restore=00000000e8030000",
    ),
    (
        "wire",
        9,
        "p ok=0 errpos=12 left=0 commission=1 months=37 valid=0 restore=010000000100000025000000",
    ),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 commission=1 months=0 valid=1 restore=0000000001000000",
    ),
    (
        "wire",
        11,
        "p ok=0 errpos=4 left=0 commission=0 months=0 valid=0 restore=0000000000000000",
    ),
    (
        "wire",
        12,
        "p ok=0 errpos=4 left=0 commission=0 months=0 valid=0 restore=0000000000000000",
    ),
    (
        "wire",
        13,
        "p ok=0 errpos=8 left=0 commission=1 months=0 valid=1 restore=0000000001000000",
    ),
    (
        "wire",
        14,
        "p ok=0 errpos=12 left=0 commission=1 months=2 valid=1 restore=010000000100000002000000",
    ),
    (
        "wire",
        16,
        "p ok=0 errpos=8 left=0 commission=-1 months=0 valid=0 restore=00000000ffffffff",
    ),
    (
        "wire",
        17,
        "p ok=0 errpos=12 left=0 commission=-1 months=-1 valid=0 restore=01000000ffffffffffffffff",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the constructors, get_affiliate_program_parameters_object and the printers "
    "need generated API objects; the validation message text is not compared",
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

    # Prediction 1: each st byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        expected = hexs(parameters_wire(int(tokens[1]), int(tokens[2])))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 8 zero bytes (flag word plus
    # the always-written commission).
    if rows[0] != "st len=8 bytes=" + "00" * 8:
        print(f"CHECK FAIL wire[0]: default object is not 8 zero bytes {rows[0]!r}")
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

    # Predictions 4 and 5: `valid` and every restore follow the printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        commission = int(field(row, "commission"))
        months = int(field(row, "months"))
        if int(field(row, "valid")) != (1 if is_valid(commission, months) else 0):
            print(f"CHECK FAIL wire[{index}]: valid disagrees with the model {row!r}")
            ok = False
        if field(row, "restore") != hexs(parameters_wire(commission, months)):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
            ok = False
        if field(row, "ok") == "1" and not is_valid(commission, months):
            print(f"CHECK FAIL wire[{index}]: invalid parameters parsed without an error {row!r}")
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
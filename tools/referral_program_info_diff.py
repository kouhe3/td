"""Judge `td::ReferralProgramInfo`: C++ oracle vs Rust.

    uv run python tools/referral_program_info_diff.py
    uv run python tools/referral_program_info_diff.py --selftest
    uv run python tools/referral_program_info_diff.py --dump

The oracle is `tools/fixtures/referral_program_info_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/ReferralProgramInfo.hpp:19-54`), composed with the
already judged `ReferralProgramParameters` wire
(`ReferralProgramParameters.hpp:14-36`, F617/F618) and `StarAmount` wire
(`StarAmount.hpp:14-24`, F568/F569):

  * a `uint32` outer flag word with two **derived** bits: `end_date_ != 0`
    (negative dates included) and `daily_star_amount_ != StarAmount()` (either
    field nonzero);
  * then the always-written nested parameters (their own derived month bit, the
    `commission_` int32, the optional month count int32), the optional `int32`
    end date and the optional star amount (`int64` + `int32`);
  * the default object is 12 bytes, but its nested parameters are invalid for
    `commission_ == 0`, so the all-zero wire fails at 12;
  * `store` does not validate; `parse` validates after every field is read:
    `is_valid() = parameters_.is_valid() && end_date_ >= 0`, so a negative end
    date round-trips but leaves the parser failed at the last read position,
    and the earliest error wins (the nested parameters check first);
  * `store` recomputes both derived bits: a set bit with a zero value re-stores
    without its segment and `ok` stays true.

Criteria:

  (a) narration line by line over one fixed case: ten `st` shapes (the default,
      the smallest valid parameters, months present, both bounds, out-of-range
      commission/months, an end date alone, a negative end date, negative star
      fields, a nano-only star amount, and everything) and twenty-four `p`
      shapes (the empty wire, the default object, valid round-trips, unknown
      bits in both flag words, the two derived drops, the nano-only star
      amount, negative and extreme dates, invalid parameters, every
      truncation, trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus six derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 12 zero bytes, `ok` iff `errpos == -1` with nothing
      left over, every printed `pvalid`/`valid` equals the Python model, and
      every restore equals the model of its printed fields.

Unmeasured (printed below): the `telegram_api::starRefProgram` constructor,
`get_affiliate_program_info_object`, `is_active` and `operator==` need
`telegram_api`/generated API objects; the validation *message* text is not
compared (only its presence/position).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/referral_program_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/referral_program_info_probe.exe"
WORK = REPO / "work" / "referral_program_info"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def parameters_wire(commission: int, months: int) -> bytes:
    data = le32(1 if months else 0) + le32(commission)
    if months:
        data += le32(months)
    return data


def info_wire(commission: int, months: int, end_date: int, stars: int, nano: int) -> bytes:
    has_end_date = end_date != 0
    has_stars = stars != 0 or nano != 0
    flags = 0
    if has_end_date:
        flags |= 1
    if has_stars:
        flags |= 2
    data = le32(flags) + parameters_wire(commission, months)
    if has_end_date:
        data += le32(end_date)
    if has_stars:
        data += le64(stars) + le32(nano)
    return data


def parameters_valid(commission: int, months: int) -> bool:
    return 1 <= commission <= 999 and 0 <= months <= 36


def info_valid(commission: int, months: int, end_date: int) -> bool:
    return parameters_valid(commission, months) and end_date >= 0


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 0 0",  # default object (invalid parameters)
    "st 1 0 0 0 0",  # the smallest valid commission
    "st 500 12 0 0 0",  # months present, no end date or stars
    "st 999 36 0 0 0",  # the upper bounds
    "st 1000 37 0 0 0",  # both out of range, still stored
    "st 1 0 1700000000 0 0",  # end date alone
    "st 1 0 -5 0 0",  # negative end date: stored, invalid
    "st 1 0 0 -3 -7",  # negative star fields
    "st 1 0 0 0 5",  # nano-only star amount
    "st 500 12 1600000000 500 3",  # everything
]

# Raw wires the probe parses.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    le32(0) + le32(0) + le32(0),  # default object: commission 0 is invalid, errpos 12
    le32(0) + le32(0) + le32(1),  # minimal valid round-trip
    le32(1) + le32(0) + le32(1) + le32(1600000000),  # end date bit
    le32(2) + le32(0) + le32(1) + le64(5) + le32(7),  # star amount bit
    le32(3) + le32(1) + le32(500) + le32(12) + le32(1600000000) + le64(5) + le32(7),  # everything
    le32(4) + le32(0) + le32(1),  # outer unknown bit -> errpos 4
    le32(0x80000000) + le32(0) + le32(1),  # outer high bit -> errpos 4
    le32(0) + le32(2) + le32(1),  # parameters unknown bit -> errpos 8
    le32(1) + le32(0) + le32(1) + le32(0),  # date bit with a zero date: dropped on restore
    le32(2) + le32(0) + le32(1) + le64(0) + le32(0),  # star bit with default stars: dropped
    le32(2) + le32(0) + le32(1) + le64(0) + le32(5),  # nano-only star amount survives
    le32(1) + le32(0) + le32(1) + le32(-5),  # negative end date -> invalid at 16
    le32(0) + le32(0) + le32(1000),  # commission out of range -> errpos 12
    le32(0) + le32(1) + le32(1) + le32(37),  # months out of range -> errpos 16
    le32(0) + le32(1) + le32(999) + le32(36),  # both bounds valid
    le32(0),  # parameters flags missing -> errpos 4
    le32(0) + le32(0),  # commission missing -> errpos 8
    le32(1) + le32(0) + le32(1),  # end date claimed, missing -> errpos 12
    le32(2) + le32(0) + le32(1) + le64(5),  # nano missing -> errpos 20
    le32(3) + le32(0) + le32(1) + le32(0),  # both bits, star claimed and missing after a zero date
    le32(0) + le32(0) + le32(1) + b"\x00",  # trailing byte -> fetch_end errpos 12
    le32(1) + le32(1) + le32(500) + le32(12) + le32(0),  # date bit with a zero date behind months
    le32(2) + le32(0) + le32(1) + le64(-3) + le32(-7),  # negative stars round-trip
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=" + "00" * 12),
    ("wire", 1, "st len=12 bytes=000000000000000001000000"),
    (
        "wire",
        9,
        "st len=32 bytes=0300000001000000f40100000c00000000105e5ff40100000000000003000000",
    ),
    (
        "wire",
        11,
        "p ok=0 errpos=12 left=0 commission=0 months=0 pvalid=0 end_date=0 stars=0 nano=0 valid=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        16,
        "p ok=0 errpos=4 left=0 commission=0 months=0 pvalid=0 end_date=0 stars=0 nano=0 valid=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        18,
        "p ok=0 errpos=8 left=0 commission=0 months=0 pvalid=0 end_date=0 stars=0 nano=0 valid=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        19,
        "p ok=1 errpos=-1 left=0 commission=1 months=0 pvalid=1 end_date=0 stars=0 nano=0 valid=1 restore=000000000000000001000000",
    ),
    (
        "wire",
        21,
        "p ok=1 errpos=-1 left=0 commission=1 months=0 pvalid=1 end_date=0 stars=0 nano=5 valid=1 restore=020000000000000001000000000000000000000005000000",
    ),
    (
        "wire",
        22,
        "p ok=0 errpos=16 left=0 commission=1 months=0 pvalid=1 end_date=-5 stars=0 nano=0 valid=0 restore=010000000000000001000000fbffffff",
    ),
    (
        "wire",
        30,
        "p ok=0 errpos=16 left=0 commission=1 months=0 pvalid=1 end_date=0 stars=0 nano=0 valid=1 restore=000000000000000001000000",
    ),
    (
        "wire",
        31,
        "p ok=0 errpos=12 left=0 commission=1 months=0 pvalid=1 end_date=0 stars=0 nano=0 valid=1 restore=000000000000000001000000",
    ),
    (
        "wire",
        33,
        "p ok=1 errpos=-1 left=0 commission=1 months=0 pvalid=1 end_date=0 stars=-3 nano=-7 valid=1 restore=020000000000000001000000fdfffffffffffffff9ffffff",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Six derived predictions over every row, not single cells.
DERIVED_CELLS = 6

UNMEASURED = [
    "object face: the telegram_api::starRefProgram constructor, "
    "get_affiliate_program_info_object, is_active and operator== need "
    "telegram_api/generated API objects",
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


def spec_fields(spec: str):
    tokens = spec.split(" ")
    return int(tokens[1]), int(tokens[2]), int(tokens[3]), int(tokens[4]), int(tokens[5])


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
        expected = hexs(info_wire(*spec_fields(spec)))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 12 zero bytes.
    if rows[0] != "st len=12 bytes=" + "00" * 12:
        print(f"CHECK FAIL wire[0]: default object is not 12 zero bytes {rows[0]!r}")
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

    # Prediction 4: every printed pvalid equals the parameters model.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = parameters_valid(int(field(row, "commission")), int(field(row, "months")))
        if field(row, "pvalid") != str(int(expected)):
            print(f"CHECK FAIL wire[{index}]: pvalid disagrees with the model {row!r}")
            ok = False

    # Prediction 5: every printed valid equals the composed info model.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = info_valid(
            int(field(row, "commission")), int(field(row, "months")), int(field(row, "end_date"))
        )
        if field(row, "valid") != str(int(expected)):
            print(f"CHECK FAIL wire[{index}]: valid disagrees with the model {row!r}")
            ok = False

    # Prediction 6: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = info_wire(
            int(field(row, "commission")),
            int(field(row, "months")),
            int(field(row, "end_date")),
            int(field(row, "stars")),
            int(field(row, "nano")),
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {hexs(expected)!r}")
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

    if not Path(args.cpp).exists():
        print(f"MISSING {args.cpp}")
        return 2
    if not args.dump and not Path(args.rs).exists():
        print(f"MISSING {args.rs}")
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
        if cpp_rc != 0:
            print(f"FAIL {name}: the oracle exited {cpp_rc}: {cpp_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        if args.dump:
            dump(cpp_lines)
            return 0
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if rs_rc != 0:
            print(f"FAIL {name}: both sides exited {rs_rc}: {rs_err!r}")
            return 1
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
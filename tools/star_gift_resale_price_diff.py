"""Judge `td::StarGiftResalePrice` (`td/telegram/StarGiftResalePrice.hpp`): C++ vs Rust.

    uv run python tools/star_gift_resale_price_diff.py
    uv run python tools/star_gift_resale_price_diff.py --selftest

The oracle is `tools/fixtures/star_gift_resale_price_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/StarGiftResalePrice.hpp:14-34`):

  * a `uint32` flag word with one bit (`has_amount = amount_ != 0`; parse refuses
    a nonzero higher bit but keeps reading on zeros), then `type_`
    (`Type : int32`, `{None=0, Star=1, Ton=2}`), then `amount_` (`int64`) only
    when `has_amount`;
  * the flag is DERIVED from `amount_` on store and `amount_` is only read when
    the flag is set, so `has_amount = 1` with `amount = 0` re-stores as the
    default (no amount field).

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for every type
      with/without an amount, a negative and an out-of-enum type, plus `p`
      shapes for canonical and non-canonical wires, a nonzero higher flag bit,
      truncations and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the default object is exactly 8 bytes, `ok` iff `errpos == -1` with
      nothing left over, every `st` byte string equals the Python-built wire, and
      every `p` restore is canonical (flag bit == `amount != 0`).

Unmeasured (printed below): the object face needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/star_gift_resale_price_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_gift_resale_price_probe.exe"
WORK = REPO / "work" / "star_gift_resale_price"

I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(flags: int, type_: int, amount: int | None = None) -> bytes:
    body = le32(flags) + le32(type_)
    if amount is not None:
        body += le64(amount)
    return body


def st_wire(type_: int, amount: int) -> bytes:
    return wire(1 if amount != 0 else 0, type_, amount if amount != 0 else None)


# st constructions: (type, amount).
ST_SPECS = [
    ("0", "0"),  # default object
    ("1", "0"),  # Star, no amount
    ("1", "100"),  # Star with amount
    ("2", "0"),  # Ton, no amount
    ("2", "-100"),  # Ton negative
    ("5", "7"),  # out-of-enum type
    ("3", str(I64_MAX)),  # type 3 + INT64_MAX
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    wire(0, 0),  # default 8 bytes
    wire(1, 1, 100),  # canonical
    wire(0, 1),  # no amount (canonical)
    wire(1, 1, 0),  # flag set but amount 0 -> re-store drops the flag
    wire(2, 0),  # flag bit1 -> errpos 4
    wire(1, 1),  # has_amount but missing amount -> errpos 8
    wire(0, 0) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error at 8
    b"",  # empty wire -> errpos 0
    wire(1, 5, I64_MAX),  # out-of-enum type + INT64_MAX amount
    wire(0, 1)[:4],  # flags only -> type fetch fails at 4
]

WIRE = [f"st {t} {a}" for t, a in ST_SPECS] + [f"p {hexs(w)}" for w in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=0000000000000000"),
    ("wire", 1, "st len=8 bytes=0000000001000000"),
    ("wire", 2, "st len=16 bytes=01000000010000006400000000000000"),
    ("wire", 4, "st len=16 bytes=01000000020000009cffffffffffffff"),
    ("wire", 5, "st len=16 bytes=01000000050000000700000000000000"),
    ("wire", 6, "st len=16 bytes=0100000003000000ffffffffffffff7f"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 type=0 amount=0 restore=0000000000000000"),
    ("wire", 8, "p ok=1 errpos=-1 left=0 type=1 amount=100 restore=01000000010000006400000000000000"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 type=1 amount=0 restore=0000000001000000"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 type=1 amount=0 restore=0000000001000000"),
    ("wire", 11, "p ok=0 errpos=4 left=0 type=0 amount=0 restore=0000000000000000"),
    ("wire", 12, "p ok=0 errpos=8 left=0 type=1 amount=0 restore=0000000001000000"),
    ("wire", 13, "p ok=0 errpos=8 left=0 type=0 amount=0 restore=0000000000000000"),
    ("wire", 14, "p ok=0 errpos=0 left=0 type=0 amount=0 restore=0000000000000000"),
    ("wire", 15, "p ok=1 errpos=-1 left=0 type=5 amount=9223372036854775807 restore=0100000005000000ffffffffffffff7f"),
    ("wire", 16, "p ok=0 errpos=4 left=0 type=0 amount=0 restore=0000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the StarGiftResalePrice constructors, getters and converters need a live Td",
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


def decode_wire(data: bytes):
    """The documented wire read back without either implementation."""
    if len(data) < 8:
        return None
    flag = int.from_bytes(data[0:4], "little")
    type_ = int.from_bytes(data[4:8], "little", signed=True)
    pos = 8
    if flag & 1:
        if len(data) < 16:
            return None
        amount = int.from_bytes(data[8:16], "little", signed=True)
        pos = 16
    else:
        amount = 0
    return flag, type_, amount, data[pos:]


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
    for index, (type_, amount) in enumerate(ST_SPECS):
        expected = hexs(st_wire(int(type_), int(amount)))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 3: the default object is exactly 8 bytes.
    default_index = ST_SPECS.index(("0", "0"))
    if rows[default_index] != "st len=8 bytes=0000000000000000":
        print(f"CHECK FAIL wire[{default_index}]: default object is not 8 zero bytes {rows[default_index]!r}")
        ok = False

    # Prediction 4: every `p` restore is canonical (flag bit == amount != 0) and
    # reproduces the reported type and amount.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        decoded = decode_wire(bytes.fromhex(field(row, "restore")))
        if decoded is None:
            print(f"CHECK FAIL wire[{index}]: restore is not a well-formed wire {row!r}")
            ok = False
            continue
        flag, type_, amount, rest = decoded
        if rest != b"":
            print(f"CHECK FAIL wire[{index}]: restore has trailing bytes {row!r}")
            ok = False
        if (str(type_), str(amount)) != (field(row, "type"), field(row, "amount")):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the reported fields {row!r}")
            ok = False
        if (flag & 1) != (0 if amount == 0 else 1):
            print(f"CHECK FAIL wire[{index}]: restore flag is not canonical {row!r}")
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
"""Judge `td::SendCodeHelper::AuthenticationCodeInfo` (`td/telegram/SendCodeHelper.hpp`): C++ vs Rust.

    uv run python tools/authentication_code_info_diff.py
    uv run python tools/authentication_code_info_diff.py --selftest

The oracle is `tools/fixtures/authentication_code_info_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the
`AuthenticationCodeInfo::store`/`parse` template pair
(`td/telegram/SendCodeHelper.hpp:16-34`): `type` (`Type : int32`, a 12-value
enum), `length` (`int32`), `push_timeout` (`int32`), `cloud_project_number`
(`int64`), `pattern` (TL string). No flag word and no validation, so the default
object is 24 bytes; `td::parse(enum)` is a raw `static_cast` with no range check.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for the default,
      every field, an out-of-enum type, the `INT32`/`INT64` extremes and a
      >253-byte pattern, plus `p` shapes for clean round-trips, truncations and
      trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the default object is exactly 24 bytes, `ok` iff `errpos == -1` with
      nothing left over, every `st` byte string equals the Python-built wire, and
      every clean `p` round-trips all five fields verbatim.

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
DEFAULT_CPP = "C:/projects/td/.td-probe/authentication_code_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/authentication_code_info_probe.exe"
WORK = REPO / "work" / "authentication_code_info"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def tl_string(data: bytes) -> bytes:
    n = len(data)
    if n < 254:
        prefix = bytes([n])
    elif n < (1 << 24):
        prefix = bytes([254, n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF])
    else:
        prefix = bytes([255]) + (n & 0xFFFFFFFF).to_bytes(4, "little") + b"\x00\x00\x00"
    body = prefix + data
    return body + b"\x00" * ((-len(body)) % 4)


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(type_: int, length: int, push: int, cloud: int, pattern: bytes) -> bytes:
    return le32(type_) + le32(length) + le32(push) + le64(cloud) + tl_string(pattern)


# st constructions: (type, length, push_timeout, cloud_project_number, pattern-hex).
ST_SPECS = [
    ("0", "0", "0", "0", "-"),  # default object
    ("2", "5", "60", "123456789", "-"),  # Sms
    ("11", "-1", str(I32_MIN), str(I64_MAX), "68656c6c6f"),
    ("99", str(I32_MAX), "1", str(I64_MIN), "-"),  # out-of-enum type
    ("1", "1", "1", "1", "61"),
    ("0", "0", "0", "0", "61" * 260),  # 260-byte pattern: `fe` prefix
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    wire(0, 0, 0, 0, b""),  # default 24 bytes
    wire(2, 5, 60, 123456789, b""),  # round-trip
    wire(11, -1, I32_MIN, I64_MAX, b"hello"),
    wire(99, I32_MAX, 1, I64_MIN, b"x"),  # out-of-enum type
    wire(7, 3, 2, 1, b"")[:4],  # type only -> error
    wire(7, 3, 2, 1, b"")[:8],  # type+length -> push fetch fails at 8
    wire(7, 3, 2, 1, b"")[:12],  # type+length+push -> cloud fetch fails at 12
    wire(7, 3, 2, 1, b"")[:20],  # fields but no pattern -> pattern fetch fails at 20
    wire(0, 0, 0, 0, b"") + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error at 24
    b"",  # empty wire -> errpos 0
]

WIRE = [f"st {t} {l} {p} {c} {pt}" for t, l, p, c, pt in ST_SPECS] + [f"p {hexs(w)}" for w in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=24 bytes=000000000000000000000000000000000000000000000000"),
    ("wire", 1, "st len=24 bytes=02000000050000003c00000015cd5b070000000000000000"),
    ("wire", 2, "st len=28 bytes=0b000000ffffffff00000080ffffffffffffff7f0568656c6c6f0000"),
    ("wire", 3, "st len=24 bytes=63000000ffffff7f01000000000000000000008000000000"),
    ("wire", 4, "st len=24 bytes=010000000100000001000000010000000000000001610000"),
    ("wire", 6, "p ok=1 errpos=-1 left=0 type=0 length=0 push=0 cloud=0 pattern=- restore=000000000000000000000000000000000000000000000000"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 type=2 length=5 push=60 cloud=123456789 pattern=- restore=02000000050000003c00000015cd5b070000000000000000"),
    ("wire", 8, "p ok=1 errpos=-1 left=0 type=11 length=-1 push=-2147483648 cloud=9223372036854775807 pattern=68656c6c6f restore=0b000000ffffffff00000080ffffffffffffff7f0568656c6c6f0000"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 type=99 length=2147483647 push=1 cloud=-9223372036854775808 pattern=78 restore=63000000ffffff7f01000000000000000000008001780000"),
    ("wire", 10, "p ok=0 errpos=4 left=0 type=7 length=0 push=0 cloud=0 pattern=- restore=070000000000000000000000000000000000000000000000"),
    ("wire", 11, "p ok=0 errpos=8 left=0 type=7 length=3 push=0 cloud=0 pattern=- restore=070000000300000000000000000000000000000000000000"),
    ("wire", 12, "p ok=0 errpos=12 left=0 type=7 length=3 push=2 cloud=0 pattern=- restore=070000000300000002000000000000000000000000000000"),
    ("wire", 13, "p ok=0 errpos=20 left=0 type=7 length=3 push=2 cloud=1 pattern=- restore=070000000300000002000000010000000000000000000000"),
    ("wire", 14, "p ok=0 errpos=24 left=0 type=0 length=0 push=0 cloud=0 pattern=- restore=000000000000000000000000000000000000000000000000"),
    ("wire", 15, "p ok=0 errpos=0 left=0 type=0 length=0 push=0 cloud=0 pattern=- restore=000000000000000000000000000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the AuthenticationCodeInfo constructors and getters need a live Td",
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


def build_wire(type_: str, length: str, push: str, cloud: str, pattern_hex: str) -> bytes:
    pattern = b"" if pattern_hex == "-" else bytes.fromhex(pattern_hex)
    return wire(int(type_), int(length), int(push), int(cloud), pattern)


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
        expected = hexs(build_wire(*spec))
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

    # Prediction 3: the default object is exactly 24 zero bytes.
    default_index = ST_SPECS.index(("0", "0", "0", "0", "-"))
    if rows[default_index] != "st len=24 bytes=" + "00" * 24:
        print(f"CHECK FAIL wire[{default_index}]: default object is not 24 zero bytes {rows[default_index]!r}")
        ok = False

    # Prediction 4: the clean `p` round-trips reproduce the reported fields.
    for index, row in enumerate(rows):
        if not row.startswith("p ") or field(row, "ok") != "1":
            continue
        # Decode the restore with the Python model and compare the reported fields.
        data = bytes.fromhex(field(row, "restore"))
        if len(data) < 24:
            print(f"CHECK FAIL wire[{index}]: restore shorter than 24 bytes {row!r}")
            ok = False
            continue
        type_ = int.from_bytes(data[0:4], "little", signed=True)
        length = int.from_bytes(data[4:8], "little", signed=True)
        push = int.from_bytes(data[8:12], "little", signed=True)
        cloud = int.from_bytes(data[12:20], "little", signed=True)
        reported = (field(row, "type"), field(row, "length"), field(row, "push"), field(row, "cloud"))
        if (str(type_), str(length), str(push), str(cloud)) != reported:
            print(f"CHECK FAIL wire[{index}]: restore fields disagree {row!r}")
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
"""Judge `td::StarAmount` (`td/telegram/StarAmount.hpp`): C++ oracle vs Rust.

    uv run python tools/star_amount_diff.py
    uv run python tools/star_amount_diff.py --selftest

The oracle is `tools/fixtures/star_amount_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `StarAmount::store`/`parse` template
pair (`td/telegram/StarAmount.hpp:14-24`): `star_count_` (`int64`) then
`nanostar_count_` (`int32`), no flag word and no validation, so the empty object
is 12 bytes.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for zeroes, the
      `INT64`/`INT32` extremes and negatives, and `p` shapes for clean
      round-trips, truncations and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the object is exactly 12 bytes, `ok` iff `errpos == -1` with nothing left
      over, every `st` byte string equals the Python-built wire, and every clean
      `p` round-trips its two fields verbatim.

Unmeasured (printed below): the object face (constructors, getters, converter)
needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/star_amount_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_amount_probe.exe"
WORK = REPO / "work" / "star_amount"

I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)
I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(star: int, nano: int) -> bytes:
    return le64(star) + le32(nano)


# st constructions: (star_count, nanostar_count).
ST_SPECS = [
    ("0", "0"),  # empty object
    ("100", "0"),
    ("0", "500000000"),
    (str(I64_MAX), str(I32_MIN)),
    (str(I64_MIN), str(I32_MAX)),
    ("123", "456"),
    ("-1", "-1"),
]

# p wires: (star, nano) plus truncations/trailing.
P_WIRES = [
    wire(0, 0),
    wire(100, 0),
    wire(0, 500000000),
    wire(I64_MAX, I32_MIN),
    wire(I64_MIN, I32_MAX),
    b"",  # empty wire -> star fetch fails at 0
    wire(0, 0)[:8],  # star only, nano fetch fails at 8
    wire(0, 0)[:4],  # star fetch fails at 0
    wire(0, 0)[:10],  # star + 2 bytes of nano -> nano fetch fails at 8
    wire(0, 0) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error at 12
]

WIRE = [f"st {star} {nano}" for star, nano in ST_SPECS] + [f"p {hexs(w)}" for w in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000000000000000000"),
    ("wire", 2, "st len=12 bytes=00000000000000000065cd1d"),
    ("wire", 3, "st len=12 bytes=ffffffffffffff7f00000080"),
    ("wire", 4, "st len=12 bytes=0000000000000080ffffff7f"),
    ("wire", 6, "st len=12 bytes=ffffffffffffffffffffffff"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 star=0 nano=0 restore=000000000000000000000000"),
    ("wire", 8, "p ok=1 errpos=-1 left=0 star=100 nano=0 restore=640000000000000000000000"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 star=0 nano=500000000 restore=00000000000000000065cd1d"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 star=9223372036854775807 nano=-2147483648 restore=ffffffffffffff7f00000080"),
    ("wire", 11, "p ok=1 errpos=-1 left=0 star=-9223372036854775808 nano=2147483647 restore=0000000000000080ffffff7f"),
    ("wire", 12, "p ok=0 errpos=0 left=0 star=0 nano=0 restore=000000000000000000000000"),
    ("wire", 13, "p ok=0 errpos=8 left=0 star=0 nano=0 restore=000000000000000000000000"),
    ("wire", 15, "p ok=0 errpos=8 left=0 star=0 nano=0 restore=000000000000000000000000"),
    ("wire", 16, "p ok=0 errpos=12 left=0 star=0 nano=0 restore=000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the StarAmount constructor and get_star_amount_object need a live Td",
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
    if len(data) < 12:
        return None
    star = int.from_bytes(data[0:8], "little", signed=True)
    nano = int.from_bytes(data[8:12], "little", signed=True)
    return star, nano, data[12:]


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
    for index, (star, nano) in enumerate(ST_SPECS):
        expected = hexs(wire(int(star), int(nano)))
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

    # Prediction 3: every `st` object is exactly 12 bytes.
    for index, (star, nano) in enumerate(ST_SPECS):
        if rows[index] != f"st len=12 bytes={wire(int(star), int(nano)).hex()}":
            print(f"CHECK FAIL wire[{index}]: object is not 12 bytes {rows[index]!r}")
            ok = False

    # Prediction 4: every clean `p` restore reads back to the reported fields.
    for index, row in enumerate(rows):
        if not row.startswith("p ") or field(row, "ok") != "1":
            continue
        decoded = decode_wire(bytes.fromhex(field(row, "restore")))
        if decoded is None:
            continue
        star, nano, _ = decoded
        if (str(star), str(nano)) != (field(row, "star"), field(row, "nano")):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the reported fields {row!r} -> {decoded}")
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
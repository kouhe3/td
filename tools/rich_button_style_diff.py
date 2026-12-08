"""Judge `td::RichButtonStyle` (`td/telegram/RichButtonStyle.hpp`): C++ vs Rust.

    uv run python tools/rich_button_style_diff.py
    uv run python tools/rich_button_style_diff.py --selftest

The oracle is `tools/fixtures/rich_button_style_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`td/telegram/RichButtonStyle.hpp:14-34`):

  * a `uint32` flag word with one bit (`has_type = type_ != Type::Default`; parse
    refuses a nonzero bit above 0 but keeps reading on zeros), then `type_`
    (`Type : int32`, `{Default=0, Primary=1, Danger=2, Success=3, Link=4}`) only
    when `has_type`;
  * the flag is DERIVED from `type_` on every store, so a non-canonical wire
    (`has_type = 1` with `type = 0`, or an error that leaves `type = 0`)
    re-stores as the default object: a zero flag word and no type field.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for every enum
      value plus out-of-range/negative/extreme types, and `p` shapes for clean
      and non-canonical wires, a nonzero flag bit, truncations and trailing
      bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the default object is exactly 4 bytes, `ok` iff `errpos == -1` with nothing
      left over, every `st` byte string equals the Python-built wire, and every
      `p` restore is canonical (its flag bit is `type != 0`).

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
DEFAULT_CPP = "C:/projects/td/.td-probe/rich_button_style_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/rich_button_style_probe.exe"
WORK = REPO / "work" / "rich_button_style"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(type_: int) -> bytes:
    if type_ == 0:
        return le32(0)
    return le32(1) + le32(type_)


# st constructions: the `type_` value.
ST_TYPES = ["0", "1", "2", "3", "4", "5", "-1", str(I32_MAX), str(I32_MIN)]

# p wires: raw bytes the probe parses.
P_WIRES = [
    le32(0),  # default -> 4 bytes
    le32(1) + le32(1),  # Primary (canonical)
    le32(1) + le32(2),  # Danger
    le32(1) + le32(5),  # out-of-enum -> canonical (has_type true)
    le32(1) + le32(-1),  # negative type -> canonical
    le32(1) + le32(0),  # flag 1 but type Default -> re-store drops to 4 bytes
    le32(2),  # flag bit1 -> errpos 4, no type read
    le32(3) + le32(0),  # flag bit1 + has_type, type Default -> errpos 4, re-store 4 bytes
    le32(3) + le32(1),  # flag bit1 + has_type + Primary -> errpos 4, re-store flag1+1
    le32(1),  # has_type but no type field -> type fetch fails at 4
    le32(0) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error at 4
    le32(0)[:2],  # 2 bytes -> flags fetch fails at 0
    b"",  # empty wire -> errpos 0
]

WIRE = [f"st {t}" for t in ST_TYPES] + [f"p {hexs(w)}" for w in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    ("wire", 1, "st len=8 bytes=0100000001000000"),
    ("wire", 5, "st len=8 bytes=0100000005000000"),
    ("wire", 6, "st len=8 bytes=01000000ffffffff"),
    ("wire", 8, "st len=8 bytes=0100000000000080"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 type=0 restore=00000000"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 type=1 restore=0100000001000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 type=5 restore=0100000005000000"),
    ("wire", 13, "p ok=1 errpos=-1 left=0 type=-1 restore=01000000ffffffff"),
    ("wire", 14, "p ok=1 errpos=-1 left=0 type=0 restore=00000000"),
    ("wire", 15, "p ok=0 errpos=4 left=0 type=0 restore=00000000"),
    ("wire", 17, "p ok=0 errpos=4 left=0 type=0 restore=00000000"),
    ("wire", 19, "p ok=0 errpos=4 left=0 type=0 restore=00000000"),
    ("wire", 20, "p ok=0 errpos=0 left=0 type=0 restore=00000000"),
    ("wire", 21, "p ok=0 errpos=0 left=0 type=0 restore=00000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the RichButtonStyle constructors and converters need a live Td",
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
    if len(data) < 4:
        return None
    flag = int.from_bytes(data[0:4], "little")
    pos = 4
    if flag & 1:
        if len(data) < 8:
            return None
        type_ = int.from_bytes(data[4:8], "little", signed=True)
        pos = 8
    else:
        type_ = 0
    return flag, type_, data[pos:]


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
    for index, type_ in enumerate(ST_TYPES):
        expected = hexs(wire(int(type_)))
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

    # Prediction 3: the default object is exactly 4 bytes.
    zero_index = ST_TYPES.index("0")
    if rows[zero_index] != "st len=4 bytes=00000000":
        print(f"CHECK FAIL wire[{zero_index}]: default object is not 4 zero bytes {rows[zero_index]!r}")
        ok = False

    # Prediction 4: every `p` restore is canonical (flag bit 0 == type != 0) and
    # reproduces the reported type.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        decoded = decode_wire(bytes.fromhex(field(row, "restore")))
        if decoded is None:
            print(f"CHECK FAIL wire[{index}]: restore is not a well-formed wire {row!r}")
            ok = False
            continue
        flag, type_, rest = decoded
        if rest != b"":
            print(f"CHECK FAIL wire[{index}]: restore has trailing bytes {row!r}")
            ok = False
        if str(type_) != field(row, "type"):
            print(f"CHECK FAIL wire[{index}]: restore type disagrees with the reported type {row!r}")
            ok = False
        if (flag & 1) != (0 if type_ == 0 else 1):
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
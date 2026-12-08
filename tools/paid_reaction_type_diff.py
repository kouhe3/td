"""Judge `td::PaidReactionType` (`td/telegram/PaidReactionType.hpp`): C++ oracle vs Rust.

    uv run python tools/paid_reaction_type_diff.py
    uv run python tools/paid_reaction_type_diff.py --selftest
    uv run python tools/paid_reaction_type_diff.py --dump

The oracle is `tools/fixtures/paid_reaction_type_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`td/telegram/PaidReactionType.hpp:14-34`): a `uint32` flag word with one
**derived** bit (`has_dialog_id = dialog_id_.is_valid()`; parse refuses a
nonzero higher bit but keeps reading on zeros), then `type_` (`Type : int32`,
`{Regular=0, Anonymous=1, Dialog=2}`, any `int32` kept verbatim), then
`dialog_id_` (`int64`) only when `has_dialog_id`.

The flag is derived from `dialog_id_` on every store and `dialog_id_` is only
read when the flag is set, so a non-canonical wire (`has_dialog_id = 1` with an
invalid id) re-stores with a zero flag word and no dialog field. `type_` never
feeds the flag: `Regular` with a valid dialog id still stores the id. The
predicate is `DialogId::get_type() != None` (`DialogId.cpp:16-44`): a positive
id must be `1 .. 2^40-1`, and a negative id is valid iff it reaches the
monoforum lower bound `-4e12`, because that last branch catches
`ZERO_CHANNEL_ID` and `ZERO_SECRET_CHAT_ID` as well, so their `!=` exclusions
only change the reported type. `0` and ids below `-4e12` are invalid.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for the default
      object, all three types, the `DialogId` range boundaries (user/chat/
      channel/monoforum/secret, `0`, `ZERO_CHANNEL_ID`, both `int64` extremes)
      and a raw negative `type_`, plus `p` shapes for clean round-trips, a
      nonzero higher flag bit, a set flag with an invalid id, truncations at
      every field and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 8 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore is 8 or 16 bytes, and every restore's flag bit equals
      the Python `DialogId::is_valid()` of the restored id.

Unmeasured (printed below): the two object constructors, the input/output
converters and `add_dependencies` need a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/paid_reaction_type_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/paid_reaction_type_probe.exe"
WORK = REPO / "work" / "paid_reaction_type"

I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)

# `DialogId` ranges (`DialogId.h:21-24`, `DialogId.cpp:20-44`).
ZERO_SECRET_CHAT_ID = -2000000000000
ZERO_CHANNEL_ID = -1000000000000
MAX_USER_ID = (1 << 40) - 1
MAX_CHAT_ID = 999999999999
MAX_CHANNEL_ID = 1000000000000 - (1 << 31)
MAX_MONOFORUM_CHANNEL_ID = 3000000000000


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def dialog_is_valid(dialog_id: int) -> bool:
    if dialog_id < 0:
        if -MAX_CHAT_ID <= dialog_id:
            return True
        if ZERO_CHANNEL_ID - MAX_CHANNEL_ID <= dialog_id and dialog_id != ZERO_CHANNEL_ID:
            return True
        if ZERO_SECRET_CHAT_ID + -(1 << 31) <= dialog_id and dialog_id != ZERO_SECRET_CHAT_ID:
            return True
        if ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID <= dialog_id:
            return True
    elif 0 < dialog_id <= MAX_USER_ID:
        return True
    return False


def wire(flags: int, type_: int, dialog_id: int) -> bytes:
    data = le32(flags) + le32(type_)
    if flags & 1:
        data += le64(dialog_id)
    return data


# st constructions: (type-int, dialog-id-int64).
ST_SPECS = [
    ("0", "0"),  # default object
    ("1", "0"),  # anonymous
    ("2", "12345"),  # dialog, user id
    ("0", "12345"),  # regular type but a valid dialog id: still stored
    ("-1", "7"),  # raw negative type, valid user id
    ("2", "0"),  # dialog type, invalid id: dropped
    ("2", str(MAX_USER_ID)),  # user upper bound
    ("2", str(MAX_USER_ID + 1)),  # one past the user range
    ("2", str(-MAX_CHAT_ID)),  # chat lower bound
    ("2", str(-MAX_CHAT_ID - 1)),  # channel range
    ("2", str(ZERO_CHANNEL_ID)),  # ZERO_CHANNEL_ID falls through to monoforum: valid
    ("2", str(-ZERO_CHANNEL_ID)),  # just below MAX_USER_ID: a valid user id
    ("2", str(ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID)),  # monoforum lower bound: valid
    ("2", str(ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID - 1)),  # past every range
    ("2", str(I64_MAX)),  # invalid extreme
    ("2", str(I64_MIN)),  # invalid extreme
    ("2", str(ZERO_SECRET_CHAT_ID)),  # the secret-chat zero falls through to monoforum: valid
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    wire(0, 0, 0),  # default 8 bytes
    wire(1, 2, 12345),  # canonical dialog
    wire(2, 0, 0),  # higher flag bit -> errpos 4, no dialog field
    wire(1, 2, 0),  # flag set but an invalid id -> re-stores flag 0
    wire(1, 0, 12345),  # regular type with a valid id
    wire(0, 2, 0),  # dialog type without the flag
    wire(0, 1, 0)[:4],  # flags only -> type fetch fails at 4
    wire(0, 1, 0)[:6],  # truncated type -> errpos 4
    wire(0, 1, 0),  # flags and type, no dialog needed
    wire(1, 2, 12345)[:8],  # flag set, dialog missing -> errpos 8
    wire(1, 2, 12345)[:10],  # truncated dialog -> errpos 8
    wire(0, 0, 0) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error at 8
    b"",  # empty wire -> errpos 0
]

WIRE = [f"st {t} {d}" for t, d in ST_SPECS] + [f"p {hexs(w)}" for w in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=0000000000000000"),
    ("wire", 2, "st len=16 bytes=01000000020000003930000000000000"),
    ("wire", 3, "st len=16 bytes=01000000000000003930000000000000"),
    ("wire", 4, "st len=16 bytes=01000000ffffffff0700000000000000"),
    ("wire", 5, "st len=8 bytes=0000000002000000"),
    ("wire", 9, "st len=16 bytes=010000000200000000f05a2b17ffffff"),
    ("wire", 12, "st len=16 bytes=010000000200000000c06bad5cfcffff"),
    ("wire", 13, "st len=8 bytes=0000000002000000"),
    ("wire", 16, "st len=16 bytes=010000000200000000e0b5562efeffff"),
    ("wire", 17, "p ok=1 errpos=-1 left=0 type=0 dialog=0 restore=0000000000000000"),
    (
        "wire",
        18,
        "p ok=1 errpos=-1 left=0 type=2 dialog=12345 restore=01000000020000003930000000000000",
    ),
    ("wire", 19, "p ok=0 errpos=4 left=0 type=0 dialog=0 restore=0000000000000000"),
    ("wire", 20, "p ok=1 errpos=-1 left=0 type=2 dialog=0 restore=0000000002000000"),
    (
        "wire",
        21,
        "p ok=1 errpos=-1 left=0 type=0 dialog=12345 restore=01000000000000003930000000000000",
    ),
    ("wire", 25, "p ok=1 errpos=-1 left=0 type=1 dialog=0 restore=0000000001000000"),
    ("wire", 26, "p ok=0 errpos=8 left=0 type=2 dialog=0 restore=0000000002000000"),
    ("wire", 28, "p ok=0 errpos=8 left=0 type=0 dialog=0 restore=0000000000000000"),
    ("wire", 29, "p ok=0 errpos=0 left=0 type=0 dialog=0 restore=0000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the two constructors, get_input_paid_reaction_privacy, "
    "get_paid_reaction_type_object, get_update_default_paid_reaction_type and add_dependencies need a live Td",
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


def build_wire(type_: str, dialog_id: str) -> bytes:
    return wire(1 if dialog_is_valid(int(dialog_id)) else 0, int(type_), int(dialog_id))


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

    # Prediction 1: each `st` byte string equals the Python-built derived-flag wire.
    for index, spec in enumerate(ST_SPECS):
        expected = hexs(build_wire(*spec))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 8 zero bytes.
    default_index = ST_SPECS.index(("0", "0"))
    if rows[default_index] != "st len=8 bytes=" + "00" * 8:
        print(f"CHECK FAIL wire[{default_index}]: default object is not 8 zero bytes {rows[default_index]!r}")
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

    # Predictions 4 and 5: every restore is 8 or 16 bytes and its flag bit is
    # exactly the Python `DialogId::is_valid()` of its own dialog id.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        data = bytes.fromhex(field(row, "restore"))
        if len(data) not in (8, 16):
            print(f"CHECK FAIL wire[{index}]: restore is {len(data)} bytes, not 8 or 16 {row!r}")
            ok = False
            continue
        flags = int.from_bytes(data[0:4], "little")
        dialog_id = int.from_bytes(data[8:16], "little", signed=True) if len(data) == 16 else 0
        if (flags & 1) != (1 if dialog_is_valid(dialog_id) else 0):
            print(f"CHECK FAIL wire[{index}]: restore flag disagrees with DialogId validity {row!r}")
            ok = False
        if flags != (flags & 1):
            print(f"CHECK FAIL wire[{index}]: restore sets an undeclared flag bit {row!r}")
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
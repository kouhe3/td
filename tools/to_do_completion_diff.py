"""Judge `td::ToDoCompletion` (`td/telegram/ToDoCompletion.hpp`): C++ oracle vs Rust.

    uv run python tools/to_do_completion_diff.py
    uv run python tools/to_do_completion_diff.py --selftest

The oracle is `tools/fixtures/to_do_completion_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `ToDoCompletion::store`/`parse`
template pair (`td/telegram/ToDoCompletion.hpp:14-41`):

  * a `uint32` flag word with one bit (`is_completed_by_dialog =
    completed_by_dialog_id_.get_type() != DialogType::User`), `id_` (`int32`),
    `completed_by_dialog_id_` (`int64`), `date_` (`int32`);
  * both store branches (`DialogId::store` vs `UserId::store`) emit the same
    `store_long`, so the payload int64 is the raw id either way;
  * `DialogId::parse` is a plain `fetch_long`; `UserId::parse` reads an `int64`
    at `Version::Support64BitIds` and above (the probe reports `Next - 1`), so
    both branches read 8 bytes.

Two asymmetries are judged:
  * the flag is DERIVED from the raw id on every store, so a non-canonical wire
    re-stores with a flipped flag;
  * the user branch builds `DialogId(UserId)`, which zeroes an invalid user id,
    so `flag = 0` with an id outside `0 < id <= MAX_USER_ID` parses to
    `completed_by = 0` and re-stores as the dialog branch.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for valid users,
      dialog/channel/secret ids, 0, `MAX_USER_ID` and `MAX_USER_ID + 1`, plus
      `p` shapes for canonical and non-canonical wires, the user-branch zeroing,
      a nonzero flag bit, truncations and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the empty object is exactly 20 bytes, `ok` iff `errpos == -1` with nothing
      left over, every `st` byte string equals the Python-built wire, and every
      clean `p` restore reads back to the same fields.

Unmeasured (printed below): the object face needs a live `Td`/`UserManager`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/to_do_completion_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/to_do_completion_probe.exe"
WORK = REPO / "work" / "to_do_completion"

MAX_USER_ID = (1 << 40) - 1
ZERO_CHANNEL_ID = -1000000000000
ZERO_SECRET_CHAT_ID = -2000000000000


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def valid_user(id_: int) -> bool:
    return 0 < id_ <= MAX_USER_ID


def is_dialog(id_: int) -> bool:
    return not valid_user(id_)


def completion_wire(flag: int, id_: int, completed_by: int, date: int) -> bytes:
    return le32(flag) + le32(id_) + le64(completed_by) + le32(date)


def st_wire(id_: int, completed_by: int, date: int) -> bytes:
    return completion_wire(0 if valid_user(completed_by) else 1, id_, completed_by, date)


# st constructions: (id, completed-by-int64, date).
ST_SPECS = [
    ("1", "12345", "1700000000"),  # valid user -> flag 0
    ("1", "-5", "1700000000"),  # chat -> flag 1
    ("0", "0", "0"),  # id 0, completed_by 0 (invalid user) -> flag 1
    ("1", "0", "1700000000"),  # completed_by 0 -> flag 1
    ("1", str(MAX_USER_ID), "1"),  # MAX_USER_ID -> flag 0
    ("1", str(MAX_USER_ID + 1), "1"),  # MAX_USER_ID + 1 -> flag 1
    ("1", str(ZERO_CHANNEL_ID), "1"),  # channel -> flag 1
    ("1", str(ZERO_SECRET_CHAT_ID), "1"),  # secret chat -> flag 1
    ("-2147483648", "42", "-2147483648"),  # extreme id/date, valid user 42
    ("7", "1", "1"),  # user id 1
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    b"",  # empty wire -> flags read 0 on error, dialog derived from 0
    completion_wire(0, 0, 0, 0),  # canonical-looking but user branch invalid -> completed_by 0
    completion_wire(0, 5, 12345, 100),  # canonical user
    completion_wire(1, 5, -5, 100),  # canonical dialog
    completion_wire(1, 5, 12345, 100),  # flag 1 but id in User range -> re-store flag 0
    completion_wire(0, 5, -5, 100),  # flag 0 but id invalid -> completed_by 0, re-store flag 1
    completion_wire(0, 5, MAX_USER_ID, 100),  # MAX_USER_ID valid -> stays user
    completion_wire(0, 5, MAX_USER_ID + 1, 100),  # MAX_USER_ID+1 invalid -> 0, dialog
    completion_wire(2, 5, 7, 100),  # flag bit1 set -> errpos=4
    completion_wire(0, 5, 12345, 100)[:-4],  # truncated date -> error
    completion_wire(0, 5, 12345, 100)[:-6],  # truncated int64 -> error
    completion_wire(0, 5, 12345, 100)[:8],  # flags+id only -> error
    completion_wire(0, 5, 12345, 100) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error
]

WIRE = [f"st {id_} {cb} {date}" for id_, cb, date in ST_SPECS] + [f"p {hexs(wire)}" for wire in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

# Hand-pinned cells (index into the `wire` case); see `selftest`.
SELFTEST_CELLS = [
    ("wire", 0, "st len=20 bytes=0000000001000000393000000000000000f15365"),
    ("wire", 1, "st len=20 bytes=0100000001000000fbffffffffffffff00f15365"),
    ("wire", 2, "st len=20 bytes=0100000000000000000000000000000000000000"),
    ("wire", 4, "st len=20 bytes=0000000001000000ffffffffff00000001000000"),
    ("wire", 5, "st len=20 bytes=0100000001000000000000000001000001000000"),
    ("wire", 6, "st len=20 bytes=010000000100000000f05a2b17ffffff01000000"),
    ("wire", 8, "st len=20 bytes=00000000000000802a0000000000000000000080"),
    ("wire", 10, "p ok=0 errpos=0 left=0 id=0 dialog=1 completed_by=0 date=0 restore=0100000000000000000000000000000000000000"),
    ("wire", 11, "p ok=1 errpos=-1 left=0 id=0 dialog=1 completed_by=0 date=0 restore=0100000000000000000000000000000000000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 id=5 dialog=0 completed_by=12345 date=100 restore=0000000005000000393000000000000064000000"),
    ("wire", 13, "p ok=1 errpos=-1 left=0 id=5 dialog=1 completed_by=-5 date=100 restore=0100000005000000fbffffffffffffff64000000"),
    ("wire", 14, "p ok=1 errpos=-1 left=0 id=5 dialog=0 completed_by=12345 date=100 restore=0000000005000000393000000000000064000000"),
    ("wire", 15, "p ok=1 errpos=-1 left=0 id=5 dialog=1 completed_by=0 date=100 restore=0100000005000000000000000000000064000000"),
    ("wire", 16, "p ok=1 errpos=-1 left=0 id=5 dialog=0 completed_by=1099511627775 date=100 restore=0000000005000000ffffffffff00000064000000"),
    ("wire", 17, "p ok=1 errpos=-1 left=0 id=5 dialog=1 completed_by=0 date=100 restore=0100000005000000000000000000000064000000"),
    ("wire", 18, "p ok=0 errpos=4 left=0 id=0 dialog=1 completed_by=0 date=0 restore=0100000000000000000000000000000000000000"),
    ("wire", 19, "p ok=0 errpos=16 left=0 id=5 dialog=0 completed_by=12345 date=0 restore=0000000005000000393000000000000000000000"),
    ("wire", 20, "p ok=0 errpos=8 left=0 id=5 dialog=1 completed_by=0 date=0 restore=0100000005000000000000000000000000000000"),
    ("wire", 21, "p ok=0 errpos=8 left=0 id=5 dialog=1 completed_by=0 date=0 restore=0100000005000000000000000000000000000000"),
    ("wire", 22, "p ok=0 errpos=20 left=0 id=5 dialog=0 completed_by=12345 date=100 restore=0000000005000000393000000000000064000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the ToDoCompletion constructors, getters and converters need a live Td / UserManager",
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
    if len(data) < 20:
        return None
    flag = int.from_bytes(data[0:4], "little")
    id_ = int.from_bytes(data[4:8], "little", signed=True)
    raw = int.from_bytes(data[8:16], "little", signed=True)
    date = int.from_bytes(data[16:20], "little", signed=True)
    flag_dialog = flag & 1 != 0
    completed_by = raw if (flag_dialog or valid_user(raw)) else 0
    return id_, completed_by, date, is_dialog(completed_by), data[20:]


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
    for index, (id_, cb, date) in enumerate(ST_SPECS):
        expected = hexs(st_wire(int(id_), int(cb), int(date)))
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

    # Prediction 3: the default object (id 0, completed_by 0, date 0) is 20 bytes and
    # takes the dialog branch, so it is `flag 1 + 19 zero bytes` -- not all zero.
    empty_index = ST_SPECS.index(("0", "0", "0"))
    if rows[empty_index] != "st len=20 bytes=01000000" + "00" * 16:
        print(f"CHECK FAIL wire[{empty_index}]: default object is not 20 bytes / flag 1 {rows[empty_index]!r}")
        ok = False

    # Prediction 4: every clean `p` restore reads back to the reported fields.
    for index, row in enumerate(rows):
        if not row.startswith("p ") or field(row, "ok") != "1":
            continue
        decoded = decode_wire(bytes.fromhex(field(row, "restore")))
        if decoded is None:
            continue
        id_, completed_by, date, dialog, _ = decoded
        if (str(id_), str(date), str(completed_by), str(int(dialog))) != (
            field(row, "id"),
            field(row, "date"),
            field(row, "completed_by"),
            field(row, "dialog"),
        ):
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
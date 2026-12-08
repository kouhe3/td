"""Judge `td::BusinessAwayMessage` + `td::BusinessAwayMessageSchedule`: C++ oracle vs Rust.

    uv run python tools/business_away_message_diff.py
    uv run python tools/business_away_message_diff.py --selftest
    uv run python tools/business_away_message_diff.py --dump

The oracle is `tools/fixtures/business_away_message_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). Two `store`/`parse` template pairs are
judged (`BusinessAwayMessage.hpp:14-40`,
`BusinessAwayMessageSchedule.hpp:14-47`):

  * `BusinessAwayMessage`: a `uint32` flag word with one real bit
    (`offline_only_`; parse refuses a nonzero higher bit but keeps reading),
    then `shortcut_id_` (`int32`, no validation), then the nested
    `BusinessRecipients` wire (seven flag bits: five stored booleans plus two
    derived list bits, then two optional `vector<UserId>`), then the nested
    schedule;
  * `BusinessAwayMessageSchedule`: a `uint32` flag word with two **derived**
    bits (`has_start_date = start_date_ != 0`, `has_end_date = end_date_ != 0`;
    parse refuses a nonzero higher bit but keeps reading), then `type_`
    (`Type : int32`, any value kept verbatim), then the two optional `int32`
    dates. A non-canonical wire (flag set with a zero date) re-stores with the
    bit cleared.

`BusinessRecipients::parse` and the nested `vector<UserId>` parse call
`parser.version()`, so the probe runs a `VersionedParser` shim pinned to
`Version::Next - 1` (the 8-byte branch); the Rust side reads `int64` ids
unconditionally, matching it. The `business_recipients` lane already judges
that nested wire on its own; this lane pins it inside the message and adds the
message/schedule framing.

Criteria:

  (a) narration line by line over one fixed case: `msg` shapes for the default
      object, all recipient flags, both lists, negative and extreme values, and
      every derived schedule-bit combination; `sched` shapes for the same;
      `p`/`ps` shapes for clean round-trips, unknown flag bits in all three
      flag words, truncations at every field, a count that outruns the bytes
      and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `msg`/`sched` byte string equals the Python-built wire, the
      default message is exactly 20 zero bytes and the default schedule 8,
      `ok` iff `errpos == -1` with nothing left over, every restore's schedule
      flags are exactly its nonzero dates, and every restore's unknown bits
      are clear while its recipient list bits match the list emptiness.

Unmeasured (printed below): the four object constructors and the object/input
getters plus `add_dependencies` need a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_away_message_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_away_message_probe.exe"
WORK = REPO / "work" / "business_away_message"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def schedule_wire(type_: int, start: int = 0, end: int = 0, extra_flags: int = 0) -> bytes:
    flags = extra_flags & ~3
    if start:
        flags |= 1
    if end:
        flags |= 2
    data = le32(flags) + le32(type_)
    if start:
        data += le32(start)
    if end:
        data += le32(end)
    return data


def schedule_raw(flags: int, type_: int, start: int = 0, end: int = 0) -> bytes:
    data = le32(flags) + le32(type_)
    if flags & 1:
        data += le32(start)
    if flags & 2:
        data += le32(end)
    return data


def recipients_wire(rf: int, users=(), excluded=()) -> bytes:
    flags = rf
    if users:
        flags |= 0x20
    if excluded:
        flags |= 0x40
    data = le32(flags)
    if users:
        data += le32(len(users)) + b"".join(le64(user) for user in users)
    if excluded:
        data += le32(len(excluded)) + b"".join(le64(user) for user in excluded)
    return data


def message_wire(msg_flags: int, shortcut: int, rf: int, users, excluded, stype: int, start: int, end: int) -> bytes:
    return le32(msg_flags) + le32(shortcut) + recipients_wire(rf, users, excluded) + schedule_wire(stype, start, end)


# msg constructions, written as script lines to keep the variable-length lists clear.
MSG_SPECS = [
    "msg 0 0 0 0 0 0 0 0",  # default object
    "msg 42 1 31 2 7 9 1 5 2 3600 7200",  # everything set, both lists
    "msg 7 0 0 1 123 0 0 0 0",  # one user, Always schedule
    "msg -5 1 16 1 -7 0 -1 -100 -200",  # negatives, exclude_selected
    "msg 0 0 0 0 0 1 5 0",  # start date only
    "msg 0 0 0 0 0 1 0 5",  # end date only
    "msg 0 0 0 0 2 3 4 0 0 0",  # excluded list only
    f"msg {I32_MAX} 0 0 0 0 0 {I32_MIN} {I32_MAX}",  # int32 extremes
    f"msg 0 0 0 1 {I64_MAX} 0 0 0 0",  # int64 id, stored verbatim
    f"msg 0 0 0 1 {I64_MIN} 1 {I64_MAX} 0 0 0",  # both int64 extremes
]

SCHED_SPECS = [
    "sched 0 0 0",  # default object
    "sched 1 0 0",  # real type, no dates
    "sched 2 3600 7200",  # both dates
    "sched -1 -1 -2",  # raw type and negatives
    f"sched {I32_MAX} {I32_MIN} {I32_MAX}",  # int32 extremes
]

# Raw wires the probe parses.
P_WIRES = [
    message_wire(0, 0, 0, (), (), 0, 0, 0),  # default 20 bytes
    message_wire(1, 42, 0x1F, (7, 9), (5,), 2, 3600, 7200),  # canonical full
    message_wire(2, 0, 0, (), (), 0, 0, 0),  # message flag bit1 -> errpos 4
    message_wire(0, 0, 0x80, (), (), 0, 0, 0),  # recipient flag bit7 -> errpos 12
    message_wire(0, 0, 0x20, (), (), 0, 0, 0),  # list bit set, no count: reads the schedule flags as count 0
    message_wire(0, 0, 0x20, (), (), 0, 0, 0)[:12],  # truncated after recipient flags -> errpos 12
    message_wire(0, 0, 0x20, (7, 9), (), 0, 0, 0)[:-16],  # second user id missing -> errpos 24
    message_wire(0, 0, 0, (), (), 0, 0, 0)[:16],  # schedule flags missing -> errpos 16
    message_wire(0, 0, 0, (), (), 2, 3600, 0)[:-4],  # schedule start missing -> errpos 20
    message_wire(0, 0, 0, (), (), 0, 0, 0) + b"\x00\x00\x00\x00",  # trailing -> fetch_end at 20
    b"",  # empty -> errpos 0
]

PS_WIRES = [
    schedule_wire(0),  # default 8 bytes
    schedule_wire(5, 7),  # start only
    schedule_wire(6, 0, 9),  # end only
    schedule_wire(-1, -1, -2),  # both, negatives
    schedule_raw(4, 0),  # flag bit2 -> errpos 4
    le32(1) + le32(5),  # flag 1 with no date bytes -> errpos 8
    le32(3) + le32(5) + le32(7),  # start present, end missing -> errpos 12
    schedule_wire(0) + b"\x00",  # trailing byte -> fetch_end at 8
    schedule_raw(1, 5, start=0),  # non-canonical zero start: parses, re-stores bit 0
    schedule_raw(3, 5, start=0, end=0),  # both bits, zero dates: re-stores 8 bytes
    b"",  # empty
]

WIRE = (
    [f"# msg"]
    + MSG_SPECS
    + [f"# sched"]
    + SCHED_SPECS
    + [f"# p"]
    + [f"p {hexs(w)}" for w in P_WIRES]
    + [f"# ps"]
    + [f"ps {hexs(w)}" for w in PS_WIRES]
)

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "msg len=20 bytes=" + "00" * 20),
    (
        "wire",
        1,
        "msg len=60 bytes=010000002a0000007f000000020000000700000000000000090000000000000001000000"
        "05000000000000000300000002000000100e0000201c0000",
    ),
    (
        "wire",
        3,
        "msg len=40 bytes=01000000fbffffff3000000001000000f9ffffffffffffff03000000ffffffff9cffffff38ffffff",
    ),
    ("wire", 4, "msg len=24 bytes=000000000000000000000000010000000100000005000000"),
    (
        "wire",
        6,
        "msg len=40 bytes=0000000000000000400000000200000003000000000000000400000000000000"
        "0000000000000000",
    ),
    (
        "wire",
        9,
        "msg len=44 bytes=00000000000000006000000001000000000000000000008001000000ffffffffffffff7f"
        "0000000000000000",
    ),
    ("wire", 10, "sched len=8 bytes=0000000000000000"),
    ("wire", 12, "sched len=16 bytes=0300000002000000100e0000201c0000"),
    ("wire", 13, "sched len=16 bytes=03000000fffffffffffffffffeffffff"),
    (
        "wire",
        15,
        "p ok=1 errpos=-1 left=0 shortcut=0 offline=0 rf=0 users=- excl=- stype=0 start=0 end=0 "
        "restore=" + "00" * 20,
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 shortcut=42 offline=1 rf=31 users=7,9 excl=5 stype=2 start=3600 end=7200 "
        "restore=010000002a0000007f00000002000000070000000000000009000000000000000100000005000000"
        "000000000300000002000000100e0000201c0000",
    ),
    (
        "wire",
        17,
        "p ok=0 errpos=4 left=0 shortcut=0 offline=0 rf=0 users=- excl=- stype=0 start=0 end=0 restore="
        + "00" * 20,
    ),
    (
        "wire",
        18,
        "p ok=0 errpos=12 left=0 shortcut=0 offline=0 rf=0 users=- excl=- stype=0 start=0 end=0 restore="
        + "00" * 20,
    ),
    (
        "wire",
        19,
        "p ok=0 errpos=20 left=0 shortcut=0 offline=0 rf=0 users=- excl=- stype=0 start=0 end=0 restore="
        + "00" * 20,
    ),
    (
        "wire",
        21,
        "p ok=0 errpos=24 left=0 shortcut=0 offline=0 rf=0 users=7,0 excl=- stype=0 start=0 end=0 "
        "restore=00000000000000002000000002000000070000000000000000000000000000000000000000000000",
    ),
    (
        "wire",
        22,
        "p ok=0 errpos=16 left=0 shortcut=0 offline=0 rf=0 users=- excl=- stype=0 start=0 end=0 restore="
        + "00" * 20,
    ),
    (
        "wire",
        23,
        "p ok=0 errpos=20 left=0 shortcut=0 offline=0 rf=0 users=- excl=- stype=2 start=0 end=0 "
        "restore=0000000000000000000000000000000002000000",
    ),
    ("wire", 26, "ps ok=1 errpos=-1 left=0 stype=0 start=0 end=0 restore=0000000000000000"),
    ("wire", 30, "ps ok=0 errpos=4 left=0 stype=0 start=0 end=0 restore=0000000000000000"),
    ("wire", 31, "ps ok=0 errpos=8 left=0 stype=5 start=0 end=0 restore=0000000005000000"),
    ("wire", 32, "ps ok=0 errpos=12 left=0 stype=5 start=7 end=0 restore=010000000500000007000000"),
    ("wire", 34, "ps ok=1 errpos=-1 left=0 stype=5 start=0 end=0 restore=0000000005000000"),
    ("wire", 36, "ps ok=0 errpos=0 left=0 stype=0 start=0 end=0 restore=0000000000000000"),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the four constructors, get_business_away_message_settings_object, "
    "get_input_business_away_message, get_business_away_message_schedule_object, "
    "get_input_business_away_message_schedule and add_dependencies need a live Td",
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


def parse_msg_line(line: str):
    _, shortcut, offline, rf, nu, rest = line.split(" ", 5)
    tokens = rest.split(" ")
    count = int(nu.split("=")[1])
    users = tokens[:count]
    nx = int(tokens[count].split("=")[1])
    excluded = tokens[count + 1 : count + 1 + nx]
    tail = tokens[count + 1 + nx :]
    return {
        "shortcut": int(shortcut.split("=")[1]),
        "offline": int(offline.split("=")[1]),
        "rf": int(rf.split("=")[1]),
        "users": users,
        "excluded": excluded,
        "rest": tail,
    }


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

    # Prediction 1: every `msg` byte string equals the Python-built wire.
    for index, spec in enumerate(MSG_SPECS):
        tokens = spec.split(" ")
        shortcut = int(tokens[1])
        offline = int(tokens[2])
        rf = int(tokens[3])
        count = int(tokens[4])
        users = tuple(int(t) for t in tokens[5 : 5 + count])
        nx = int(tokens[5 + count])
        excluded = tuple(int(t) for t in tokens[6 + count : 6 + count + nx])
        tail = tokens[6 + count + nx :]
        expected = hexs(
            message_wire(offline, shortcut, rf, users, excluded, int(tail[0]), int(tail[1]), int(tail[2]))
        )
        row = rows[index]
        if row.startswith("msg len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: msg bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: every `sched` byte string equals the Python-built wire.
    offset = len(MSG_SPECS)
    for index, spec in enumerate(SCHED_SPECS):
        tokens = spec.split(" ")
        expected = hexs(schedule_wire(int(tokens[1]), int(tokens[2]), int(tokens[3])))
        row = rows[offset + index]
        if row.startswith("sched len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{offset + index}]: sched bytes disagree {row!r} != {expected!r}")
            ok = False

    # Prediction 3: the default message is 20 zero bytes, the default schedule 8.
    if rows[0] != "msg len=20 bytes=" + "00" * 20:
        print(f"CHECK FAIL wire[0]: default message is not 20 zero bytes {rows[0]!r}")
        ok = False
    if rows[offset] != "sched len=8 bytes=" + "00" * 8:
        print(f"CHECK FAIL wire[{offset}]: default schedule is not 8 zero bytes {rows[offset]!r}")
        ok = False

    # Prediction 4: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not (row.startswith("p ") or row.startswith("ps ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 5: in every restore the schedule flags are exactly the nonzero
    # dates and the recipient list bits match the list emptiness; no unknown
    # bits survive.
    for index, row in enumerate(rows):
        if row.startswith("p "):
            data = bytes.fromhex(field(row, "restore"))
            if int.from_bytes(data[0:4], "little") & ~1:
                print(f"CHECK FAIL wire[{index}]: message restore sets an unknown bit {row!r}")
                ok = False
            pos = 8
            rflags = int.from_bytes(data[pos : pos + 4], "little")
            pos += 4
            if rflags & ~0x7F:
                print(f"CHECK FAIL wire[{index}]: recipients restore sets an unknown bit {row!r}")
                ok = False
            count = int.from_bytes(data[pos : pos + 4], "little") if rflags & 0x20 else 0
            pos += 4 + 8 * count if rflags & 0x20 else 0
            xcount = int.from_bytes(data[pos : pos + 4], "little") if rflags & 0x40 else 0
            pos += 4 + 8 * xcount if rflags & 0x40 else 0
            if (rflags & 0x20 != 0) != (count != 0) or (rflags & 0x40 != 0) != (xcount != 0):
                print(f"CHECK FAIL wire[{index}]: recipients list bits disagree {row!r}")
                ok = False
            sflags = int.from_bytes(data[pos : pos + 4], "little")
            pos += 4
            if sflags & ~3:
                print(f"CHECK FAIL wire[{index}]: schedule restore sets an unknown bit {row!r}")
                ok = False
            pos += 4  # type_
            if sflags & 1:
                pos += 4
            if sflags & 2:
                pos += 4
            if pos != len(data):
                print(f"CHECK FAIL wire[{index}]: message restore length disagrees {row!r}")
                ok = False
        elif row.startswith("ps "):
            data = bytes.fromhex(field(row, "restore"))
            flags = int.from_bytes(data[0:4], "little")
            if flags & ~3:
                print(f"CHECK FAIL wire[{index}]: schedule restore sets an unknown bit {row!r}")
                ok = False
            pos = 8 + (4 if flags & 1 else 0) + (4 if flags & 2 else 0)
            if pos != len(data):
                print(f"CHECK FAIL wire[{index}]: schedule restore length disagrees {row!r}")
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
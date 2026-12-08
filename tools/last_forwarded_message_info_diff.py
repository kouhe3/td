"""Judge `td::LastForwardedMessageInfo`: C++ oracle vs Rust.

    uv run python tools/last_forwarded_message_info_diff.py
    uv run python tools/last_forwarded_message_info_diff.py --selftest
    uv run python tools/last_forwarded_message_info_diff.py --dump

The oracle is `tools/fixtures/last_forwarded_message_info_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair and the `validate()` tail of `parse`
(`td/telegram/MessageForwardInfo.hpp:18-56`):

  * a `uint32` flag word with four bits in this order: `sender_dialog_id_`
    valid, `sender_name_` non-empty, `date_ > 0`, `is_outgoing_` (the one real
    flag, no payload);
  * `dialog_id_` (int64) and `message_id_` (int64) always follow, then the
    conditional payload in the same field order: sender (int64), name (TL
    string), date (int32); the default object is 20 bytes;
  * `parse` runs `validate()` after reading: mismatched dialog/message
    validity, an invalid non-zero sender, or a sender/name without a positive
    date resets the whole object to `{}` -- not an error, but a 20-zero-byte
    restore;
  * no `CHECK` on the wire, so no abort pair.

Criteria:

  (a) narration line by line over one fixed case: eight `st` shapes (default,
      a user dialog with a server message, the full row, outgoing alone, a chat
      dialog with a type-1 message, a negative date, invalid ids written as-is,
      a 300-byte name) and twenty-five `p` shapes (the default object, the reset
      on each of the three conditions, the boundary `DialogId`/`MessageId`
      values, flag flips where the wire bit disagrees with the value, an
      unknown flag bit above bit 3, truncation at every field, trailing bytes
      and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 20 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore equals `store(validate(printed fields))`, and every
      row the model resets restores to 20 zero bytes.

Unmeasured (printed below): `is_empty`, `hide_sender_if_needed`,
`add_dependencies`, `add_min_user_ids`, `add_min_channel_ids`,
`get_forward_source_object`, the `MessageForwardInfo` wrapper and the
comparison/streaming operators need `Td`/`Dependencies`/runtime state.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/last_forwarded_message_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/last_forwarded_message_info_probe.exe"
WORK = REPO / "work" / "last_forwarded_message_info"

INT32_MAX = (1 << 31) - 1
INT32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)

# `DialogId` ranges (`DialogId.cpp:20-50`, recorded in F591).
MAX_USER_ID = (1 << 40) - 1
MAX_CHAT_ID = 999999999999
MAX_CHANNEL_ID = 1000000000000 - (1 << 31)
MAX_MONOFORUM_CHANNEL_ID = 3000000000000
ZERO_SECRET_CHAT_ID = -2000000000000
ZERO_CHANNEL_ID = -1000000000000

# `MessageId::is_valid()` (`MessageId.cpp:115-124`).
MSG_SERVER_ID_SHIFT = 20
MSG_FULL_TYPE_MASK = (1 << MSG_SERVER_ID_SHIFT) - 1
MSG_TYPE_MASK = (1 << 3) - 1
MSG_MAX = ((1 << 31) - 1) << MSG_SERVER_ID_SHIFT


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        head = bytes([size])
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
    else:
        head = bytes([255, size & 255, (size >> 8) & 255, (size >> 16) & 255, (size >> 24) & 255, 0, 0, 0])
    body = head + data
    return body + b"\x00" * (-len(body) % 4)


def dialog_valid(dialog: int) -> bool:
    if dialog < 0:
        if -MAX_CHAT_ID <= dialog:
            return True
        if ZERO_CHANNEL_ID - MAX_CHANNEL_ID <= dialog and dialog != ZERO_CHANNEL_ID:
            return True
        if ZERO_SECRET_CHAT_ID + INT32_MIN <= dialog and dialog != ZERO_SECRET_CHAT_ID:
            return True
        return ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID <= dialog
    return 0 < dialog <= MAX_USER_ID


def message_valid(message: int) -> bool:
    if message <= 0 or message > MSG_MAX:
        return False
    if (message & MSG_FULL_TYPE_MASK) == 0:
        return True
    return (message & MSG_TYPE_MASK) in (1, 2)


def reset_by_validate(dialog: int, message: int, sender: int, name: bytes, date: int) -> bool:
    if dialog_valid(dialog) != message_valid(message):
        return True
    if sender != 0 and not dialog_valid(sender):
        return True
    return (sender != 0 or bool(name)) and date <= 0


def info_wire(dialog: int, message: int, sender: int, name: bytes, date: int, outgoing: bool) -> bytes:
    flags = 0
    if dialog_valid(sender):
        flags |= 1
    if name:
        flags |= 2
    if date > 0:
        flags |= 4
    if outgoing:
        flags |= 8
    data = le32(flags) + le64(dialog) + le64(message)
    if dialog_valid(sender):
        data += le64(sender)
    if name:
        data += tl_string(name)
    if date > 0:
        data += le32(date)
    return data


def validated_wire(dialog: int, message: int, sender: int, name: bytes, date: int, outgoing: bool) -> bytes:
    if reset_by_validate(dialog, message, sender, name, date):
        return info_wire(0, 0, 0, b"", 0, False)
    return info_wire(dialog, message, sender, name, date, outgoing)


LONG_NAME = b"n" * 300

# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 - 0 0",  # default object
    "st 123456789 1048576 0 - 0 0",  # user dialog and server message
    "st 123456789 1048576 -1001234567890 6e616d65 1700000000 1",  # full row
    "st 0 0 0 - 0 1",  # the real outgoing flag alone
    "st -999999999999 9 -1001234567890 - 5 0",  # chat dialog, type-1 message, sender chat
    "st 0 0 0 - -5 0",  # negative date: bit2 stays clear
    "st 2199023255552 3 0 - 0 0",  # invalid ids are written as-is
    f"st 0 0 0 {LONG_NAME.hex()} 7 0",  # 300-byte name takes the fe prefix
]

# Raw wires the probe parses.
P_WIRES = [
    le32(0) + le64(0) + le64(0),  # default object: 20 zero bytes
    le32(0) + le64(0),  # truncated before the message id -> errpos 12
    le32(0) + le64(123456789) + le64(1048576),  # valid pair, no reset
    le32(0) + le64(123456789) + le64(0),  # dialog valid, message invalid -> reset
    le32(0) + le64(0) + le64(1048576),  # dialog invalid, message valid -> reset
    le32(7)
    + le64(123456789)
    + le64(1048576)
    + le64(-1001234567890)
    + tl_string(b"name")
    + le32(1700000000),  # full row
    le32(1) + le64(0) + le64(0) + le64(1 << 41),  # sender not a valid dialog -> reset
    le32(2) + le64(0) + le64(0) + tl_string(b"name"),  # name without a date -> reset
    le32(5) + le64(0) + le64(0) + le64(-1001234567890) + le32(7),  # sender with a date: kept
    le32(8) + le64(0) + le64(0),  # outgoing alone: no reset
    le32(4) + le64(0) + le64(0) + le32(-5),  # negative date survives, bit2 flips off
    le32(1) + le64(0) + le64(0) + le64(0),  # sender bit set with a zero value: bit0 flips off
    le32(0x10) + le64(0) + le64(0),  # bit above the fourth -> errpos 4, no early return
    le32(0) + le64(123456789),  # truncated after the dialog id -> errpos 12
    le32(0) + le64(0) + le64(0) + le32(0),  # trailing bytes -> errpos 20
    b"",  # empty wire -> errpos 0
    le32(0) + le64(ZERO_CHANNEL_ID) + le64(0),  # -1e12 is a valid secret chat id, message 0 is not -> reset
    le32(0) + le64(ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID) + le64(0),  # channel valid vs 0 -> reset
    le32(0) + le64(ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID - 1) + le64(0),  # both invalid: kept
    le32(0) + le64(123456789) + le64(MSG_MAX),  # message id ceiling is valid
    le32(0) + le64(123456789) + le64(MSG_MAX + 1),  # one past the ceiling -> reset
    le32(0) + le64(123456789) + le64(9),  # low bits 1: a yet-unsent id is valid
    le32(0) + le64(123456789) + le64(3),  # low bits 3: invalid -> reset
    le32(5) + le64(0) + le64(0) + le64(ZERO_CHANNEL_ID) + le32(7),  # -1e12 is a valid secret chat id: kept
    le32(6) + le64(0) + le64(0) + tl_string(LONG_NAME) + le32(5),  # fe-prefixed name with a date
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=20 bytes=" + "00" * 20),
    ("wire", 1, "st len=20 bytes=0000000015cd5b07000000000000100000000000"),
    (
        "wire",
        2,
        "st len=40 bytes=0f00000015cd5b070000000000001000000000002eedc4e116ffffff046e616d6500000000f15365",
    ),
    ("wire", 3, "st len=20 bytes=08000000" + "00" * 16),
    ("wire", 4, "st len=32 bytes=0500000001f05a2b17ffffff09000000000000002eedc4e116ffffff05000000"),
    ("wire", 5, "st len=20 bytes=" + "00" * 20),
    (
        "wire",
        7,
        "st len=328 bytes=06000000" + "00" * 16 + "fe2c0100" + "6e" * 300 + "07000000",
    ),
    (
        "wire",
        8,
        "p ok=1 errpos=-1 left=0 dialog=0 message=0 sender=0 name=- date=0 outgoing=0 restore=" + "00" * 20,
    ),
    (
        "wire",
        9,
        "p ok=0 errpos=12 left=0 dialog=0 message=0 sender=0 name=- date=0 outgoing=0 restore=" + "00" * 20,
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 dialog=0 message=0 sender=0 name=- date=0 outgoing=0 restore=" + "00" * 20,
    ),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 dialog=123456789 message=1048576 sender=-1001234567890 name=6e616d65 "
        "date=1700000000 outgoing=0 "
        "restore=0700000015cd5b070000000000001000000000002eedc4e116ffffff046e616d6500000000f15365",
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 dialog=0 message=0 sender=-1001234567890 name=- date=7 outgoing=0 "
        "restore=05000000000000000000000000000000000000002eedc4e116ffffff07000000",
    ),
    (
        "wire",
        18,
        "p ok=1 errpos=-1 left=0 dialog=0 message=0 sender=0 name=- date=-5 outgoing=0 restore=" + "00" * 20,
    ),
    (
        "wire",
        20,
        "p ok=0 errpos=4 left=0 dialog=0 message=0 sender=0 name=- date=0 outgoing=0 restore=" + "00" * 20,
    ),
    (
        "wire",
        23,
        "p ok=0 errpos=0 left=0 dialog=0 message=0 sender=0 name=- date=0 outgoing=0 restore=" + "00" * 20,
    ),
    (
        "wire",
        26,
        "p ok=1 errpos=-1 left=0 dialog=-4000000000001 message=0 sender=0 name=- date=0 outgoing=0 "
        "restore=00000000ffbf6bad5cfcffff0000000000000000",
    ),
    (
        "wire",
        27,
        "p ok=1 errpos=-1 left=0 dialog=123456789 message=2251799812636672 sender=0 name=- date=0 outgoing=0 "
        "restore=0000000015cd5b07000000000000f0ffffff0700",
    ),
    (
        "wire",
        31,
        "p ok=1 errpos=-1 left=0 dialog=0 message=0 sender=-1000000000000 name=- date=7 outgoing=0 "
        "restore=050000000000000000000000000000000000000000f05a2b17ffffff07000000",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: is_empty, hide_sender_if_needed, add_dependencies, add_min_user_ids, "
    "add_min_channel_ids, get_forward_source_object and the MessageForwardInfo wrapper need "
    "Td/Dependencies/runtime state",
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


def hex_or_empty(text: str) -> bytes:
    return b"" if text == "-" else bytes.fromhex(text)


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
        expected = hexs(
            info_wire(
                int(tokens[1]),
                int(tokens[2]),
                int(tokens[3]),
                hex_or_empty(tokens[4]),
                int(tokens[5]),
                tokens[6] == "1",
            )
        )
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 20 zero bytes.
    if rows[0] != "st len=20 bytes=" + "00" * 20:
        print(f"CHECK FAIL wire[0]: default object is not 20 zero bytes {rows[0]!r}")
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

    # Predictions 4 and 5: every restore equals the validate-and-store model of
    # its printed fields, and every row the model resets restores to 20 zero bytes.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        dialog = int(field(row, "dialog"))
        message = int(field(row, "message"))
        sender = int(field(row, "sender"))
        name = hex_or_empty(field(row, "name"))
        date = int(field(row, "date"))
        outgoing = field(row, "outgoing") == "1"
        expected = validated_wire(dialog, message, sender, name, date, outgoing)
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
            ok = False
        if reset_by_validate(dialog, message, sender, name, date) and field(row, "restore") != "00" * 20:
            print(f"CHECK FAIL wire[{index}]: the model resets but the restore is not 20 zero bytes {row!r}")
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
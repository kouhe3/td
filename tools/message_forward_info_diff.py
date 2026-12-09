"""Judge `td::MessageForwardInfo`: C++ oracle vs Rust.

    uv run python tools/message_forward_info_diff.py
    uv run python tools/message_forward_info_diff.py --selftest
    uv run python tools/message_forward_info_diff.py --dump

The oracle is `tools/fixtures/message_forward_info_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/MessageForwardInfo.hpp:68-104`), composed from the
already judged `MessageOrigin` (`MessageOrigin.hpp:16-67`, F496/F497) and
`LastForwardedMessageInfo` (`MessageForwardInfo.hpp:18-62`, F623/F624) wires:

  * a `uint32` flag word with three bits in this order: `is_imported_` (the one
    real flag, no payload), `!last_message_info_.is_empty()` (six fields all
    equal to the default; `is_outgoing_` alone makes it non-empty) and
    `!psa_type_.empty()`;
  * the origin wire follows unconditionally (its own five derived bits and
    payload), then the `int32` date, then the nested last-message row when bit1
    is set, then the psa type (TL string) when bit2 is set; the default object
    is twelve bytes;
  * the outer `parse` has no `validate()`, but the nested one keeps its
    `validate()`: an inconsistent nested row is stored with bit1 set and parsed
    back as `{}`, so the restore loses bit1 -- `ok` stays true;
  * the nested `MessageOrigin::parse` keeps its channel `CHECK`: a non-channel
    or truncated sender dialog aborts through the wrapper.

Criteria:

  (a) narration line by line over one fixed case: ten `st` shapes (default, a
      full origin, the imported flag alone, a full nested row, an outgoing-only
      nested row, an inconsistent nested row that store writes verbatim, a
      300-byte psa type, negative dates and ids, everything at once, and the
      chat-origin wire that only `store` accepts) and twenty-three `p`/`pv`
      shapes (twenty-two `p` plus one `pv 32`: the default object, truncations,
      unknown bits in all three flag words, the nested reset, an empty psa
      string, trailing bytes, an empty wire, and the `int32` user branch);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) two abort pairs: `--check p` with a chat origin sender and with a
      truncated sender dialog, both sides must die with empty stdout;
  (d) `--selftest`: hand-pinned cells plus four derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 12 zero bytes, `ok` iff `errpos == -1` with nothing
      left over, and every restore equals `store(printed fields)` with the
      outer bit1 recomputed from the validated nested row.

Unmeasured (printed below): the constructors, `operator==`/`operator<<`,
`get_message_forward_info`, `get_message_forward_info_object`,
`get_message_import_info_object`, `copy_message_forward_info`,
`add_dependencies` and the hidden-sender helpers need `Td`/`Dependencies`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/message_forward_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/message_forward_info_probe.exe"
WORK = REPO / "work" / "message_forward_info"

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

CHANNEL = -1001234567890
USER = 123456789
SERVER_MSG = 1048576

DEFAULT_LAST = (0, 0, 0, b"", 0, False)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    length = len(data)
    if length < 254:
        header = bytes([length])
    else:
        header = b"\xfe" + length.to_bytes(3, "little")
    pad = (-(len(header) + length)) % 4
    return header + data + b"\x00" * pad


def user_valid(user: int) -> bool:
    return 0 < user <= MAX_USER_ID


def dialog_valid(dialog: int) -> bool:
    if dialog < 0:
        if -MAX_CHAT_ID <= dialog:
            return True
        if ZERO_CHANNEL_ID - MAX_CHANNEL_ID <= dialog and dialog != ZERO_CHANNEL_ID:
            return True
        if ZERO_SECRET_CHAT_ID + (-(1 << 31)) <= dialog and dialog != ZERO_SECRET_CHAT_ID:
            return True
        return ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID <= dialog
    return 0 < dialog <= MAX_USER_ID


def message_valid(message: int) -> bool:
    if message <= 0 or message > MSG_MAX:
        return False
    if message & MSG_FULL_TYPE_MASK == 0:
        return True
    message_type = message & MSG_TYPE_MASK
    return message_type in (1, 2)


def origin_wire(user: int, dialog: int, message: int, sig: bytes, name: bytes) -> bytes:
    flags = 0
    if user_valid(user):
        flags |= 1
    if dialog_valid(dialog):
        flags |= 2
    if message_valid(message):
        flags |= 4
    if sig:
        flags |= 8
    if name:
        flags |= 16
    data = le32(flags)
    if user_valid(user):
        data += le64(user)
    if dialog_valid(dialog):
        data += le64(dialog)
    if message_valid(message):
        data += le64(message)
    if sig:
        data += tl_string(sig)
    if name:
        data += tl_string(name)
    return data


def last_wire(dialog: int, message: int, sender: int, name: bytes, date: int, outgoing: bool) -> bytes:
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


def forward_wire(origin: tuple, date: int, last: tuple, psa: bytes, imported: bool) -> bytes:
    nonempty = last != DEFAULT_LAST
    flags = (1 if imported else 0) | (2 if nonempty else 0) | (4 if psa else 0)
    data = le32(flags) + origin_wire(*origin) + le32(date)
    if nonempty:
        data += last_wire(*last)
    if psa:
        data += tl_string(psa)
    return data


LONG_PSA = b"p" * 300

# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 - - 0 0 0 0 - 0 0 - 0",  # default object
    "st 123456789 -1001234567890 1048576 736967 6e616d65 1700000000 0 0 0 - 0 0 - 0",  # full origin
    "st 0 0 0 - - 0 0 0 0 - 0 0 - 1",  # the real imported flag alone
    "st 0 0 0 - - 0 123456789 1048576 -1001234567890 6e616d65 1700000000 1 - 0",  # full nested row
    "st 0 0 0 - - 0 0 0 0 - 0 1 - 0",  # outgoing-only nested row is not empty
    "st 0 0 0 - - 0 123456789 0 0 - 0 0 - 0",  # inconsistent nested row: store writes it
    f"st 0 0 0 - - 0 0 0 0 - 0 0 {LONG_PSA.hex()} 0",  # 300-byte psa type takes the fe prefix
    "st -5 -5 9 - - -7 -5 -5 -5 - 5 0 - 0",  # invalid ids and a negative date
    "st 123456789 -1001234567890 1048576 736967 6e616d65 1700000000 123456789 1048576 -1001234567890 6c6e 1600000000 1 707361 1",
    "st 0 -5 0 - - 0 0 0 0 - 0 0 - 0",  # chat origin: store accepts, parse aborts
]

# Raw wires the probe parses.
P_WIRES = [
    le32(0) + le32(0) + le32(0),  # default object: 12 zero bytes
    le32(0) + le32(0),  # truncated before the date -> errpos 8
    le32(8) + le32(0) + le32(0),  # outer bit above the third -> errpos 4, no early return
    le32(1) + le32(0) + le32(7),  # imported alone
    le32(0) + origin_wire(2, CHANNEL, SERVER_MSG, b"hi", b"a") + le32(1700000000),  # full origin
    le32(0) + origin_wire(1 << 41, 0, 0, b"", b"") + le32(0),  # invalid ids are dropped on restore
    le32(2) + le32(0) + le32(0) + last_wire(USER, 0, 0, b"", 0, False),  # nested validate drops bit1
    le32(2) + le32(0) + le32(0) + last_wire(0, 0, 0, b"", 0, True),  # outgoing-only nested row survives
    le32(2) + le32(0) + le32(0),  # bit1 set, nested wire missing -> zeros, bit1 dropped
    le32(4) + le32(0) + le32(0) + tl_string(b""),  # empty psa string -> bit2 dropped on restore
    le32(4) + le32(0) + le32(0) + tl_string(LONG_PSA),  # fe-prefixed psa type
    le32(7)
    + origin_wire(2, CHANNEL, SERVER_MSG, b"hi", b"a")
    + le32(-5)
    + last_wire(USER, SERVER_MSG, CHANNEL, b"n", 1700000000, True)
    + tl_string(b"psa"),  # every bit and every segment at once
    le32(0) + le32(0) + le32(-7),  # negative date survives
    le32(0) + le32(0) + le32(0) + b"\x00",  # trailing byte -> errpos 12
    b"",  # empty wire -> errpos 0
    le32(8) + origin_wire(2, CHANNEL, SERVER_MSG, b"", b"") + le32(0),  # unknown outer bit with payload
    le32(0) + le32(0x20) + le32(0),  # unknown origin bit -> errpos 8
    le32(2) + le32(0) + le32(0) + le32(0x10) + le64(0) + le64(0),  # unknown nested bit -> errpos 16
    le32(2) + le32(0) + le32(0) + le32(1) + le64(0) + le64(0) + le64(0),  # sender bit with zero: dropped
    le32(2) + le32(0) + le32(0) + le32(6) + le64(0) + le64(0) + tl_string(b"n") + le32(-5),  # name + negative date resets
    le32(0) + le32(0) + b"\x00\x00",  # truncated inside the date -> errpos 8
    le32(0) + le32(0) + le32(0) + tl_string(b"x"),  # psa bytes without bit2 -> trailing -> errpos 12
]

P_LINES = [f"p {hexs(data)}" for data in P_WIRES]
P_LINES.append(f"pv 32 {hexs(le32(1) + le32(1) + le32(USER) + le32(0))}")  # nested UserId takes its int32 branch

WIRE = ["# st"] + ST_SPECS + ["# p"] + P_LINES

CASES = [("wire", WIRE)]

CHECK_CASES = [
    hexs(le32(0) + le32(2) + le64(-5)),  # origin sender is a chat: CHECK(type == Channel)
    hexs(le32(0) + le32(2)),  # truncated sender dialog reads zero: same CHECK
]

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=" + "00" * 12),
    (
        "wire",
        1,
        "st len=48 bytes=000000001f00000015cd5b07000000002eedc4e116ffffff000010000000000003736967046e616d6500000000f15365",
    ),
    (
        "wire",
        4,
        "st len=32 bytes=0200000000000000000000000800000000000000000000000000000000000000",
    ),
    (
        "wire",
        8,
        "st len=88 bytes=070000001f00000015cd5b07000000002eedc4e116ffffff000010000000000003736967046e616d6500000000f153650f00000015cd5b070000000000001000000000002eedc4e116ffffff026c6e0000105e5f03707361",
    ),
    ("wire", 9, "st len=20 bytes=0000000002000000fbffffffffffffff00000000"),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 uid=0 odlg=0 omid=0 osig=- oname=- date=0 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=0 psa=- imported=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 uid=0 odlg=0 omid=0 osig=- oname=- date=0 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=0 psa=- imported=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        17,
        "p ok=1 errpos=-1 left=0 uid=0 odlg=0 omid=0 osig=- oname=- date=0 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=1 psa=- imported=0 restore=0200000000000000000000000800000000000000000000000000000000000000",
    ),
    (
        "wire",
        19,
        "p ok=1 errpos=-1 left=0 uid=0 odlg=0 omid=0 osig=- oname=- date=0 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=0 psa=- imported=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        21,
        "p ok=1 errpos=-1 left=0 uid=2 odlg=-1001234567890 omid=1048576 osig=6869 oname=61 date=-5 ldlg=123456789 lmsg=1048576 lsender=-1001234567890 lname=6e ldate=1700000000 lout=1 psa=707361 imported=1 restore=070000001f00000002000000000000002eedc4e116ffffff00001000000000000268690001610000fbffffff0f00000015cd5b070000000000001000000000002eedc4e116ffffff016e000000f1536503707361",
    ),
    (
        "wire",
        22,
        "p ok=1 errpos=-1 left=0 uid=0 odlg=0 omid=0 osig=- oname=- date=-7 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=0 psa=- imported=0 restore=0000000000000000f9ffffff",
    ),
    (
        "wire",
        27,
        "p ok=0 errpos=16 left=0 uid=0 odlg=0 omid=0 osig=- oname=- date=0 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=0 psa=- imported=0 restore=000000000000000000000000",
    ),
    (
        "wire",
        32,
        "p ok=1 errpos=-1 left=0 uid=123456789 odlg=0 omid=0 osig=- oname=- date=0 ldlg=0 lmsg=0 lsender=0 lname=- ldate=0 lout=0 psa=- imported=1 restore=010000000100000015cd5b070000000000000000",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_LINES)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the constructors, the comparison/streaming operators, "
    "get_message_forward_info(_object), get_message_import_info_object, "
    "copy_message_forward_info, add_dependencies and hide_sender_if_needed "
    "need a live Td or Dependencies",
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


def run_check(exe: Path, wire: str, env: dict):
    proc = subprocess.run(
        [str(exe), "--check", "p", wire],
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


def spec_fields(spec: str):
    tokens = spec.split(" ")
    origin = (int(tokens[1]), int(tokens[2]), int(tokens[3]), hex_or_empty(tokens[4]), hex_or_empty(tokens[5]))
    date = int(tokens[6])
    last = (int(tokens[7]), int(tokens[8]), int(tokens[9]), hex_or_empty(tokens[10]), int(tokens[11]), tokens[12] == "1")
    return origin, date, last, hex_or_empty(tokens[13]), tokens[14] == "1"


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
        expected = hexs(forward_wire(*spec_fields(spec)))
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

    # Prediction 4: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        origin = (
            int(field(row, "uid")),
            int(field(row, "odlg")),
            int(field(row, "omid")),
            hex_or_empty(field(row, "osig")),
            hex_or_empty(field(row, "oname")),
        )
        date = int(field(row, "date"))
        last = (
            int(field(row, "ldlg")),
            int(field(row, "lmsg")),
            int(field(row, "lsender")),
            hex_or_empty(field(row, "lname")),
            int(field(row, "ldate")),
            field(row, "lout") == "1",
        )
        psa = hex_or_empty(field(row, "psa"))
        imported = field(row, "imported") == "1"
        expected = forward_wire(origin, date, last, psa, imported)
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {hexs(expected)!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def dump(cpp_lines: dict[str, list[str]]) -> None:
    for index, row in enumerate(cpp_lines.get("wire", [])):
        print(f"[{index}] {row}")


def check_abort_pairs(args, env) -> bool:
    for wire in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), wire, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), wire, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {wire}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {wire} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {wire}: both aborted (oracle rc={cpp_rc:#x} rust rc={rs_rc})")
    return True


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

    if not args.dump and not check_abort_pairs(args, env):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td::StoryForwardInfo`: C++ oracle vs Rust.

    uv run python tools/story_forward_info_diff.py
    uv run python tools/story_forward_info_diff.py --selftest
    uv run python tools/story_forward_info_diff.py --dump

The oracle is `tools/fixtures/story_forward_info_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`td/telegram/StoryForwardInfo.hpp:17-56`):

  * a `uint32` flag word with four bits in this order: the dialog id is valid,
    `story_id > 0`, the sender name is non-empty, and `is_modified` (the one
    real flag, no payload);
  * the conditional payload follows in the same field order: `dialog_id`
    (int64), `story_id` (int32) and the name (TL string); the default object is
    four zero bytes;
  * there is no parse tail: no `validate()`, no recompute, no versioned field,
    no `CHECK`, so nothing aborts and nothing is reset;
  * the flags are derived on every store, so a crafted wire whose bit0/bit1
    disagrees with its value parses cleanly and loses the bit on restore.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (the default
      object, the dialog plus story pair, everything, the name alone, the real
      flag alone, the int32 story ceiling, an invalid dialog id and a negative
      story id written as-is, a 300-byte name) and fourteen `p` shapes (the
      default, full rows, each single payload, the flag flips on an invalid
      dialog and on a non-positive story, the secret-chat boundary, an unknown
      bit above the fourth, a short dialog fetch at offset 4, truncation after the
      dialog, a truncated string header, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus four derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, and every restore equals the store model of its printed fields.

Unmeasured (printed below): the object face (`hide_sender_if_needed`,
`add_dependencies`, `get_story_repost_info_object`, the telegram_api
constructor and the comparison/printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/story_forward_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/story_forward_info_probe.exe"
WORK = REPO / "work" / "story_forward_info"

INT32_MAX = (1 << 31) - 1
INT32_MIN = -(1 << 31)

# `DialogId` ranges (`DialogId.cpp:20-50`, recorded in F591 and refined by F624).
MAX_USER_ID = (1 << 40) - 1
MAX_CHAT_ID = 999999999999
MAX_CHANNEL_ID = 1000000000000 - (1 << 31)
MAX_MONOFORUM_CHANNEL_ID = 3000000000000
ZERO_SECRET_CHAT_ID = -2000000000000
ZERO_CHANNEL_ID = -1000000000000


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


def forward_wire(dialog: int, story: int, name: bytes, modified: bool) -> bytes:
    flags = 0
    if dialog_valid(dialog):
        flags |= 1
    if story > 0:
        flags |= 2
    if name:
        flags |= 4
    if modified:
        flags |= 8
    data = le32(flags)
    if dialog_valid(dialog):
        data += le64(dialog)
    if story > 0:
        data += le32(story)
    if name:
        data += tl_string(name)
    return data


LONG_NAME = b"n" * 300

# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 - 0",  # the default object: four zero bytes
    "st 123456789 7 - 0",  # a user dialog and a story id
    "st 123456789 7 6e616d65 1",  # every field
    "st 0 0 6e616d65 0",  # the name alone
    "st 0 0 - 1",  # the real is_modified flag alone
    "st -1001234567890 2147483647 61 1",  # a chat dialog and the int32 story ceiling
    "st 2199023255552 0 - 0",  # an invalid dialog id is written as-is
    "st 0 -3 - 0",  # a negative story id is written as-is
    f"st 123456789 7 {LONG_NAME.hex()} 0",  # 300-byte name takes the fe prefix
]

# Raw wires the probe parses.
P_WIRES = [
    le32(0),  # the default: four zero bytes
    le32(0xf) + le64(123456789) + le32(7) + tl_string(b"name"),  # every bit
    le32(1) + le64(123456789),  # the dialog alone
    le32(1) + le64(1 << 41),  # a positive id past MAX_USER_ID: bit0 flips off
    le32(2) + le32(0),  # story 0: bit1 flips off
    le32(2) + le32(-3),  # a negative story id: bit1 flips off
    le32(8),  # is_modified alone
    le32(0x10) + le32(0),  # an unknown bit above the fourth -> errpos 4
    le32(1) + le32(0),  # the dialog wants 8 bytes, only 4 follow -> errpos 4 (the fetch start)
    le32(3) + le64(7),  # dialog present, story missing -> errpos 12
    le32(3) + le64(7) + le32(1) + le32(0),  # trailing bytes -> errpos 16
    le32(4) + bytes([5]) + b"ab",  # a truncated string header -> errpos 4
    b"",  # empty wire -> errpos 0
    le32(1) + le64(ZERO_CHANNEL_ID),  # -1e12 is a valid secret chat id: kept
    le32(1) + le64(ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID - 1),  # out of range: bit0 flips off
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    ("wire", 1, "st len=16 bytes=0300000015cd5b070000000007000000"),
    ("wire", 2, "st len=24 bytes=0f00000015cd5b070000000007000000046e616d65000000"),
    ("wire", 3, "st len=12 bytes=04000000046e616d65000000"),
    ("wire", 4, "st len=4 bytes=08000000"),
    ("wire", 5, "st len=20 bytes=0f0000002eedc4e116ffffffffffff7f01610000"),
    ("wire", 6, "st len=4 bytes=00000000"),
    ("wire", 7, "st len=4 bytes=00000000"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 dialog=0 story=0 name=- modified=0 restore=00000000"),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 dialog=123456789 story=7 name=6e616d65 modified=1 "
        "restore=0f00000015cd5b070000000007000000046e616d65000000",
    ),
    ("wire", 12, "p ok=1 errpos=-1 left=0 dialog=2199023255552 story=0 name=- modified=0 restore=00000000"),
    ("wire", 13, "p ok=1 errpos=-1 left=0 dialog=0 story=0 name=- modified=0 restore=00000000"),
    ("wire", 17, "p ok=0 errpos=4 left=0 dialog=0 story=0 name=- modified=0 restore=00000000"),
    (
        "wire",
        18,
        "p ok=0 errpos=12 left=0 dialog=7 story=0 name=- modified=0 restore=010000000700000000000000",
    ),
    (
        "wire",
        19,
        "p ok=0 errpos=16 left=0 dialog=7 story=1 name=- modified=0 "
        "restore=03000000070000000000000001000000",
    ),
    (
        "wire",
        22,
        "p ok=1 errpos=-1 left=0 dialog=-1000000000000 story=0 name=- modified=0 "
        "restore=0100000000f05a2b17ffffff",
    ),
    ("wire", 23, "p ok=1 errpos=-1 left=0 dialog=-4000000000001 story=0 name=- modified=0 restore=00000000"),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: hide_sender_if_needed, add_dependencies, get_story_repost_info_object, the "
    "telegram_api constructor and the comparison/printers need a live Td",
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
        expected = hexs(forward_wire(int(tokens[1]), int(tokens[2]), hex_or_empty(tokens[3]), tokens[4] == "1"))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly four zero bytes.
    if rows[0] != "st len=4 bytes=" + "00" * 4:
        print(f"CHECK FAIL wire[0]: the default object is not four zero bytes {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` leaves nothing.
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
        expected = forward_wire(
            int(field(row, "dialog")),
            int(field(row, "story")),
            hex_or_empty(field(row, "name")),
            field(row, "modified") == "1",
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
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
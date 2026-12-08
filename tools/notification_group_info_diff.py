"""Judge `td::NotificationGroupInfo`: C++ oracle vs Rust.

    uv run python tools/notification_group_info_diff.py
    uv run python tools/notification_group_info_diff.py --selftest
    uv run python tools/notification_group_info_diff.py --dump

The oracle is `tools/fixtures/notification_group_info_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`NotificationGroupInfo.hpp:14-34`):

  * no flag word at all: `group_id_` (`NotificationGroupId`, int32),
    `last_notification_date_` (int32), `last_notification_id_`
    (`NotificationId`, int32), `max_removed_notification_id_`
    (`NotificationId`, int32), `max_removed_object_id_`
    (`NotificationObjectId`, int64);
  * `store` writes all five unconditionally (24 bytes);
  * `parse` reads the int64 only when
    `version >= Version::AddNotificationGroupInfoMaxRemovedMessageId` (19), so
    the version-18 layout is 16 bytes and trailing object-id bytes trip
    `fetch_end`; below the branch the member keeps its default 0;
  * `is_key_changed_` / `try_reuse_` are runtime flags, never stored.

The probe's `VersionedParser` shim supplies `parser.version()` from the script,
so both sides of the branch are judged at the exact boundary.

Criteria:

  (a) narration line by line over one fixed case: five `st` shapes (default,
      a real value set, negatives, the int32 extremes with the int64 extremes)
      and twelve `p` shapes (versions 0/17/18/19/20/61 both sides of the
      branch, a 24-byte wire at version 18, a 16-byte wire at 19, a partial
      int64, two truncations, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, `ok` iff
      `errpos == -1` with nothing left over, every restore is 24 bytes, a
      version-<19 ok row prints `object=0` and a zero tail, and a version->=19
      ok row restores the input wire verbatim.

Unmeasured (printed below): the runtime methods (`set_last_notification`,
`set_max_removed_notification_id`, `is_removed_notification*`,
`add_group_key_if_changed`, `get_reused_group_id`, `operator<<`), which need
`NotificationGroupKey` machinery and a live state, and the two unstored flags.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/notification_group_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/notification_group_info_probe.exe"
WORK = REPO / "work" / "notification_group_info"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)

OLD_VERSION = 18
NEW_VERSION = 19


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(group: int, date: int, last: int, max_removed: int, obj: int, with_object: bool = True) -> bytes:
    data = le32(group) + le32(date) + le32(last) + le32(max_removed)
    if with_object:
        data += le64(obj)
    return data


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 0 0",  # default object
    "st 1 100 200 300 400",  # a real set
    "st -1 -100 -200 -300 -400",  # negatives
    f"st {I32_MAX} {I32_MAX} {I32_MIN} {I32_MIN} {I64_MAX}",  # extremes
    f"st {I32_MIN} {I32_MIN} {I32_MAX} {I32_MAX} {I64_MIN}",  # the other extremes
]

# (version, wire) pairs the probe parses.
P_SPECS = [
    (OLD_VERSION, wire(1, 100, 200, 300, 0, with_object=False)),  # 16 bytes, ok, object stays 0
    (NEW_VERSION, wire(1, 100, 200, 300, 400)),  # 24 bytes, ok
    (OLD_VERSION, wire(1, 100, 200, 300, 400)),  # 24 bytes at 18 -> trailing object at 16
    (NEW_VERSION, wire(1, 100, 200, 300, 0, with_object=False)),  # 16 bytes at 19 -> object missing at 16
    (0, wire(5, 6, 7, 8, 0, with_object=False)),  # Initial is below the branch
    (17, wire(5, 6, 7, 8, 0, with_object=False)),
    (20, wire(5, 6, 7, 8, 9)),
    (61, wire(5, 6, 7, 8, 9)),
    (NEW_VERSION, wire(5, 6, 7, 8, 9) + b"\x00\x00\x00\x00"),  # trailing -> fetch_end at 24
    (NEW_VERSION, wire(5, 6, 7, 8, 9)[:20]),  # partial int64 -> errpos 16
    (OLD_VERSION, wire(5, 6, 7, 8, 0, with_object=False)[:12]),  # truncated date -> errpos 12
    (NEW_VERSION, b""),  # empty -> errpos 0
]

WIRE = (
    ["# st"]
    + ST_SPECS
    + ["# p"]
    + [f"p {version} {hexs(data)}" for version, data in P_SPECS]
)

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=24 bytes=" + "00" * 24),
    ("wire", 1, "st len=24 bytes=0100000064000000c80000002c0100009001000000000000"),
    ("wire", 2, "st len=24 bytes=ffffffff9cffffff38ffffffd4feffff70feffffffffffff"),
    ("wire", 3, "st len=24 bytes=ffffff7fffffff7f0000008000000080ffffffffffffff7f"),
    ("wire", 4, "st len=24 bytes=0000008000000080ffffff7fffffff7f0000000000000080"),
    (
        "wire",
        5,
        "p ok=1 errpos=-1 left=0 group=1 date=100 last=200 maxremoved=300 object=0 "
        "restore=0100000064000000c80000002c0100000000000000000000",
    ),
    (
        "wire",
        6,
        "p ok=1 errpos=-1 left=0 group=1 date=100 last=200 maxremoved=300 object=400 "
        "restore=0100000064000000c80000002c0100009001000000000000",
    ),
    (
        "wire",
        7,
        "p ok=0 errpos=16 left=0 group=1 date=100 last=200 maxremoved=300 object=0 "
        "restore=0100000064000000c80000002c0100000000000000000000",
    ),
    (
        "wire",
        8,
        "p ok=0 errpos=16 left=0 group=1 date=100 last=200 maxremoved=300 object=0 "
        "restore=0100000064000000c80000002c0100000000000000000000",
    ),
    (
        "wire",
        9,
        "p ok=1 errpos=-1 left=0 group=5 date=6 last=7 maxremoved=8 object=0 "
        "restore=050000000600000007000000080000000000000000000000",
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 group=5 date=6 last=7 maxremoved=8 object=9 "
        "restore=050000000600000007000000080000000900000000000000",
    ),
    (
        "wire",
        13,
        "p ok=0 errpos=24 left=0 group=5 date=6 last=7 maxremoved=8 object=9 "
        "restore=050000000600000007000000080000000900000000000000",
    ),
    (
        "wire",
        14,
        "p ok=0 errpos=16 left=0 group=5 date=6 last=7 maxremoved=8 object=0 "
        "restore=050000000600000007000000080000000000000000000000",
    ),
    (
        "wire",
        15,
        "p ok=0 errpos=12 left=0 group=5 date=6 last=7 maxremoved=0 object=0 "
        "restore=050000000600000007000000000000000000000000000000",
    ),
    ("wire", 16, "p ok=0 errpos=0 left=0 group=0 date=0 last=0 maxremoved=0 object=0 restore=" + "00" * 24),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "runtime methods: set_last_notification, set_max_removed_notification_id, "
    "is_removed_notification*/is_used_notification_id, try_reuse, add_group_key_if_changed "
    "and get_reused_group_id need NotificationGroupKey machinery; operator<< is not judged here",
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
        tokens = spec.split(" ")
        expected = hexs(wire(*(int(token) for token in tokens[1:])))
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

    # Prediction 3: every restore is 24 bytes (store always writes the int64).
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if len(field(row, "restore")) != 48:
            print(f"CHECK FAIL wire[{index}]: restore is not 24 bytes {row!r}")
            ok = False

    # Predictions 4 and 5: the version branch decides the object field; a new
    # version ok row restores its input wire verbatim.
    offset = len(ST_SPECS)
    for p_index, (version, data) in enumerate(P_SPECS):
        row = rows[offset + p_index]
        if not row.startswith("p "):
            continue
        if field(row, "ok") != "1":
            continue
        restore = bytes.fromhex(field(row, "restore"))
        if version < NEW_VERSION:
            if field(row, "object") != "0" or restore[16:24] != b"\x00" * 8:
                print(f"CHECK FAIL wire[{offset + p_index}]: old version kept an object id {row!r}")
                ok = False
        elif restore != data:
            print(f"CHECK FAIL wire[{offset + p_index}]: new version restore differs from the input {row!r}")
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
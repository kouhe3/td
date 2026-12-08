"""Judge `td::MessageTopic` (`td/telegram/MessageTopic.hpp`): C++ oracle vs Rust.

    uv run python tools/message_topic_diff.py
    uv run python tools/message_topic_diff.py --selftest

The oracle is `tools/fixtures/message_topic_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair only:

  * five flag bits in `STORE_FLAG` order, every one computed from the data —
    `type_ != None`, `DialogId::is_valid`, `MessageId::is_valid`,
    `ForumTopicId::is_valid()` (`id > 0`) — so an invalid id or a `None` type
    that `parse` read is dropped on the way back out and the flag word changes;
  * the payload follows the same order: `Type` (`int32`), dialog id (`int64`),
    top thread message id (`int64`), forum topic id (**`int32`**), saved
    messages topic id (`int64`, a `DialogId`);
  * the `Type` enum's store/parse overloads cast through `int32` and validate
    nothing (`tl_helpers.h:240-248`), so `7` and `-1` survive and keep bit 0.
  There is no CHECK in this pair, so the lane has no abort case.

Criteria:

  (a) narration line by line over one fixed case: twelve `st` shapes (all five
      bits, each id kind alone, the validity boundaries, an unvalidated enum, a
      chat dialog and a user dialog) and fifteen `p` shapes (round-trips, the
      enum values `0`/`7`/`-1`, dropped forum ids, dropped dialog and saved
      ids, a kept message id, high flag bits, a truncated flag word);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: `store`/`parse` have no `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every `restore` flag word is a subset of the five
      declared bits.

Unmeasured (printed below): the object face (the `Td` constructors,
`autodetect`, `get_message_topic`, `get_send_message_topic`, the `td_api`
object and the printer) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/message_topic_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/message_topic_probe.exe"
WORK = REPO / "work" / "message_topic"

WIRE = [
    "st 0 0 0 0 0",
    "st 1 -1000000000001 1048576 1 -1000000000001",
    "st 4 -5 1 1 5",
    "st 7 0 0 0 0",
    "st -1 0 0 0 0",
    "st 0 0 0 -1 0",
    "st 0 0 0 1 0",
    "st 0 0 0 0 -5",
    "st 0 5 0 0 0",
    "st 0 1099511627776 0 0 0",
    "st 1 0 3 0 0",
    "st 2 -1000000000001 1 0 -1000000000001",
    "p 00000000",
    "p 20000000",
    "p 00",
    "p 0000000001",
    "p 01000000",
    "p 0100000007000000",
    "p 0100000000000000",
    "p 01000000ffffffff",
    "p 0800000000000000",
    "p 08000000ffffffff",
    "p 0800000001000000",
    "p 020000000000000000000000",
    "p 02000000fbffffffffffffff",
    "p 100000000000000000000000",
    "p 040000000000100000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    (
        "wire",
        1,
        "st len=36 bytes=1f00000001000000ffef5a2b17ffffff000010000000000001000000ffef5a2b17ffffff",
    ),
    (
        "wire",
        2,
        "st len=36 bytes=1f00000004000000fbffffffffffffff0100000000000000010000000500000000000000",
    ),
    ("wire", 3, "st len=8 bytes=0100000007000000"),
    ("wire", 5, "st len=4 bytes=00000000"),
    ("wire", 17, "p ok=1 errpos=-1 left=0 restore=0100000007000000"),
    ("wire", 18, "p ok=1 errpos=-1 left=0 restore=00000000"),
    ("wire", 19, "p ok=1 errpos=-1 left=0 restore=01000000ffffffff"),
    ("wire", 22, "p ok=1 errpos=-1 left=0 restore=0800000001000000"),
    ("wire", 26, "p ok=1 errpos=-1 left=0 restore=040000000000100000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the Td constructors, autodetect, get_message_topic, get_send_message_topic, "
    "the td_api object and the printer need a live Td",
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

    # Prediction 1: `st` is exactly `len` bytes, hex or not.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("st "):
            continue
        length = int(field(row, "len"))
        if len(field(row, "bytes")) != 2 * length:
            print(f"CHECK FAIL wire[{index}]: store length disagrees with the hex {row!r}")
            ok = False

    # Prediction 2: a parse succeeded exactly when `errpos` is -1.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False

    # Prediction 3: `store` recomputes the flags, so a restore never sets a bit
    # above the five declared ones.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p") else None
        if hex_field is None:
            continue
        flags = int.from_bytes(bytes.fromhex(field(row, hex_field)[:8]), "little")
        if flags & ~0x1F:
            print(f"CHECK FAIL wire[{index}]: restore flags {flags:#x} carry an undeclared bit {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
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
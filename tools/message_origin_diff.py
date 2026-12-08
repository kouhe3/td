"""Judge `td::MessageOrigin` (`td/telegram/MessageOrigin.hpp`): C++ oracle vs Rust.

    uv run python tools/message_origin_diff.py
    uv run python tools/message_origin_diff.py --selftest

The oracle is `tools/fixtures/message_origin_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair only:

  * five flag bits in `STORE_FLAG` order (sender user id, sender dialog id,
    message id, author signature, sender name), every one computed from the
    data — an invalid id or an empty string clears its bit, so a `parse` that
    read an invalid id re-stores without it and the flag word changes;
  * the payload follows the same order: `int64` user, `int64` dialog, `int64`
    message, then two strings;
  * `parse` CHECKs that the dialog id is a channel right after reading it, so a
    chat/user/secret-chat/none id aborts the process, and a truncated read
    (which yields `0`) aborts the same way — while `store` never checks the
    type at all;
  * `UserId::parse` takes `int64` when `parser.version() >= 33` and `int32`
    below (`pv 32`), so the same wire re-stores to a different length.

Criteria:

  (a) narration line by line over one fixed case: twelve `st` shapes (all five
      bits, every single id kind, the validity boundaries of the three ids, a
      chat dialog that `store` writes without complaint, raw non-UTF-8 bytes)
      and twenty-one `p`/`pv` shapes (round-trips, invalid ids that are
      dropped, both channel boundaries, high flag bits, trailing bytes,
      a truncated flag word and a truncated payload, the `int32` user branch);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) six abort pairs: `--check dialog_chat/dialog_user/dialog_secret/
      dialog_zero_channel/dialog_none/dialog_truncated`, both sides must die
      with empty stdout;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every `restore` flag word is a subset of the five
      declared bits.

Unmeasured (printed below): the object face (the forward header constructor,
the `td_api` object, the hidden-sender and full-id helpers, the dependency and
id collectors) needs a live `Td` or `G()`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/message_origin_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/message_origin_probe.exe"
WORK = REPO / "work" / "message_origin"

WIRE = [
    "st 0 0 0 - -",
    "st 1099511627775 -1000000000001 1 - -",
    "st 2 -2500000000000 2 6869 61",
    "st 1099511627776 -1000000000001 5 - -",
    "st 0 -1000000000001 3 - -",
    "st 0 -1000000000001 2251799812636672 - -",
    "st 0 -1000000000001 2251799812636673 - -",
    "st 0 -1000000000001 1048576 - -",
    "st 0 -1000000000001 1 - 61",
    "st 0 -5 0 - -",
    "st 2 -1000000000001 1 ff00 -",
    "st -1 0 -1 - -",
    "p 00000000",
    "p 1f0000000200000000000000005863ecb9fdffff02000000000000000268690001610000",
    "p 010000000000000000000000",
    "p 01000000ffffffffffffffff",
    "p 02000000ffef5a2b17ffffff",
    "p 02000000005863ecb9fdffff",
    "p 040000000000000000000000",
    "p 040000000000f0ffffff0700",
    "p 0400000001",
    "p 20000000",
    "p 210000000000000000000000",
    "p 0000000001",
    "p 00",
    "p 0800000002686900",
    "p 1000000001610000",
    "p 0400000000000000000000000000",
    "pv 32 0100000000000000",
    "pv 32 0100000001000000",
    "pv 33 010000000100000000000000",
    "p 0200000000e0b5562efeffff",
    "p 0200000000c06bad5cfcffff",
]

CASES = [("wire", WIRE)]

CHECK_CASES = [
    "dialog_chat",
    "dialog_user",
    "dialog_secret",
    "dialog_zero_channel",
    "dialog_none",
    "dialog_truncated",
]

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    (
        "wire",
        2,
        "st len=36 bytes=1f0000000200000000000000005863ecb9fdffff02000000000000000268690001610000",
    ),
    ("wire", 9, "st len=12 bytes=02000000fbffffffffffffff"),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 restore=1f0000000200000000000000005863ecb9fdffff02000000000000000268690001610000",
    ),
    ("wire", 14, "p ok=1 errpos=-1 left=0 restore=00000000"),
    ("wire", 16, "p ok=1 errpos=-1 left=0 restore=02000000ffef5a2b17ffffff"),
    ("wire", 21, "p ok=0 errpos=4 left=0 restore=00000000"),
    ("wire", 24, "p ok=0 errpos=0 left=0 restore=00000000"),
    ("wire", 29, "p ok=1 errpos=-1 left=0 restore=010000000100000000000000"),
    ("wire", 31, "p ok=1 errpos=-1 left=0 restore=0200000000e0b5562efeffff"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the forward-header constructor, the td_api object, the hidden-sender and "
    "full-id helpers and the dependency/id collectors need a live Td or G()",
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


def run_check(exe: Path, case: str, env: dict):
    proc = subprocess.run([str(exe), "--check", case], capture_output=True, text=True, env=env, timeout=120)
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


def check_abort_pair(args, env) -> bool:
    ok = True
    for case in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {case}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            ok = False
            continue
        if cpp_out != rs_out:
            print(f"DIFF check {case} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            ok = False
            continue
        print(f"  check {case}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc})")
    return ok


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
        if not (row.startswith("p ") or row.startswith("pv ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False

    # Prediction 3: `store` recomputes the flags, so a restore never sets a bit
    # above the five declared ones (`st` prints `bytes`, `p` prints `restore`).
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

    if not check_abort_pair(args, env):
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
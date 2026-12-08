"""Judge `td::ForumTopicInfo` (`td/telegram/ForumTopicInfo.hpp`): C++ oracle vs Rust.

    uv run python tools/forum_topic_info_diff.py
    uv run python tools/forum_topic_info_diff.py --selftest

The oracle is `tools/fixtures/forum_topic_info_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair of
`ForumTopicInfo` plus the nested `ForumTopicIcon` pair:

  * four **copied** flag bits (is_outgoing, is_closed, is_hidden,
    is_title_missing) — nothing is computed, so the flag word is stable;
  * a fixed payload: dialog id (`int64`), forum topic id (`int32`), title
    (string), icon, creation date (`int32`), creator dialog id (`int64`);
  * the icon is its own `uint32` of one flag (has_custom_emoji_id = `!= 0`), the
    color (`int32`) and the optional emoji id (`int64`); its object default
    `0x6FB9F0` is always overwritten by `parse`;
  * errors inside the icon are recorded at the icon's own offset (24 for the
    undeclared bit, 28 for a missing emoji payload).

Criteria:

  (a) narration line by line over one fixed case: five `st` shapes (empty, all
      four bits, the default color, an emoji `-1`, an `0xFFFFFFFF` color with
      `-5` emoji) and seven `p` shapes (two round-trips, the outer stray bit,
      the truncated flag word, an icon flag word with an undeclared bit, a
      missing icon emoji payload, and a wire cut before the forum topic id);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: neither pair has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every restore is at least the 40 bytes of an empty
      object with an outer flag word inside the four declared bits.

Unmeasured (printed below): the object face (the `Td` constructor, the `td_api`
object and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/forum_topic_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/forum_topic_info_probe.exe"
WORK = REPO / "work" / "forum_topic_info"

ZERO8 = "00" * 8
TITLE_EMPTY = "00000000"

WIRE = [
    "st 0 0 0 0 0 0 - 0 0 0 0",
    "st 1 1 1 1 -1000000000001 5 6869 123 42 1700000000 7",
    "st 0 0 0 0 0 0 - 7322096 0 0 0",
    "st 0 0 0 0 0 0 - 0 -1 0 0",
    "st 0 0 0 1 0 0 61 4294967295 -5 -1 -1000000000001",
    "p 00000000" + ZERO8 + "00000000" + TITLE_EMPTY + ZERO8 + "00000000" + ZERO8,
    "p 0f000000ffef5a2b17ffffff0500000002686900010000007b0000002a0000000000000000f153650700000000000000",
    "p 20000000" + "00" * 36,
    "p 00",
    "p 00000000" + ZERO8 + "00000000" + TITLE_EMPTY + "02000000" + "0000000000000000",
    "p 00000000" + ZERO8 + "00000000" + TITLE_EMPTY + "01000000" + "00000000",
    "p 04000000" + ZERO8,
    "st 0 0 0 0 0 0 - - 0 0 0",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

EMPTY_RESTORE = "00000000" + ZERO8 + "00000000" + TITLE_EMPTY + ZERO8 + "00000000" + ZERO8

SELFTEST_CELLS = [
    ("wire", 0, "st len=40 bytes=" + EMPTY_RESTORE),
    (
        "wire",
        1,
        "st len=48 bytes=0f000000ffef5a2b17ffffff0500000002686900010000007b0000002a0000000000000000f153650700000000000000",
    ),
    (
        "wire",
        2,
        "st len=40 bytes=00000000" + ZERO8 + "00000000" + TITLE_EMPTY + "00000000" + "f0b96f00" + "00000000" + ZERO8,
    ),
    (
        "wire",
        3,
        "st len=48 bytes=00000000" + ZERO8 + "00000000" + TITLE_EMPTY + "01000000" + "00000000" + "ffffffffffffffff"
        + "00000000" + ZERO8,
    ),
    (
        "wire",
        4,
        "st len=48 bytes=08000000" + ZERO8 + "00000000" + "01610000" + "01000000" + "ffffffff" + "fbffffffffffffff"
        + "ffffffff" + "ffef5a2b17ffffff",
    ),
    ("wire", 5, "p ok=1 errpos=-1 left=0 restore=" + EMPTY_RESTORE),
    (
        "wire",
        6,
        "p ok=1 errpos=-1 left=0 restore=0f000000ffef5a2b17ffffff0500000002686900010000007b0000002a0000000000000000f153650700000000000000",
    ),
    ("wire", 7, "p ok=0 errpos=4 left=0 restore=" + EMPTY_RESTORE),
    ("wire", 8, "p ok=0 errpos=0 left=0 restore=" + EMPTY_RESTORE),
    ("wire", 9, "p ok=0 errpos=24 left=0 restore=" + EMPTY_RESTORE),
    ("wire", 10, "p ok=0 errpos=28 left=0 restore=" + EMPTY_RESTORE),
    ("wire", 11, "p ok=0 errpos=12 left=0 restore=04000000" + "00" * 36),
    (
        "wire",
        12,
        "st len=40 bytes=00000000" + ZERO8 + "00000000" + TITLE_EMPTY + "00000000" + "f0b96f00" + "00000000" + ZERO8,
    ),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the Td constructor, the td_api object and the printers need a live Td",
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

    # Prediction 3: `store` always writes every field, so a restore is at least
    # 40 bytes and its outer flags never exceed the four declared bits.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p") else None
        if hex_field is None:
            continue
        text = field(row, hex_field)
        if len(text) < 80:
            print(f"CHECK FAIL wire[{index}]: restore shorter than an empty object {row!r}")
            ok = False
            continue
        flags = int.from_bytes(bytes.fromhex(text[:8]), "little")
        if flags & ~0xF:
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
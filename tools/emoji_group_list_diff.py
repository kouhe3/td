"""Judge `td::EmojiGroupList` (`td/telegram/EmojiGroup.hpp`): C++ oracle vs Rust.

    uv run python tools/emoji_group_list_diff.py
    uv run python tools/emoji_group_list_diff.py --selftest

The oracle is `tools/fixtures/emoji_group_list_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` pairs of
`EmojiGroupList` and its nested `EmojiGroup`:

  * the list is `used_language_codes_` (string) + `hash_` (`int32`) +
    `vector<EmojiGroup>`; `next_reload_time_` never reaches the wire;
  * a group is a `uint32` of three flags (bit 0/1 copied, bit 2
    `has_emojis = !emojis_.empty()`), the title string, the `CustomEmojiId` icon
    (a bare `int64`) and the optional `vector<string>` of emojis;
  * `EmojiGroup::parse` has a **version split**: below
    `Version::SupportMoreEmojiGroups` (53) it reads no flag word at all and
    assumes `has_emojis = true`, while `store` always writes the flags — an
    old-style wire parses at 52 but is rewritten in the new layout;
  * no CHECK: nothing aborts.

Criteria:

  (a) narration line by line over one fixed case: four `st` shapes (empty, two
      emoji groups, a group with no emojis, and two groups built field by field)
      plus eight `p`/`pv` shapes (a round-trip, three undeclared-bit forms, a
      missing list header, the same old-style wire at versions 52/53, and that
      wire truncated by one byte);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — every object is at least 12 bytes with a framed leading string,
      `ok` iff `errpos == -1` with nothing left over, and the same old-style
      wire parses at version 52 but not at 53 (the split itself).

Unmeasured (printed below): the object face (`get_emoji_categories_object`,
`is_expired`, `update_next_reload_time`, `get_icon_custom_emoji_ids`, the
`telegram_api` constructors and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/emoji_group_list_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/emoji_group_list_probe.exe"
WORK = REPO / "work" / "emoji_group_list"

OLD_WIRE = "02656e00070000000100000006736d696c6579007b000000000000000100000001610000"

WIRE = [
    "st - 0 0",
    "st 656e 7 1 736d696c6579 123 2 f09f9880 f09f9881",
    "st 656e 7 1 736d696c6579 0 0",
    "st - -1 2 - 5 0 61 6 1 62",
    "p 000000000000000000000000",
    "p 00000000",
    "p 0000000000000000",
    "p 00000000000000000000000000",
    "p 000000000000000001000000",
    f"pv 52 {OLD_WIRE}",
    f"pv 53 {OLD_WIRE}",
    f"pv 52 {OLD_WIRE[:-2]}",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000000000000000000"),
    (
        "wire",
        1,
        "st len=52 bytes=02656e0007000000010000000400000006736d696c6579007b0000000000000002"
        "00000004f09f988000000004f09f9881000000",
    ),
    (
        "wire",
        2,
        "st len=32 bytes=02656e0007000000010000000000000006736d696c6579000000000000000000",
    ),
    ("wire", 4, "p ok=1 errpos=-1 left=0 restore=000000000000000000000000"),
    ("wire", 5, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 6, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    ("wire", 7, "p ok=0 errpos=12 left=0 restore=000000000000000000000000"),
    ("wire", 8, "p ok=0 errpos=12 left=0 restore=000000000000000000000000"),
    (
        "wire",
        9,
        "pv v=52 ok=1 errpos=-1 left=0 restore=02656e0007000000010000000400000006736d696c6579"
        "007b000000000000000100000001610000",
    ),
    (
        "wire",
        10,
        "pv v=53 ok=0 errpos=16 left=0 restore=02656e00070000000100000002000000000000000000000000000000",
    ),
    (
        "wire",
        11,
        "pv v=52 ok=0 errpos=32 left=0 restore=02656e0007000000010000000400000006736d696c6579007b"
        "000000000000000100000000000000",
    ),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_emoji_categories_object, is_expired, update_next_reload_time, "
    "get_icon_custom_emoji_ids, the telegram_api constructors and the printers need a live Td",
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


def string_size(prefix: int, length: int) -> int:
    if length < 254:
        stored = length + 1
    elif length < (1 << 24):
        stored = length + 4
    else:
        stored = length + 8
    return (stored + 3) & ~3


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

    def rows():
        for index, row in enumerate(cpp_lines.get("wire", [])):
            if row.startswith("st "):
                yield index, row, field(row, "bytes")
            elif row.startswith("p ") or row.startswith("pv "):
                yield index, row, field(row, "restore")

    # Prediction 1: the leading string is framed inside the object and the
    # object always has room for langs + hash + a vector count.
    for index, row, text in rows():
        data = bytes.fromhex(text)
        if len(data) < 12:
            print(f"CHECK FAIL wire[{index}]: object shorter than the empty list {row!r}")
            ok = False
            continue
        prefix = data[0]
        if prefix < 254:
            length = prefix
        elif prefix == 254:
            length = data[1] | (data[2] << 8) | (data[3] << 16)
        else:
            length = int.from_bytes(data[1:8], "little")
        if 0 + string_size(prefix, length) + 8 > len(data):
            print(f"CHECK FAIL wire[{index}]: leading string outruns the object {row!r}")
            ok = False

    # Prediction 2: `ok` is exactly `errpos == -1` and `fetch_end` never leaves
    # a byte behind.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not (row.startswith("p ") or row.startswith("pv ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 3: the same old-style wire parses at 52 and fails at 53.
    lines = cpp_lines.get("wire", [])
    if len(lines) >= 11:
        if field(lines[9], "ok") != "1" or field(lines[10], "ok") != "0":
            print(f"CHECK FAIL wire[9-10]: the version split did not behave as expected {lines[9]!r} {lines[10]!r}")
            ok = False
    else:
        print("CHECK FAIL wire: missing the version-split rows")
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
"""Judge `td::ForumTopicEditedData` (`td/telegram/ForumTopicEditedData.hpp`): C++ oracle vs Rust.

    uv run python tools/forum_topic_edited_data_diff.py
    uv run python tools/forum_topic_edited_data_diff.py --selftest

The oracle is `tools/fixtures/forum_topic_edited_data_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair only:

  * six flag bits in `STORE_FLAG` order: edit_icon_custom_emoji_id,
    edit_is_closed, is_closed, has_title (`!title_.empty()`),
    has_icon_custom_emoji_id (`CustomEmojiId::is_valid()` = `!= 0`), is_hidden;
  * the payload is the optional title (string) and the optional custom emoji id
    (`int64`);
  * `edit_is_hidden_` is deliberately **not** stored and not parsed, so it never
    reaches the wire — nothing in this pair prints it, which makes the loss
    unobservable and is why the lane pins an equivalence cell instead.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (empty, all
      six bits, `edit_is_closed` alone, `edit_is_hidden` alone, an emoji id of
      `-1`, and title + `-5` emoji) and eight `p` shapes (round-trips, an emoji
      `0` that is dropped, a stray bit 6, a truncated flag word, a missing
      emoji payload and trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: `store`/`parse` have no `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every restore is at least the four-byte flag word
      with flags inside the six declared bits.

Unmeasured (printed below): the object face (`get_edited_data_message_content_object`,
the printers, and `ForumTopicInfo`'s use of the field) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/forum_topic_edited_data_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/forum_topic_edited_data_probe.exe"
WORK = REPO / "work" / "forum_topic_edited_data"

WIRE = [
    "st 0 0 0 0 0 - 0",
    "st 1 1 1 0 1 6869 42",
    "st 0 1 0 1 0 - 0",
    "st 0 0 0 1 0 - 0",
    "st 0 0 0 0 0 - -1",
    "st 1 0 0 0 0 61 -5",
    "p 00000000",
    "p 0800000002686900",
    "p 100000000100000000000000",
    "p 100000000000000000000000",
    "p 40000000",
    "p 00",
    "p 10000000",
    "p 10000000010000000000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    ("wire", 1, "st len=16 bytes=3f000000026869002a00000000000000"),
    ("wire", 2, "st len=4 bytes=02000000"),
    ("wire", 3, "st len=4 bytes=00000000"),
    ("wire", 4, "st len=12 bytes=10000000ffffffffffffffff"),
    ("wire", 5, "st len=16 bytes=1900000001610000fbffffffffffffff"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 restore=00000000"),
    ("wire", 10, "p ok=0 errpos=4 left=0 restore=00000000"),
    ("wire", 11, "p ok=0 errpos=0 left=0 restore=00000000"),
    ("wire", 12, "p ok=0 errpos=4 left=0 restore=00000000"),
    ("wire", 13, "p ok=0 errpos=12 left=0 restore=100000000100000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_edited_data_message_content_object, the printers and ForumTopicInfo's "
    "use of edit_is_hidden_ need a live Td",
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

    # Prediction 3: `store` always writes the flag word, so a restore is at
    # least 4 bytes and its flags never exceed the six declared bits.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p") else None
        if hex_field is None:
            continue
        text = field(row, hex_field)
        if len(text) < 8:
            print(f"CHECK FAIL wire[{index}]: restore shorter than the flag word {row!r}")
            ok = False
            continue
        flags = int.from_bytes(bytes.fromhex(text[:8]), "little")
        if flags & ~0x3F:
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
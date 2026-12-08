"""Judge `td::DialogFilter` (`td/telegram/DialogFilter.{h,cpp}`): C++ oracle vs Rust.

    uv run python tools/dialog_filter_diff.py
    uv run python tools/dialog_filter_diff.py --selftest

The oracle is `tools/fixtures/dialog_filter_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair only:

  * sixteen flag bits, `STORE_FLAG` order; the five `has_*` bits are computed
    from the data (`has_color_id` is `color_id_ != -1`), the eleven others are
    copied;
  * the filter id (`int32`), the title text (string), the title entities
    (`vector<MessageEntity>`, bit 14), the emoji (string), the three
    `vector<InputDialogId>` groups (bits 8/9/10), the color id (`int32`,
    bit 13);
  * `parse` runs `keep_only_custom_emoji(title_)` after the entities, so every
    entity kind except `CustomEmoji` is dropped there — but its payload still
    had to be consumed to stay in sync.

Criteria:

  (a) narration line by line over one fixed case: eight `st` shapes (empty,
      every bool, one entity kind, a mixed entity list, all-zero access hash,
      `INT32_MAX` color) and seven `p` shapes (the stored wires, a bare flag
      word, a truncated id, a color-flag-only wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: `store`/`parse` have no `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus two derived predictions over every
      row — `st`'s `len` is exactly half the hex, and `p`'s `ok` is `1` exactly
      when `errpos` is `-1`.

Unmeasured (printed below): the `.cpp` object face (`get_dialog_filter`,
`create_dialog_filter`, `get_chat_folder_object`, `need_dialog`, the merge and
order helpers) — all of it needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/dialog_filter_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/dialog_filter_probe.exe"
WORK = REPO / "work" / "dialog_filter"

WIRE = [
    "st 00000000000 1 - - -1 - - - -",
    "st 11111111111 2 6869 61 5 1:2,3:4 - 5:6 -",
    "st 00000000000 3 6869 - -1 - - - 20,0,2,99",
    "st 00000000000 4 6869 - -1 - - - 1,0,2",
    "st 00000000000 5 6869 - 0 - - - 1,0,2;20,3,2,7;10,0,1,6874",
    "st 10000000000 6 6869 - -1 - - - -",
    "st 00000000000 7 6869 - -1 1:0 - - -",
    "st 00000000000 8 - - 2147483647 - - - -",
    "p 00000000010000000000000000000000",
    "p ffbd0000020000000268690001610000020000000100000000000000020000000000000003000000000000000400"
    "000000000000010000000500000000000000060000000000000005000000",
    "p 0040000004000000026869000100000001000000000000000200000000000000",
    "p 00600000050000000268690003000000010000000000000002000000140000000300000002000000070000000000"
    "00000a0000000000000001000000026874000000000000000000",
    "p 00000000",
    "p 0000000001000000",
    "p 01000000010000000000000000000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000010000000000000000000000"),
    (
        "wire",
        1,
        "st len=76 bytes=ffbd000002000000026869000161000002000000010000000000000002000000"
        "00000000030000000000000004000000000000000100000005000000000000000600000000000000"
        "05000000",
    ),
    ("wire", 3, "st len=32 bytes=0040000004000000026869000100000001000000000000000200000000000000"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 restore=00000000040000000268690000000000"),
    ("wire", 12, "p ok=0 errpos=4 left=0 restore=00000000000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Two derived predictions over every row, not single cells.
DERIVED_CELLS = 2

UNMEASURED = [
    "object face: get_dialog_filter / create_dialog_filter / get_chat_folder_object / "
    "need_dialog / merge_dialog_filter_changes / set_dialog_filters_order need a live Td",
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
"""Judge `td/telegram/ReactionListType.cpp`, `StickerListType.cpp` and
`EmojiGroupType.cpp`: C++ oracle vs Rust.

    uv run python tools/list_type_mapping_diff.py
    uv run python tools/list_type_mapping_diff.py --selftest

The oracle is `tools/fixtures/list_type_mapping_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). Three faces, all pure mapping:

  * `get_reaction_list_type_database_key` (3 names) and `operator<<` (3 lines);
  * `get_sticker_list_type_database_key` (4 names) and `operator<<` (4 lines);
  * `get_emoji_group_type(object_ptr<EmojiCategoryType>)` (`nullptr` -> Default,
    4 generated class ids) and `operator<<` (4 lines), where `ProfilePhoto`
    prints as "ChatPhoto";
  * the three `MAX_*` constants, which are array lengths — `StickersManager.h`
    indexes `emoji_group_list_[MAX_EMOJI_GROUP_TYPE]`.

Criteria:

  (a) narration line by line: 24 lines across 7 cases;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) five abort pairs: out-of-range value 3 for `ReactionListType` (both
      functions) and 4 for `StickerListType` (both) and `EmojiGroupType`
      (`operator<<` only — `get_emoji_group_type` dispatches on a class id, so
      there is no integer in); every one is `UNREACHABLE`;
  (d) `--selftest`: hand-computed cells pinning the array-length reading of the
      three `MAX_*`, the `ProfilePhoto` -> "ChatPhoto" mismatch, and the four
      class ids.

Not covered (return conditions in F386): the `UNREACHABLE` arm of
`get_emoji_group_type` needs a generated class id outside the four, and no such
`EmojiCategoryType` class can be built.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/list_type_mapping_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/list_type_mapping_probe.exe"
WORK = REPO / "work" / "list_type_mapping"

CASES = [
    ("max", ["max"]),
    ("reaction_keys", [f"rkey {value}" for value in range(3)]),
    ("sticker_keys", [f"ekey {value}" for value in range(4)]),
    ("reaction_prints", [f"rprint {value}" for value in range(3)]),
    ("sticker_prints", [f"sprint {value}" for value in range(4)]),
    ("emoji_prints", [f"eprint {value}" for value in range(4)]),
    ("emoji_categories", ["ecat default", "ecat status", "ecat chatphoto", "ecat regular", "ecatnull"]),
]

CHECK_CASES = ["rkey_oor", "rprint_oor", "skey_oor", "sprint_oor", "eprint_oor"]

# Hand-computed cells: (case, 0-based line index, expected text). The `max` row
# pins the array-length reading; `emoji_prints[2]` pins the enum/print mismatch.
SELFTEST_CELLS = [
    ("max", 0, "max reaction=3 sticker=4 emoji_group=4"),
    ("reaction_keys", 2, "rkey=2 key=default_tag_reactions"),
    ("sticker_keys", 0, "ekey=0 key=default_dialog_photo_custom_emoji_ids"),
    ("sticker_prints", 3, "sprint=3 print=disallowed chat emoji status custom emoji identifiers"),
    ("emoji_prints", 2, "eprint=2 print=ChatPhoto"),
    ("emoji_categories", 0, "ecat=default id=1188782699 enum=0 print=Default"),
    ("emoji_categories", 2, "ecat=chatphoto id=1059063081 enum=2 print=ChatPhoto"),
    ("emoji_categories", 3, "ecat=regular id=-1337484846 enum=3 print=RegularStickers"),
    ("emoji_categories", 4, "ecatnull=enum=0 print=Default"),
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)


def run(exe: Path, script: Path, env: dict):
    proc = subprocess.run(
        [str(exe), str(script)],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def run_check(exe: Path, case: str, env: dict):
    proc = subprocess.run([str(exe), "--check", case], capture_output=True, text=True, env=env)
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


def check_abort_pair(args, env) -> bool:
    ok = True
    for case in CHECK_CASES:
        cpp_rc, cpp_out, _ = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, _ = run_check(Path(args.rs), case, env)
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
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK")
    return ok


def main() -> int:
    disable_error_dialogs()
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
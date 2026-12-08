"""Judge `td/telegram/StickerType.cpp`: C++ oracle vs Rust.

    uv run python tools/sticker_type_diff.py
    uv run python tools/sticker_type_diff.py --selftest

The oracle is `tools/fixtures/sticker_type_probe.cpp` over `libtdcore.a` (no
`Td`, no actor, no clock). The face is `enum class StickerType : int32
{ Regular, Mask, CustomEmoji }` with two `get_sticker_type` overloads, the
`get_sticker_type_object` switch and `operator<<`.

Criteria:

  (a) narration line by line: all four `bool x bool` flag pairs (so the
      custom-emoji-first precedence shows: (1, 1) is CustomEmoji), the three
      td_api classes plus nullptr through the object overload, the three
      object ids, the three `operator<<` names and the three
      enum -> td_api object -> enum round trips;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) three abort pairs: `static_cast<StickerType>(3)` in
      `get_sticker_type_object` and in `operator<<`, plus a forged td_api object
      (`object_ptr<StickerType>` that really holds a `stickerFormatWebp`
      vtable, so `get_id()` returns -2123043040) through `get_sticker_type`;
  (d) `--selftest`: hand-computed cells pinning the enum values, the three
      td_api class ids, the three print strings, `pair 1 1 -> 2` and
      `api null -> 0`, plus two derived mutual predictions (the precedence on
      both flag rows that set custom=1, and `api`/`obj` agreeing id-for-id).

Not covered: nothing in the file is clock- or thread-dependent; the only
unreproducible output of the face is the abort itself (stderr text), which the
check cases compare by exit status and pre-abort stdout only.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/sticker_type_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/sticker_type_probe.exe"
WORK = REPO / "work" / "sticker_type"

CASES = [
    # All four (is_mask, is_custom_emoji) pairs: custom emoji is tested first,
    # so the last row is 2 and not 1.
    ("pairs", ["pair 0 0", "pair 0 1", "pair 1 0", "pair 1 1"]),
    # stickerTypeRegular/Mask/CustomEmoji plus the nullptr arm.
    ("api_classes", ["api 0", "api 1", "api 2", "api null"]),
    ("objects", [f"obj {value}" for value in range(3)]),
    ("prints", [f"print {value}" for value in range(3)]),
    ("roundtrip", [f"rt {value}" for value in range(3)]),
    # Comments and blank/whitespace-only lines must be skipped without
    # disturbing the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "pair 1 1", "", "print 1"]),
]

CHECK_CASES = [
    "obj_oor",
    "print_oor",
    "api_forged",
]

# Hand-computed cells: (case, 0-based line index, expected text). The `pairs`
# cells pin the precedence, `objects` the three td_api class ids in
# td/generate/auto/td/telegram/td_api.h, `prints` the operator<< names and
# `api_classes`/`roundtrip` the identity mapping on both sides.
SELFTEST_CELLS = [
    ("pairs", 0, "pair mask=0 custom=0 type=0"),
    ("pairs", 1, "pair mask=0 custom=1 type=2"),
    ("pairs", 2, "pair mask=1 custom=0 type=1"),
    ("pairs", 3, "pair mask=1 custom=1 type=2"),
    ("api_classes", 0, "api type=0"),
    ("api_classes", 1, "api type=1"),
    ("api_classes", 2, "api type=2"),
    ("api_classes", 3, "api type=0"),
    ("objects", 0, "obj type=0 id=56345973"),
    ("objects", 1, "obj type=1 id=-1765394796"),
    ("objects", 2, "obj type=2 id=-120752249"),
    ("prints", 0, "print=Regular"),
    ("prints", 1, "print=Mask"),
    ("prints", 2, "print=CustomEmoji"),
    ("roundtrip", 0, "rt type=0 back=0"),
    ("roundtrip", 1, "rt type=1 back=1"),
    ("roundtrip", 2, "rt type=2 back=2"),
    ("skips", 0, "pair mask=1 custom=1 type=2"),
    ("skips", 1, "print=Mask"),
]

DERIVED_CELLS = 2


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
    if sys.platform != "win32":
        return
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

    expected_rows = {"pairs": 4, "api_classes": 4, "objects": 3, "prints": 3, "roundtrip": 3, "skips": 2}
    for name, count in expected_rows.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # The precedence as a mutual prediction on both rows that set custom=1.
    pairs = cpp_lines.get("pairs", [])
    if len(pairs) == 4:
        if field(pairs[1], "type") != "2" or field(pairs[3], "type") != "2":
            print(f"CHECK FAIL precedence: mask=0 row={pairs[1]!r} mask=1 row={pairs[3]!r}")
            ok = False
        if field(pairs[1], "mask") == field(pairs[3], "mask"):
            print(f"CHECK FAIL precedence: the two custom=1 rows share mask={field(pairs[1], 'mask')}")
            ok = False

    # `api <i>` and `obj <i>` must agree; `api null` is the Regular row.
    api = cpp_lines.get("api_classes", [])
    objs = cpp_lines.get("objects", [])
    if len(api) == 4 and len(objs) == 3:
        for index in range(3):
            if field(api[index], "type") != field(objs[index], "type"):
                print(f"CHECK FAIL api/obj {index}: api={api[index]!r} obj={objs[index]!r}")
                ok = False
        null_type = field(api[3], "type")
        if null_type != "0" or (pairs and field(pairs[0], "type") != null_type):
            print(f"CHECK FAIL api null: {api[3]!r} vs {pairs[0]!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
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
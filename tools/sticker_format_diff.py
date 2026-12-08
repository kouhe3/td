"""Judge `td/telegram/StickerFormat.cpp`: C++ oracle vs Rust.

    uv run python tools/sticker_format_diff.py
    uv run python tools/sticker_format_diff.py --selftest

The oracle is `tools/fixtures/sticker_format_probe.cpp` over `libtdcore.a` (no
`Td`, no actor, no clock). The face is nine switch/if chains over
`enum class StickerFormat : int32 { Unknown, Webp, Tgs, Webm }`.

Criteria:

  (a) narration line by line: four `fmt` rows (td_api object id, mime, dotted
      extension + length, PhotoFormat, animated, vector, `operator<<`), raw-byte
      `mimehex` / `exthex` corpora (case and affix boundaries), the three td_api
      classes plus nullptr through `fromapi`, the `StickerType` x thumb `size`
      table and the four `rt` round trips;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) nine abort pairs: `static_cast<StickerFormat>(4)` in each of the eight
      functions with a `default: UNREACHABLE()` arm, plus a forged td_api object
      (`object_ptr<StickerFormat>` that really holds a `stickerTypeMask` vtable)
      through `get_sticker_format`;
  (d) `--selftest`: hand-computed cells pinning both quirks (F302) -- the dotted
      `get_sticker_format_extension` against the dot-less
      `get_sticker_format_by_extension` makes every `rt` `Unknown`, and
      `get_sticker_format_object(Unknown)` / Unknown's mime and PhotoFormat all
      fold onto Webp, so `objid` 0 == `objid` 1 and Unknown's `size` column
      equals Webp's.

Not covered (the return condition from F303): the `LOG(ERROR)` line printed by
`get_sticker_format_object(Unknown)` -- it goes to stderr with a timestamp and a
thread id and is not reproducible.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/sticker_format_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/sticker_format_probe.exe"
WORK = REPO / "work" / "sticker_format"

# Raw Slice bytes for `get_sticker_format_by_mime_type`; `"""` cannot hold a
# trailing newline, so the byte corpora go through `.encode()`.
MIME_BYTES = [
    "image/webp",  # 0 -> Webp
    "IMAGE/WEBP",  # 1 -> Unknown (exact match only)
    ".webp",  # 2
    "webp.",  # 3
    None,  # 4 empty
    "image/webp;charset=utf-8",  # 5
    "application/x-tgsticker",  # 6 -> Tgs
    "video/webm",  # 7 -> Webm
    " Application/x-tgsticker",  # 8
    "image/webp ",  # 9
    "video/webm\n",  # 10
    "image/webp\x00",  # 11
]

EXTENSION_BYTES = [
    "webp",  # 0 -> Webp
    "tgs",  # 1 -> Tgs
    "webm",  # 2 -> Webm
    ".webp",  # 3 -> Unknown (the dot quirk)
    ".tgs",  # 4
    None,  # 5 empty
    "webp.",  # 6
    "WEBP",  # 7
    " webp",  # 8
    "webp ",  # 9
    "tg",  # 10
    "tgsx",  # 11
]


def hex_token(text: str | None) -> str:
    return "-" if text is None else text.encode().hex()


CASES = [
    ("formats", [f"fmt {value}" for value in range(4)]),
    ("mime_bytes", [f"mimehex {hex_token(text)}" for text in MIME_BYTES]),
    ("ext_bytes", [f"exthex {hex_token(text)}" for text in EXTENSION_BYTES]),
    ("from_api", ["fromapi 0", "fromapi 1", "fromapi 2", "fromapi null"]),
    (
        "sizes",
        [
            f"size {fmt} {sticker_type} {thumb}"
            for fmt in range(4)
            for sticker_type in range(3)
            for thumb in range(2)
        ],
    ),
    ("roundtrip", [f"rt {value}" for value in range(4)]),
]

CHECK_CASES = [
    "obj_oor",
    "mime_oor",
    "ext_oor",
    "photo_oor",
    "anim_oor",
    "vec_oor",
    "size_oor",
    "print_oor",
    "fromapi_forged",
]

# Hand-computed cells: (case, 0-based line index, expected text). The `formats`
# cells pin the Unknown -> Webp fold (`objid` 0 == 1, photo 0 == 1), the `sizes`
# cells the 1<<17 / 1<<15 / 1<<16 / 1<<18 / 1<<19 table, `roundtrip` the dot
# quirk (`back=0` for all four).
SELFTEST_CELLS = [
    (
        "formats",
        0,
        "fmt=0 objid=-2123043040 mime=image/webp ext= extlen=0 photo=2 anim=0 vec=0 print=unknown",
    ),
    (
        "formats",
        1,
        "fmt=1 objid=-2123043040 mime=image/webp ext=.webp extlen=5 photo=2 anim=0 vec=0 print=WEBP",
    ),
    (
        "formats",
        2,
        "fmt=2 objid=1614588662 mime=application/x-tgsticker ext=.tgs extlen=4 photo=4 anim=1 vec=1 print=TGS",
    ),
    (
        "formats",
        3,
        "fmt=3 objid=-2070162097 mime=video/webm ext=.webm extlen=5 photo=6 anim=1 vec=0 print=WEBM",
    ),
    ("mime_bytes", 0, "mimehex fmt=1"),
    ("mime_bytes", 1, "mimehex fmt=0"),
    ("mime_bytes", 5, "mimehex fmt=0"),
    ("mime_bytes", 6, "mimehex fmt=2"),
    ("mime_bytes", 7, "mimehex fmt=3"),
    ("ext_bytes", 0, "exthex fmt=1"),
    ("ext_bytes", 1, "exthex fmt=2"),
    ("ext_bytes", 3, "exthex fmt=0"),
    ("from_api", 0, "fromapi fmt=1"),
    ("from_api", 3, "fromapi fmt=0"),
    ("sizes", 0, "size fmt=0 st=0 th=0 bytes=524288"),
    ("sizes", 1, "size fmt=0 st=0 th=1 bytes=131072"),
    ("sizes", 4, "size fmt=0 st=2 th=0 bytes=131072"),
    ("sizes", 8, "size fmt=1 st=1 th=0 bytes=524288"),
    ("sizes", 10, "size fmt=1 st=2 th=0 bytes=131072"),
    ("sizes", 12, "size fmt=2 st=0 th=0 bytes=65536"),
    ("sizes", 13, "size fmt=2 st=0 th=1 bytes=32768"),
    ("sizes", 18, "size fmt=3 st=0 th=0 bytes=262144"),
    ("sizes", 19, "size fmt=3 st=0 th=1 bytes=32768"),
    ("sizes", 22, "size fmt=3 st=2 th=0 bytes=65536"),
    ("roundtrip", 0, "rt fmt=0 back=0"),
    ("roundtrip", 3, "rt fmt=3 back=0"),
]

DERIVED_CELLS = 3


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

    # F302's mutual prediction on the whole column, not just single values.
    formats = cpp_lines.get("formats", [])
    if len(formats) != 4:
        print(f"CHECK FAIL formats: expected 4 rows, got {len(formats)}")
        ok = False
    else:
        if field(formats[0], "objid") != field(formats[1], "objid"):
            print(f"CHECK FAIL objid: Unknown={field(formats[0], 'objid')} Webp={field(formats[1], 'objid')}")
            ok = False
        if field(formats[0], "photo") != field(formats[1], "photo") or field(formats[0], "mime") != field(
            formats[1], "mime"
        ):
            print(f"CHECK FAIL unknown/webp fold: rows {formats[0]!r} {formats[1]!r}")
            ok = False

    roundtrip = cpp_lines.get("roundtrip", [])
    if len(roundtrip) != 4 or any(field(line, "back") != "0" for line in roundtrip):
        print(f"CHECK FAIL roundtrip: {roundtrip!r}")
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
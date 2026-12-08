"""Judge `td/telegram/EmojiGroup.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/emoji_group_diff.py
    uv run python tools/emoji_group_diff.py --selftest

The oracle is `tools/fixtures/emoji_group_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). Two drivable halves:

  * `EmojiGroup`'s three-branch constructor (`emojiGroup`,
    `emojiGroupGreeting`, `emojiGroupPremium`);
  * `EmojiGroupList`'s constructor, `is_expired`, `update_next_reload_time` and
    `get_icon_custom_emoji_ids`.

Both `get_*_object(StickersManager *)` calls need
`get_custom_emoji_sticker_object` and `StickersManager` is a `final : Actor`, so
they stay blocked.

Criteria:

  (a) narration line by line over four fixed cases: the three group kinds with
      empty and non-empty payloads, icon id edges, a two-group list, the
      update call, and the default list;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: the `UNREACHABLE` arm needs a fourth wire subtype, which
      the TL schema cannot build;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- premium never carries emoticons and the flags follow the branch,
      the list keeps the icon ids in order, and expiry follows the +3600 window
      (`eglnull` expired, fresh and updated lists not, both with `delta_ok`).

Unmeasured (printed below): the two `StickersManager` object getters,
`store`/`parse`, and the absolute wall-clock value of `next_reload_time` (only
the +3600 window is judged).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/emoji_group_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/emoji_group_probe.exe"
WORK = REPO / "work" / "emoji_group"

EG_SPECS = [
    # (kind, title, icon, emojis)
    ("group", "7469746c65", "7", "61,62"),
    ("greeting", "7469746c65", "7", "61,62"),
    ("premium", "7469746c65", "7", "-"),
    ("group", "-", "0", "-"),
    ("group", "7469746c65", "-1", "f09f9880"),
    ("premium", "-", "9223372036854775807", "-"),
]

EGL_SPECS = [
    # (lang, hash, comma-separated `<kind>;<title>;<icon>;<emojis>`)
    ("656e", "5", "group;7469746c65;7;61,group;7469746c6502;8;62"),
    ("-", "0", "premium;-;0;-"),
    ("656e", "-2147483648", "greeting;-;9;-"),
]

EGLUPD_SPECS = [
    ("656e", "5", "group;7469746c65;7;61"),
    ("656e", "5", "premium;-;0;-,group;74;1;-"),
]

CASES = [
    ("eg", ["eg " + " ".join(spec) for spec in EG_SPECS]),
    ("egl", ["egl " + " ".join(spec) for spec in EGL_SPECS]),
    ("eglupd", ["eglupd " + " ".join(spec) for spec in EGLUPD_SPECS]),
    ("eglnull", ["eglnull"]),
    ("skips", ["# comment", "", "   # indented", "eg group 61 1 -", "", "eglnull"]),
]

EXPECTED_ROWS = {"eg": 6, "egl": 3, "eglupd": 2, "eglnull": 1, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

SELFTEST_CELLS = [
    ("eg", 0, "eg kind=g title=7469746c65 icon=7 emojis=61,62 greeting=0 premium=0"),
    ("eg", 1, "eg kind=gr title=7469746c65 icon=7 emojis=61,62 greeting=1 premium=0"),
    ("eg", 2, "eg kind=pr title=7469746c65 icon=7 emojis=- greeting=0 premium=1"),
    ("egl", 0, "egl lang=656e hash=5 ids=7,8 expired=0 delta_ok=1"),
    ("eglnull", 0, "eglnull lang=- hash=0 ids=- expired=1 delta_ok=0"),
]

UNMEASURED = [
    "stickers_manager: both get_*_object calls need get_custom_emoji_sticker_object",
    "store_parse: the storer/parser templates are never instantiated here",
    "wall_clock: only the +3600 window is judged, not the absolute value",
    "unreachable: the default arm needs a fourth wire subtype",
]

KIND_NAMES = {"group": "g", "greeting": "gr", "premium": "pr"}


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


def group_icons(spec: str) -> str:
    icons = []
    for entry in spec.split(","):
        parts = entry.split(";")
        if len(parts) != 4:
            raise ValueError(entry)
        icons.append(str(int(parts[2])))
    return ",".join(icons) if icons else "-"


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

    # Prediction 1: the flags follow the branch and premium never carries
    # emoticons.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("eg", []), EG_SPECS)):
        kind, _title, _icon, emojis = spec
        if field(row, "kind") != KIND_NAMES[kind]:
            print(f"CHECK FAIL eg[{index}]: kind is not the branch name {row!r}")
            ok = False
        if field(row, "greeting") != ("1" if kind == "greeting" else "0"):
            print(f"CHECK FAIL eg[{index}]: greeting flag is wrong {row!r}")
            ok = False
        if field(row, "premium") != ("1" if kind == "premium" else "0"):
            print(f"CHECK FAIL eg[{index}]: premium flag is wrong {row!r}")
            ok = False
        expected_emojis = "-" if kind == "premium" or emojis == "-" else emojis
        if field(row, "emojis") != expected_emojis:
            print(f"CHECK FAIL eg[{index}]: emojis is not {expected_emojis} {row!r}")
            ok = False

    # Prediction 2: the list keeps the icon ids in input order.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("egl", []), EGL_SPECS)):
        if field(row, "ids") != group_icons(spec[2]):
            print(f"CHECK FAIL egl[{index}]: ids are not the input icons in order {row!r}")
            ok = False

    # Prediction 3: expiry follows the +3600 window.
    for index, row in enumerate(cpp_lines.get("egl", [])):
        if field(row, "expired") != "0" or field(row, "delta_ok") != "1":
            print(f"CHECK FAIL egl[{index}]: a fresh list must not be expired and sit in +3600 {row!r}")
            ok = False
    for index, row in enumerate(cpp_lines.get("eglupd", [])):
        if field(row, "expired") != "0" or field(row, "delta_ok") != "1":
            print(f"CHECK FAIL eglupd[{index}]: the update must reset the +3600 window {row!r}")
            ok = False
    for index, row in enumerate(cpp_lines.get("eglnull", [])):
        if field(row, "expired") != "1" or field(row, "delta_ok") != "0":
            print(f"CHECK FAIL eglnull[{index}]: a default list (0.0) must be expired {row!r}")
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
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
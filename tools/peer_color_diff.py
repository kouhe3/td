"""Judge `td/telegram/PeerColor.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/peer_color_diff.py
    uv run python tools/peer_color_diff.py --selftest

The oracle is `tools/fixtures/peer_color_probe.cpp` over `libtdcore.a` (no
`Td`, no actor, no clock). The face is the struct `td::PeerColor` and its only
entry point, the constructor over
`telegram_api::object_ptr<telegram_api::PeerColor>`, with five paths:

  1. `nullptr`                          -> both ids keep the defaults;
  2. `get_id() != peerColor::ID`        -> LOG(ERROR), both ids keep the
     defaults (`telegram_api::peerColorCollectible` is the second subclass);
  3. `COLOR_MASK` clear in `flags_`     -> `color_` is ignored entirely;
  4. `COLOR_MASK` set                   -> `AccentColorId(color_)`, whose
     `is_valid()` is only `id >= 0` (**no upper bound**), so a negative color is
     logged and reset while `INT32_MAX` survives;
  5. `background_emoji_id_ != 0`        -> `CustomEmojiId(...)`, whose
     `is_valid()` is `id != 0` (**a negative id is valid**); the inner invalid
     arm is unreachable behind the `!= 0` guard.

Criteria:

  (a) narration line by line: `pc <flags> <color> <emoji>` prints the inputs
      back plus `accent`/`accentvalid` and `emojiout`/`emojioutvalid`; `pcnull`
      and `pccollectible` print the two defaults. The corpus covers the golden
      path, the mask-missing rows (flags 0, BACKGROUND_EMOJI_ID_MASK, and the
      `134217728` bit that is `dialogFilter::COLOR_MASK` -- in this tree
      `telegram_api::peerColor::COLOR_MASK` is 1, which the oracle proves),
      colors -1 / 0 / 6 / 7 / INT32_MAX, emojis 0 / 1 / -1 / INT64_MIN, both ids
      at once, both degenerate pointers, and comment/blank lines;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning every row of every case, plus
      three mutual predictions -- the emoji id round-trips with validity
      `!= 0`, an invalid color is exactly the default (-1) and `accentvalid` is
      `color >= 0` wherever the mask is set, and both degenerate pointers give
      the two defaults.

No abort pair: the constructor has no CHECK/UNREACHABLE, invalid values are
logged and reset. `LOG(ERROR)`'s stderr text (with `to_string(peer_color_ptr)`)
is not part of the criteria.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/peer_color_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/peer_color_probe.exe"
WORK = REPO / "work" / "peer_color"

CASES = [
    # Golden path: COLOR_MASK set, a built-in color, a positive emoji id; and
    # COLOR_MASK together with BACKGROUND_EMOJI_ID_MASK.
    ("golden", ["pc 1 0 1", "pc 3 5 42"]),
    # `color_` is ignored entirely unless bit 0 is set. Row 3 is
    # BACKGROUND_EMOJI_ID_MASK (2); row 4 is 134217728, `COLOR_MASK` in other
    # TL classes but bit 27 here, so both leave the color alone.
    (
        "mask_missing",
        ["pc 0 5 1", "pc 0 -1 0", "pc 0 2147483647 1", "pc 2 5 1", "pc 134217728 5 1"],
    ),
    # AccentColorId::is_valid() is `id >= 0` only: -1 resets, 7 and INT32_MAX
    # are as valid as 0 and 6.
    ("colors", ["pc 1 -1 0", "pc 1 0 0", "pc 1 6 0", "pc 1 7 0", "pc 1 2147483647 0"]),
    # CustomEmojiId::is_valid() is `id != 0`: 0 stays the default, -1 and
    # INT64_MIN are valid ids.
    ("emojis", ["pc 1 0 0", "pc 1 0 1", "pc 1 0 -1", "pc 1 0 -9223372036854775808"]),
    # Both ids at once; the accent reset and the emoji path are independent.
    ("both", ["pc 1 7 -1", "pc 1 -1 -1", "pc 0 -1 -1"]),
    # nullptr, and a peerColorCollectible (the second subclass of
    # telegram_api::PeerColor) through the same constructor.
    ("nulls", ["pcnull", "pccollectible"]),
    # Comments and blank/whitespace-only lines are skipped without disturbing
    # the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "pc 1 3 0", "", "pc 1 0 5"]),
]

# The constructor has no CHECK/UNREACHABLE: every invalid input is logged and
# reset, so there is no abort pair to compare.
CHECK_CASES = [
]

# Hand-computed cells: (case, 0-based line index, expected text). The two
# "only a lower bound" quirks are pinned twice each: `colors` 3/4 (accent 7 and
# INT32_MAX stay valid, no upper bound) and `emojis` 2/3 (emoji -1 and INT64_MIN
# are valid, no lower bound).
SELFTEST_CELLS = [
    ("golden", 0, "pc flags=1 color=0 emoji=1 accent=0 accentvalid=1 emojiout=1 emojioutvalid=1"),
    ("golden", 1, "pc flags=3 color=5 emoji=42 accent=5 accentvalid=1 emojiout=42 emojioutvalid=1"),
    ("mask_missing", 0, "pc flags=0 color=5 emoji=1 accent=-1 accentvalid=0 emojiout=1 emojioutvalid=1"),
    ("mask_missing", 1, "pc flags=0 color=-1 emoji=0 accent=-1 accentvalid=0 emojiout=0 emojioutvalid=0"),
    ("mask_missing", 2,
     "pc flags=0 color=2147483647 emoji=1 accent=-1 accentvalid=0 emojiout=1 emojioutvalid=1"),
    ("mask_missing", 3, "pc flags=2 color=5 emoji=1 accent=-1 accentvalid=0 emojiout=1 emojioutvalid=1"),
    ("mask_missing", 4,
     "pc flags=134217728 color=5 emoji=1 accent=-1 accentvalid=0 emojiout=1 emojioutvalid=1"),
    ("colors", 0, "pc flags=1 color=-1 emoji=0 accent=-1 accentvalid=0 emojiout=0 emojioutvalid=0"),
    ("colors", 1, "pc flags=1 color=0 emoji=0 accent=0 accentvalid=1 emojiout=0 emojioutvalid=0"),
    ("colors", 2, "pc flags=1 color=6 emoji=0 accent=6 accentvalid=1 emojiout=0 emojioutvalid=0"),
    ("colors", 3, "pc flags=1 color=7 emoji=0 accent=7 accentvalid=1 emojiout=0 emojioutvalid=0"),
    ("colors", 4,
     "pc flags=1 color=2147483647 emoji=0 accent=2147483647 accentvalid=1 emojiout=0 emojioutvalid=0"),
    ("emojis", 0, "pc flags=1 color=0 emoji=0 accent=0 accentvalid=1 emojiout=0 emojioutvalid=0"),
    ("emojis", 1, "pc flags=1 color=0 emoji=1 accent=0 accentvalid=1 emojiout=1 emojioutvalid=1"),
    ("emojis", 2, "pc flags=1 color=0 emoji=-1 accent=0 accentvalid=1 emojiout=-1 emojioutvalid=1"),
    ("emojis", 3,
     "pc flags=1 color=0 emoji=-9223372036854775808 accent=0 accentvalid=1 "
     "emojiout=-9223372036854775808 emojioutvalid=1"),
    ("both", 0, "pc flags=1 color=7 emoji=-1 accent=7 accentvalid=1 emojiout=-1 emojioutvalid=1"),
    ("both", 1, "pc flags=1 color=-1 emoji=-1 accent=-1 accentvalid=0 emojiout=-1 emojioutvalid=1"),
    ("both", 2, "pc flags=0 color=-1 emoji=-1 accent=-1 accentvalid=0 emojiout=-1 emojioutvalid=1"),
    ("nulls", 0, "pcnull accent=-1 accentvalid=0 emojiout=0 emojioutvalid=0"),
    ("nulls", 1, "pccollectible accent=-1 accentvalid=0 emojiout=0 emojioutvalid=0"),
    ("skips", 0, "pc flags=1 color=3 emoji=0 accent=3 accentvalid=1 emojiout=0 emojioutvalid=0"),
    ("skips", 1, "pc flags=1 color=0 emoji=5 accent=0 accentvalid=1 emojiout=5 emojioutvalid=1"),
]

DERIVED_CELLS = 3

EXPECTED_ROWS = {
    "golden": 2,
    "mask_missing": 5,
    "colors": 5,
    "emojis": 4,
    "both": 3,
    "nulls": 2,
    "skips": 2,
}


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

    # Mutual prediction 1: the emoji id round-trips and `emojioutvalid` is the
    # `id != 0` predicate on every `pc` row.
    for name, lines in cpp_lines.items():
        for index, line in enumerate(lines):
            if not line.startswith("pc "):
                continue
            emoji = field(line, "emoji")
            if field(line, "emojiout") != emoji:
                print(f"CHECK FAIL {name}[{index}]: emoji {emoji} came back as {line!r}")
                ok = False
            if field(line, "emojioutvalid") != ("1" if emoji != "0" else "0"):
                print(f"CHECK FAIL {name}[{index}]: emoji {emoji} validity in {line!r}")
                ok = False

    # Mutual prediction 2: `accentvalid` is `color >= 0` where the mask is set
    # (and 0 otherwise), and an invalid accent is exactly the default -1.
    for name, lines in cpp_lines.items():
        for index, line in enumerate(lines):
            if not line.startswith("pc "):
                continue
            color = int(field(line, "color"))
            mask_set = int(field(line, "flags")) & 1 != 0
            expected_valid = "1" if mask_set and color >= 0 else "0"
            if field(line, "accentvalid") != expected_valid:
                print(f"CHECK FAIL {name}[{index}]: accentvalid in {line!r}")
                ok = False
            if expected_valid == "0" and field(line, "accent") != "-1":
                print(f"CHECK FAIL {name}[{index}]: invalid accent not reset in {line!r}")
                ok = False
            if expected_valid == "1" and field(line, "accent") != str(color):
                print(f"CHECK FAIL {name}[{index}]: valid accent changed in {line!r}")
                ok = False

    # Mutual prediction 3: both degenerate pointers carry the two defaults.
    defaults = "accent=-1 accentvalid=0 emojiout=0 emojioutvalid=0"
    for name in ("nulls",):
        for index, line in enumerate(cpp_lines.get(name, [])):
            if not line.endswith(" " + defaults):
                print(f"CHECK FAIL {name}[{index}]: degenerate pointer not default {line!r}")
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
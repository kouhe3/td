"""Judge `td/telegram/WebAppOpenParameters.cpp`: C++ oracle vs Rust.

    uv run python tools/web_app_open_parameters_diff.py
    uv run python tools/web_app_open_parameters_diff.py --selftest

The oracle is `tools/fixtures/web_app_open_parameters_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). Three faces:

  * the constructor from `td_api::webAppOpenParameters` — a null object leaves
    compact/full-screen false and the name empty;
  * the three-way mode switch: `Compact` sets compact, `FullSize` sets neither,
    `FullScreen` sets full screen;
  * `clean_input_string` on the application name: invalid UTF-8 clears the whole
    string, bytes `0..=9` and `11..=32` become a space (a newline is kept),
    `\\r` is dropped, U+2028..U+202E and U+0333/U+033F/U+030A are dropped.

The name travels as hex, so every byte sequence is expressible.

Criteria:

  (a) narration line by line: one row per `params` command, one `null` row;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the mode matrix, the clearing
      of invalid UTF-8, the control-character rewrite and the truncation
      landings;
  (d) no abort pairs: no `CHECK`/`UNREACHABLE` is reachable (the mode switch's
      `UNREACHABLE` needs a class id outside the three).

The truncation is driven across character boundaries: the loop stops on the first
lead byte written at `new_size >= LENGTH_LIMIT - 3`, so a 2/3/4-byte character
with its lead byte at output offset 34992..34999 lands the result at 34996..34999
(`straddle2`..`straddle4`); U+2028 and U+0333/U+033F/U+030A sit in the last bytes
and one byte short of the end, pinning the `pos + 2 < str_size` and
`pos + 1 < str_size` guards (`tails`); `\r` and control characters move the output
index away from `pos` (`drift`).

Not covered (return conditions in F406): `replace_offending_characters`, which runs
after the truncation and needs two U+200E/U+200F next to each other — no payload
here contains one (`payload_line` asserts it); and `get_input_theme_parameters`,
which goes through `ThemeManager`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/web_app_open_parameters_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/web_app_open_parameters_probe.exe"
WORK = REPO / "work" / "web_app_open_parameters"

MODES = ["-", "compact", "fullsize", "fullscreen"]

# Hex-encoded names. `-` is the empty string.
NAMES = [
    "-",
    "616263",
    "e4bda0",
    "00",
    "ff",
    "c3",
    "e4bda0ff",
    "0a0d09",
    "7f",
    "1f",
    "61e2808b62",
    "61ccb362",
    "e280a8",
    "20",
    "0b0c",
    "7f00",
]

TRUNCATION_LENGTHS = [34994, 34995, 34996, 34997, 34998, 35010]

# Truncation corpus. `clean_input_string` pops the character whose lead byte is
# written at `new_size >= 34997` (td/telegram/misc.cpp:160-163), so the landing
# depends only on the lead byte's output offset: ASCII alone lands at 34996, and a
# wide character carried across the boundary pushes it to 34997..34999.
STRADDLE_TOTAL = 35010
AO_SPACE = b"\xc2\xa0"  # 2 bytes, U+00A0
ETHIOPIC = b"\xe1\x88\x80"  # 3 bytes, U+1200
EMOJI = b"\xf0\x9f\x98\x80"  # 4 bytes, U+1F600
LINE_SEPARATOR = b"\xe2\x80\xa8"  # U+2028, dropped by clean_input_string
COMBINING = [b"\xcc\xb3", b"\xcc\xbf", b"\xcc\x8a"]  # dropped, 2 bytes each

STRADDLE = [
    ("straddle2", AO_SPACE, (34994, 34995, 34996, 34997, 34998, 34999)),
    ("straddle3", ETHIOPIC, (34993, 34994, 34995, 34996, 34997, 34998, 34999)),
    ("straddle4", EMOJI, (34992, 34993, 34994, 34995, 34996, 34997, 34998, 34999)),
]

# The removal guards differ from a plain bounds check only at the end of the
# string: each droppable character in the last 2/3 bytes, then one byte short of
# that (which `check_utf8` rejects first).
TAIL_WIDTH = 34990
TAILS = [
    LINE_SEPARATOR,
    LINE_SEPARATOR + b"a",
    COMBINING[0],
    COMBINING[0] + b"a",
    COMBINING[1],
    COMBINING[1] + b"a",
    COMBINING[2],
    COMBINING[2] + b"a",
    LINE_SEPARATOR[:2],
    COMBINING[0][:1],
]

DRIFT = [
    b"a" * 34990 + b"\r" * 13 + AO_SPACE + b"a" * 5,
    b"a" * 34994 + AO_SPACE + b"\r" * 5 + b"a" * 9,
    b"a" * 34994 + b"\x01\x02" + AO_SPACE + b"a" * 7,
    b"a" * 34950 + bytes(range(0x20)) + AO_SPACE + b"a" * 3,
    b"a" * 34996 + b"\x01\x02\x03" + AO_SPACE + b"a" * 3,
]


def payload_line(payload: bytes) -> str:
    # `replace_offending_characters` is not transcribed on the Rust side, so no
    # payload may enter it: it rewrites runs of U+200E/U+200F.
    assert b"\xe2\x80\x8e" not in payload and b"\xe2\x80\x8f" not in payload
    return f"params - {payload.hex()}"


def straddle(offset: int, char: bytes) -> str:
    return payload_line(b"a" * offset + char + b"a" * (STRADDLE_TOTAL - offset - len(char)))


CASES = [
    ("modes", [f"params {mode} {name}" for mode in MODES for name in NAMES[:4] + ["ff", "0a0d09"]]),
    ("names", [f"params - {name}" for name in NAMES]),
    ("truncation", [f"params - {'61' * length}" for length in TRUNCATION_LENGTHS]),
    *[(case, [straddle(offset, char) for offset in offsets]) for case, char, offsets in STRADDLE],
    ("tails", [payload_line(b"a" * TAIL_WIDTH + tail) for tail in TAILS]),
    ("drift", [payload_line(payload) for payload in DRIFT]),
    ("nulls", ["null"]),
]


def name_hex(*parts: str) -> str:
    return "params mode=plain compact=0 full=0 name=" + "".join(parts)


# Hand-computed cells: (case, 0-based line index, expected text).
SELFTEST_CELLS = [
    ("modes", 0, "params mode=plain compact=0 full=0 name=-"),
    ("modes", 6, "params mode=compact compact=1 full=0 name=-"),
    ("modes", 12, "params mode=plain compact=0 full=0 name=-"),
    ("modes", 18, "params mode=fullscreen compact=0 full=1 name=-"),
    ("modes", 3, "params mode=plain compact=0 full=0 name=20"),
    ("names", 4, "params mode=plain compact=0 full=0 name=-"),
    ("names", 7, "params mode=plain compact=0 full=0 name=0a20"),
    ("names", 9, "params mode=plain compact=0 full=0 name=20"),
    ("truncation", 2, "params mode=plain compact=0 full=0 name=" + "61" * 34996),
    # 2-byte character: kept when its lead byte is written at 34996 (result ends
    # at 34996), kept whole when the boundary falls on its continuation (34997),
    # and popped when the lead byte itself is written at 34997.
    ("straddle2", 0, name_hex("61" * 34994, "c2a0")),
    ("straddle2", 1, name_hex("61" * 34995, "c2a0")),
    ("straddle2", 2, name_hex("61" * 34996)),
    # 3- and 4-byte characters carry the landing further out.
    ("straddle3", 1, name_hex("61" * 34994, "e18880")),
    ("straddle3", 2, name_hex("61" * 34995, "e18880")),
    ("straddle4", 3, name_hex("61" * 34995, "f09f9880")),
    ("straddle4", 4, name_hex("61" * 34996)),
    # String-tail guards: the droppable character in the last bytes is removed
    # (+1 byte behind it keeps the rest), and one byte short of it is invalid.
    ("tails", 0, name_hex("61" * 34990)),
    ("tails", 3, name_hex("61" * 34991)),
    ("tails", 8, name_hex("-")),
    # `\r` is dropped and controls become spaces, so `new_size` lags `pos`; the
    # landing follows `new_size`, not `pos`.
    ("drift", 0, name_hex("61" * 34990, "c2a0", "61" * 4)),
    ("drift", 1, name_hex("61" * 34994, "c2a0")),
    ("drift", 2, name_hex("61" * 34994, "20" * 2)),
    ("drift", 3, name_hex("61" * 34950, "20" * 10, "0a", "20" * 20, "c2a0", "61" * 3)),
    ("drift", 4, name_hex("61" * 34996)),
    ("nulls", 0, "null mode=plain compact=0 full=0 name=-"),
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
            at = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            lo = max(0, at - 20)
            print(f"DIFF {name} line {index + 1} at char {at}: "
                  f"oracle={a[lo:at + 20]!r} len={len(a)} rust={b[lo:at + 20]!r} len={len(b)}")
            return False
    if len(cpp) != len(rs):
        print(f"DIFF {name}: oracle lines={len(cpp)} rust lines={len(rs)}")
        return False
    return True


def landings(lines) -> str:
    """Name lengths of one case, so the truncation cut points are visible."""
    lengths = []
    for line in lines:
        name = line.split("name=", 1)[1]
        lengths.append(0 if name == "-" else len(name) // 2)
    return ",".join(str(length) for length in lengths)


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

    # One script for every case, not one per case: each probe launch costs ~1 s
    # (the exe is a 25 MB static link and Defender scans it), and the case
    # boundaries are recoverable because every command prints exactly one line.
    scripts_dir = WORK / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    script = scripts_dir / f"all_{os.getpid()}.txt"
    script.write_text(text)

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    started = time.time()
    try:
        cpp_rc, cpp_out, cpp_err = run(Path(args.cpp), script, env)
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if cpp_rc != 0:
            print(f"FAIL both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print("FLOOR FAIL: the oracle is not deterministic")
            return 1
    finally:
        script.unlink()

    expected = sum(len(body) for _, body in CASES)
    if len(cpp_out) != expected or len(rs_out) != expected:
        print(f"DIFF line count: commands={expected} oracle={len(cpp_out)} rust={len(rs_out)}")
        return 1

    total_lines = len(cpp_out) + len(rs_out)
    cpp_lines: dict[str, list[str]] = {}
    offset = 0
    for name, body in CASES:
        count = len(body)
        cpp_lines[name] = cpp_out[offset:offset + count]
        if not compare_lines(f"{name} narration", cpp_lines[name], rs_out[offset:offset + count]):
            return 1
        offset += count

    for name in ["truncation"] + [case for case, _, _ in STRADDLE]:
        print(f"  {name} landings={landings(cpp_lines[name])}")

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td/telegram/SentEmailCode.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/sent_email_code_diff.py
    uv run python tools/sent_email_code_diff.py --selftest

The oracle is `tools/fixtures/sent_email_code_probe.cpp` over `libtdcore.a`
(no `Td`, no actor, no clock). The face is the struct `td::SentEmailCode`:

  1. the object constructor copies `email_pattern_` verbatim and takes
     `length_`, then resets `code_length < 0 || code_length >= 100` to 0 with
     `LOG(ERROR)` -- the window is **[0, 100)**: 99 survives, 100 is reset;
  2. `is_empty()` is ONLY `email_address_pattern_.empty()` -- the code length
     never enters it;
  3. `get_email_address_authentication_code_info_object()` is nullptr when
     empty, otherwise `emailAddressAuthenticationCodeInfo(pattern, length)`.

Criteria:

  (a) narration line by line: `sec <hex pattern> <length>` and `def` print
      either `len=<v> empty=<0|1> obj=null` or
      `obj=<int32 class id> pattern=<hex> length=<v>`. The corpus is the cross
      product of the six lengths `-1, 0, 1, 99, 100, INT32_MAX` with five
      patterns -- empty, `a@b`, non-ASCII `é@b.c`, a 200-byte pattern, and a
      raw `a NUL b 0xff` pattern -- plus `def` and comment/blank lines. The
      pattern is printed as hex, so the non-ASCII, NUL and invalid-UTF-8 bytes
      must come back byte for byte;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning every quirk row, plus three
      mutual predictions -- the stored length is exactly `clamp(input)`, the
      object is absent iff the *pattern* is empty (not iff the length is 0),
      and every object's pattern hex is the input token verbatim.

`--check` cases: **none**. The face has no CHECK/UNREACHABLE on any reachable
path -- an out-of-window length is `LOG(ERROR)`ed and reset, which preserves
the two fields, so there is no abort pair to compare. The only other public
members are the `store`/`parse` templates. `LOG(ERROR)`'s stderr text is not
part of the criteria.

Measurement note: `len=` on the nullptr line is the code length the
constructor stored, read back through the public `store` template and decoded
with the byte-exact `TlParser`; without that read-back the clamp would be
invisible whenever the pattern is empty. `telegram_api::account_sentEmailCode`
has no field-taking constructor, so the probe fetches an all-default object
from a dummy TL buffer and then assigns the two public fields the face reads;
the parser's string sanitizing therefore never touches the pattern bytes under
test.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/sent_email_code_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/sent_email_code_probe.exe"
WORK = REPO / "work" / "sent_email_code"

# Hex tokens fed to `sec`. `-` is the empty pattern.
PATTERNS = {
    "empty": "-",
    "ascii": "613f62",  # "a@b"
    "nonascii": "c3a940622e63",  # "é@b.c" in UTF-8
    "long": "6162636465666768696a" * 20,  # 200 bytes: "abcdefghij" x 20
    "raw": "610062ff",  # a, NUL, b, 0xff -- not valid UTF-8
}

# The clamp window is [0, 100): -1 and 100 are outside it, INT32_MAX is far
# outside it, 99 is the last surviving value.
LENGTHS = [-1, 0, 1, 99, 100, 2147483647]

GROUP_ORDER = ["empty", "ascii", "nonascii", "long", "raw"]

CASES = [(f"lengths_{key}", [f"sec {PATTERNS[key]} {length}" for length in LENGTHS]) for key in GROUP_ORDER]
CASES += [
    # The default constructor: both fields at their defaults, so the object is
    # absent.
    ("default", ["def"]),
    # Comments and blank/whitespace-only lines are skipped without disturbing
    # the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "sec 613f62 5", "", "def"]),
]

# The face has no CHECK/UNREACHABLE: an invalid length is logged and reset, so
# there is no abort pair to compare.
CHECK_CASES: list[tuple[str, str]] = []

# Hand-computed cells: (case, 0-based line index, expected text). Quirk 1 (the
# [0, 100) window) is pinned at 99 / 100 / INT32_MAX / -1, quirk 2 (only the
# pattern decides emptiness) is pinned twice: an empty pattern with a valid
# length still yields no object, while a non-empty pattern with length 0
# yields one.
SELFTEST_CELLS = [
    ("lengths_empty", 0, "len=0 empty=1 obj=null"),
    ("lengths_empty", 1, "len=0 empty=1 obj=null"),
    ("lengths_empty", 2, "len=1 empty=1 obj=null"),
    ("lengths_empty", 3, "len=99 empty=1 obj=null"),
    ("lengths_empty", 4, "len=0 empty=1 obj=null"),
    ("lengths_empty", 5, "len=0 empty=1 obj=null"),
    ("lengths_ascii", 0, "obj=1151066659 pattern=613f62 length=0"),
    ("lengths_ascii", 1, "obj=1151066659 pattern=613f62 length=0"),
    ("lengths_ascii", 2, "obj=1151066659 pattern=613f62 length=1"),
    ("lengths_ascii", 3, "obj=1151066659 pattern=613f62 length=99"),
    ("lengths_ascii", 4, "obj=1151066659 pattern=613f62 length=0"),
    ("lengths_ascii", 5, "obj=1151066659 pattern=613f62 length=0"),
    ("lengths_nonascii", 0, "obj=1151066659 pattern=c3a940622e63 length=0"),
    ("lengths_nonascii", 2, "obj=1151066659 pattern=c3a940622e63 length=1"),
    ("lengths_long", 3, f"obj=1151066659 pattern={PATTERNS['long']} length=99"),
    ("lengths_long", 5, f"obj=1151066659 pattern={PATTERNS['long']} length=0"),
    ("lengths_raw", 0, "obj=1151066659 pattern=610062ff length=0"),
    ("lengths_raw", 2, "obj=1151066659 pattern=610062ff length=1"),
    ("default", 0, "len=0 empty=1 obj=null"),
    ("skips", 0, "obj=1151066659 pattern=613f62 length=5"),
    ("skips", 1, "len=0 empty=1 obj=null"),
]

# (case, [(pattern key, input length), ...]) for the derived predictions.
INPUTS = {
    **{f"lengths_{key}": [(key, length) for length in LENGTHS] for key in GROUP_ORDER},
}

DERIVED_CELLS = 3

EXPECTED_ROWS = {
    **{f"lengths_{key}": len(LENGTHS) for key in GROUP_ORDER},
    "default": 1,
    "skips": 2,
}

OBJECT_CLASS_ID = 1151066659  # td_api::emailAddressAuthenticationCodeInfo::ID


def clamp_length(length: int) -> int:
    return 0 if length < 0 or length >= 100 else length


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

    # Derived prediction 1+2: the stored length is exactly clamp(input), and the
    # object is absent iff the *pattern* is empty.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, (pattern_key, length) in enumerate(rows):
            if index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            line = lines[index]
            expected_length = str(clamp_length(length))
            if pattern_key == "empty":
                if field(line, "obj") != "null":
                    print(f"CHECK FAIL {name}[{index}]: empty pattern produced an object {line!r}")
                    ok = False
                if field(line, "empty") != "1":
                    print(f"CHECK FAIL {name}[{index}]: empty flag in {line!r}")
                    ok = False
                if field(line, "len") != expected_length:
                    print(f"CHECK FAIL {name}[{index}]: length {length} stored as {line!r}")
                    ok = False
            else:
                if field(line, "obj") != str(OBJECT_CLASS_ID):
                    print(f"CHECK FAIL {name}[{index}]: wrong object {line!r}")
                    ok = False
                if field(line, "length") != expected_length:
                    print(f"CHECK FAIL {name}[{index}]: length {length} stored as {line!r}")
                    ok = False
                # Derived prediction 3: the pattern bytes round-trip verbatim.
                if field(line, "pattern") != PATTERNS[pattern_key]:
                    print(f"CHECK FAIL {name}[{index}]: pattern changed in {line!r}")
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
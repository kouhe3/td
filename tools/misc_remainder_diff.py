"""Judge seven pure helpers of `td/telegram/misc.cpp` (docs/facts.md F312):

  check_currency_amount            (cur)
  validate_bot_language_code       (lang)
  is_valid_color                   (color)
  get_premium_duration_day_count   (prem)
  get_premium_duration_month_count (premd)
  find_authentication_codes        (code)
  is_empty_string                  (empty)

Oracle: tools/fixtures/misc_remainder_probe.cpp over the real misc.cpp.
Rust:   rust/src/bin/misc_remainder_probe.rs (independent reimplementation).

None of the seven functions has a reachable CHECK/assert, so CHECK_CASES is
empty and neither probe takes `--check`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/misc_remainder_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/misc_remainder_probe.exe"
WORK = REPO / "work" / "misc_remainder"

CASES = [
    (
        "currency",
        [
            # MAX_AMOUNT is 9999'9999'9999 = 999'999'999'999 (twelve nines)
            "cur 999999999999",
            "cur 1000000000000",
            "cur -999999999999",
            "cur -1000000000000",
            "cur 999999999998",
            "cur -999999999998",
            "cur 0",
            "cur 1",
            "cur -1",
            "cur 9223372036854775807",
            "cur -9223372036854775808",
        ],
    ),
    (
        "language",
        [
            "lang -",  # empty is OK
            "lang a",  # 1 char
            "lang en",  # 2 lowercase
            "lang zz",  # 2 lowercase, range top
            "lang az",  # 2 lowercase, both ends
            "lang eng",  # 3 chars
            "lang EN",  # uppercase
            "lang En",  # mixed
            "lang e1",  # digit
            "lang hex-e9",  # single non-ASCII byte
            "lang hex-e4bda0",  # U+4F60, 3 bytes
            "lang aa",
            "lang ez",
            "lang hex-e2808b",  # ZERO WIDTH SPACE, 3 bytes
            "lang hex-656e",  # "en" through hex
        ],
    ),
    (
        "colors",
        [
            "color -1",
            "color 0",
            "color 1",
            "color 16777215",  # 0xFFFFFF
            "color 16777216",  # 0x1000000
            "color 2147483647",
            "color -2147483648",
            "color -16777216",
            "color 8388608",  # 0x800000
        ],
    ),
    (
        "premium_months",
        [
            "prem -1",
            "prem 0",
            "prem 1",
            "prem 29",
            "prem 30",
            "prem 45",
            "prem 90",
            "prem 10000000",
            "prem 10000001",
            "prem 2147483647",
            "prem -2147483648",
            "prem 12",
        ],
    ),
    (
        "premium_days",
        [
            "premd -1",
            "premd 0",
            "premd 1",
            "premd 29",
            "premd 30",
            "premd 31",
            "premd 45",
            "premd 60",
            "premd 90",
            "premd 10000000",
            "premd 10000001",
            "premd -31",
            "premd 2147483647",
            "premd -2147483648",
            "premd 59",
            "premd 61",
        ],
    ),
    (
        "auth_codes",
        [
            "code -",  # empty text
            "code 1",  # runs of 1..8 bare digits
            "code 12",
            "code 1234",
            "code 12345",
            "code 123456",
            "code 1234567",
            "code 12345678",
            "code -12345",  # leading hyphen
            "code 12345-",  # trailing hyphen
            "code 123-45",  # middle hyphen
            "code 12-345",
            "code 1234-5",
            "code 123-4567",
            "code 12345-67890",  # 10 digits after concatenation: dropped
            "code 1-2-3-4-5",
            "code 1234567-8",  # 8 digits: dropped
            "code 1234567890",
            "code hex-612031323334352062",  # "a 12345 b"
            "code hex-31323334352031323334353637",  # "12345 1234567"
            "code hex-e2808b3132333435e2808b",  # ZWSP 12345 ZWSP
            "code 12345a12345",  # letter between two valid runs
            "code 1234-5678",
            "code hex-31322d33343520",  # "12-345 "
            "code --",  # hyphens only
        ],
    ),
    (
        "empty_strings",
        [
            "empty -",
            "empty hex-20",  # " "
            "empty hex-09",  # "\t"
            "empty hex-0a",  # "\n"
            "empty hex-00",  # "\0" (td::is_space)
            "empty hex-0d",  # "\r"
            "empty hex-e2808b",  # ZERO WIDTH SPACE
            "empty hex-efbbbf",  # BYTE ORDER MARK
            "empty hex-c2a0",  # NO-BREAK SPACE
            "empty hex-e280ae",  # RIGHT-TO-LEFT OVERRIDE
            "empty hex-e38080",  # U+3000 in space_characters
            "empty hex-e28080",  # U+2000 in space_characters
            "empty hex-e2808c",  # ZERO WIDTH NON-JOINER
            "empty hex-e2808f",  # RIGHT-TO-LEFT MARK
            "empty hex-e2808be2808c",
            "empty hex-20e2808b",
            "empty hello",  # ordinary text
            "empty hex-6120",  # "a "
            "empty hex-20e2808b20",
            "empty hex-c3a9",  # U+00E9, 2 bytes
            "empty hex-e4bda0",  # U+4F60, 3 bytes
            "empty hex-e2808b61",  # ZWSP + "a"
            "empty hex-f09f9880",  # U+1F600 emoji
            "empty hex-e1a08e",  # U+180E in space_characters
            "empty hex-e1a08e61",
            "empty hex-efbfbc",  # U+FFFC in space_characters
            "empty hex-e2a080",  # U+2800 in space_characters
            "empty hex-e2819f",  # U+205F in space_characters
            "empty hex-e280af",  # U+202F in space_characters
            "empty hex-e2808a",  # U+200A in space_characters
            "empty hex-e19a80",  # U+1680 in space_characters
            "empty hex-f3a08080",  # U+E0000 tag character, the 0xF3 branch
            "empty hex-f3a0808061",  # U+E0000 + "a"
            "empty hex-f3a08180",  # U+E0040, the 0xF3 branch
            "empty hex-0b",  # "\v"
            "empty hex-e2",  # truncated 3-byte space character
            "empty hex-e280",
            "empty hex-f3a080",  # 0xF3 branch without the 4th byte
            "empty hex-f3a08061",  # U+E0001, a single 4-byte tag character
            "empty hex-efbb",  # truncated BOM
            "empty hex-efbbbf61",  # BOM + "a": the BOM is not a space character
            "empty hex-c2",  # truncated NBSP
            "empty hex-e2808b20e2808b",
        ],
    ),
]

# None of the seven functions has a reachable CHECK, so there is nothing to
# abort-compare.
CHECK_CASES = []

# Hand-computed cells: (case, 0-based line index, expected text), derived from
# the C++ source, not from oracle output.
SELFTEST_CELLS = [
    ("currency", 0, "cur a=999999999999 valid=1"),
    ("currency", 1, "cur a=1000000000000 valid=0"),
    ("currency", 2, "cur a=-999999999999 valid=1"),
    ("currency", 3, "cur a=-1000000000000 valid=0"),
    ("currency", 10, "cur a=-9223372036854775808 valid=0"),
    ("language", 0, "lang ok=1 code=0 msg=OK"),
    ("language", 1, "lang ok=0 code=400 msg=Invalid language code specified"),
    ("language", 2, "lang ok=1 code=0 msg=OK"),
    ("language", 5, "lang ok=0 code=400 msg=Invalid language code specified"),
    ("language", 6, "lang ok=0 code=400 msg=Invalid language code specified"),
    ("language", 10, "lang ok=0 code=400 msg=Invalid language code specified"),
    ("colors", 0, "color c=-1 valid=0"),
    ("colors", 3, "color c=16777215 valid=1"),
    ("colors", 4, "color c=16777216 valid=0"),
    ("premium_months", 0, "prem m=-1 days=7"),
    ("premium_months", 1, "prem m=0 days=7"),
    ("premium_months", 2, "prem m=1 days=30"),
    ("premium_months", 5, "prem m=45 days=1368"),
    ("premium_months", 7, "prem m=10000000 days=304166666"),
    ("premium_months", 8, "prem m=10000001 days=7"),
    ("premium_days", 0, "premd d=-1 months=1"),
    ("premium_days", 1, "premd d=0 months=1"),
    ("premium_days", 7, "premd d=60 months=2"),
    ("premium_days", 9, "premd d=10000000 months=333333"),
    ("premium_days", 12, "premd d=2147483647 months=71582788"),
    ("auth_codes", 3, "code n=0"),
    ("auth_codes", 4, "code n=1 12345"),
    ("auth_codes", 10, "code n=1 12345"),
    ("auth_codes", 13, "code n=1 1234567"),
    ("auth_codes", 14, "code n=0"),
    ("auth_codes", 15, "code n=1 12345"),
    ("auth_codes", 19, "code n=2 12345 1234567"),
    ("auth_codes", 21, "code n=2 12345 12345"),
    ("empty_strings", 0, "empty v=1"),
    ("empty_strings", 9, "empty v=1"),
    ("empty_strings", 16, "empty v=0"),
    ("empty_strings", 20, "empty v=0"),
    ("empty_strings", 31, "empty v=1"),
    ("empty_strings", 32, "empty v=0"),
    ("empty_strings", 33, "empty v=1"),
    ("empty_strings", 35, "empty v=0"),
    ("empty_strings", 36, "empty v=0"),
    ("empty_strings", 37, "empty v=0"),
    ("empty_strings", 38, "empty v=1"),
    ("empty_strings", 42, "empty v=1"),
    ("auth_codes", 24, "code n=0"),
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


def compare_lines(name: str, cpp, rs) -> bool:
    for index, (a, b) in enumerate(zip(cpp, rs)):
        if a != b:
            print(f"DIFF {name} narration line {index + 1}: oracle={a!r} rust={b!r}")
            return False
    if len(cpp) != len(rs):
        print(f"DIFF {name}: oracle lines={len(cpp)} rust lines={len(rs)}")
        return False
    return True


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
        if not compare_lines(name, cpp_out, rs_out):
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
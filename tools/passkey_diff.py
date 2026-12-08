"""Judge `td/telegram/Passkey.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/passkey_diff.py
    uv run python tools/passkey_diff.py --selftest

The oracle is `tools/fixtures/passkey_probe.cpp` over `libtdcore.a` (no `Td`,
no actor, no clock). The face is the class `td::Passkey`:

  1. the constructor copies five fields verbatim, in order: `id_`, `name_`,
     `added_date_` (= `passkey->date_`), `last_usage_date_`,
     `software_custom_emoji_id_` (= `passkey->software_emoji_id_`);
  2. then runs `if (!software_custom_emoji_id_.is_valid() &&
     software_custom_emoji_id_ != CustomEmojiId()) { LOG(ERROR); reset; }`.

     `is_valid()` is `id != 0` and `CustomEmojiId()` is `id == 0`, so the
     condition is `A && !A`. **Pre-registered prediction: the guard is always
     false**, so every emoji id -- 0, 1, -1, INT64_MIN, INT64_MAX -- reaches
     the object unchanged and there is no reset path to observe.

     With `A = is_valid()` the C++ condition is `!A && A`. The Rust side keeps
     it written out (not simplified) so a future change to either predicate is
     still mirrored. The consequence is recorded, not hidden: **deleting the
     guard** in the Rust side leaves every output line identical, which is the
     evidence that the branch is dead code rather than a behaviour nobody
     happened to exercise.

     The dual mutation is NOT equivalent and the instrument says so: replacing
     `&&` with `||` turns the contradiction `!A && A` into the tautology
     `!A || A`, fires the reset for every non-zero id, and reds the lane at
     `emoji` line 1. That measurement is why the recorded equivalent mutation
     is the deletion, not the flip.

  3. `get_passkey_object()` copies all five members into `td_api::passkey` and
     never returns nullptr.

Criteria:

  (a) narration line by line: `pk <hex id> <hex name> <added> <used> <emoji>`
      prints `pk id=<hex> name=<hex> added=<v> used=<v> emoji=<v> obj=<int32
      class id> outid=<hex> outname=<hex> outadded=<v> outused=<v>
      outemoji=<v>`. The corpus covers the five emoji boundaries `0, 1, -1,
      INT64_MIN, INT64_MAX`, out-of-range dates `0, -1, INT32_MAX` (and
      INT32_MIN), a non-ASCII + NUL name, an empty name/id, a 100-byte name,
      and comment/blank lines. Hex gives byte-exact read-back of NUL and
      non-ASCII bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning every quirk row, plus four
      mutual predictions -- the emoji id is stored verbatim for every input
      (i.e. the guard never fires), `id`/`name` round-trip byte for byte, the
      stored dates are exactly the int32 inputs, and the `out*=` group read
      from a second `get_passkey_object()` call equals the first group.

`--check` cases: **none**. The face has no CHECK/UNREACHABLE on any path -- the
guard only `LOG(ERROR)`s when it fires and it cannot fire -- so there is no
abort pair to compare. The instrument asserts the absence in the source rather
than leaving an empty channel unexplained. `LOG(ERROR)`'s stderr text is not
part of the criteria.

Measurement note: the five members are only observable through
`get_passkey_object()`, so both the main group and the `out*=` group are read
through it; the second call is what would catch a getter that mutates state.
`telegram_api::passkey` is `final` with a default constructor only, so the
probe fills its public fields directly (a dummy-TL fetch would route the
strings through `TlBufferParser`'s sanitizing).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/passkey_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/passkey_probe.exe"
WORK = REPO / "work" / "passkey"

BASE_ID = "a1b2c3"  # "a1 b2 c3"
NAME_ASCII = "6e616d65"  # "name"
NAME_MIXED = "c3a90062"  # "é", NUL, "b" -- non-ASCII and a NUL in one token
NAME_LONG = "6e" * 100  # 100 bytes: "n" x 100

# Every emoji id must survive the `A && !A` guard: 0 and 1 around the boundary,
# -1 just past it, then both int64 extremes.
EMOJIS = [0, 1, -1, -9223372036854775808, 9223372036854775807]

# Dates are int32 and copied, never validated: 0 (the "unset" value), -1,
# INT32_MAX and INT32_MIN all pass through verbatim.
DATES = [
    (0, 0),
    (0, -1),
    (-1, 0),
    (2147483647, 2147483647),
    (2147483647, 0),
    (-2147483648, 2147483647),
]

NAMES = [
    f"pk {BASE_ID} {NAME_MIXED} 1 2 0",
    f"pk {BASE_ID} - 1 2 0",
    f"pk {BASE_ID} {NAME_LONG} 1 2 0",
    f"pk - {NAME_MIXED} 1 2 0",
]

IDS = [
    "pk - - 0 0 0",
    "pk 00 00 0 0 -1",
    f"pk 00010203ff {NAME_MIXED} -1 5 1",
]

CASES = [
    ("emoji", [f"pk {BASE_ID} {NAME_ASCII} 1700000000 1700000001 {emoji}" for emoji in EMOJIS]),
    ("dates", [f"pk {BASE_ID} {NAME_ASCII} {added} {used} 5" for added, used in DATES]),
    ("names", NAMES),
    ("ids", IDS),
    # Comments and blank/whitespace-only lines are skipped without disturbing
    # the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "pk a1b2c3 6e 7 8 0", "", "pk - 6e 7 8 9"]),
]

# The face has no CHECK/UNREACHABLE: the guard's only side effect is a
# LOG(ERROR) that cannot happen, so there is no abort pair to compare. The
# absence is asserted against the source in the selftest instead.
CHECK_CASES: list[tuple[str, str]] = []

OBJECT_CLASS_ID = -1200601505  # td_api::passkey::ID


def i32(value: int) -> int:
    """Truncate a literal the way `static_cast<int32>` does on the oracle."""
    return (value + 0x80000000) % 0x100000000 - 0x80000000


def unhex(token: str) -> str:
    return "" if token == "-" else token


def row(id_hex: str, name_hex: str, added: int, used: int, emoji: int) -> str:
    id_hex = unhex(id_hex)
    name_hex = unhex(name_hex)
    added = i32(added)
    used = i32(used)
    return (
        f"pk id={id_hex} name={name_hex} added={added} used={used} emoji={emoji} "
        f"obj={OBJECT_CLASS_ID} outid={id_hex} outname={name_hex} "
        f"outadded={added} outused={used} outemoji={emoji}"
    )


# Hand-computed cells: (case, 0-based line index, expected text). The guard is
# pinned at all five emoji boundaries, the date copy at 0 / -1 / INT32_MAX /
# INT32_MIN, and the byte copies at a non-ASCII + NUL name, an empty name, a
# 100-byte name and an empty id.
SELFTEST_CELLS = [
    (
        "emoji",
        0,
        "pk id=a1b2c3 name=6e616d65 added=1700000000 used=1700000001 emoji=0 obj=-1200601505 "
        "outid=a1b2c3 outname=6e616d65 outadded=1700000000 outused=1700000001 outemoji=0",
    ),
    (
        "emoji",
        1,
        "pk id=a1b2c3 name=6e616d65 added=1700000000 used=1700000001 emoji=1 obj=-1200601505 "
        "outid=a1b2c3 outname=6e616d65 outadded=1700000000 outused=1700000001 outemoji=1",
    ),
    (
        "emoji",
        2,
        "pk id=a1b2c3 name=6e616d65 added=1700000000 used=1700000001 emoji=-1 obj=-1200601505 "
        "outid=a1b2c3 outname=6e616d65 outadded=1700000000 outused=1700000001 outemoji=-1",
    ),
    (
        "emoji",
        3,
        "pk id=a1b2c3 name=6e616d65 added=1700000000 used=1700000001 emoji=-9223372036854775808 "
        "obj=-1200601505 outid=a1b2c3 outname=6e616d65 outadded=1700000000 outused=1700000001 "
        "outemoji=-9223372036854775808",
    ),
    (
        "emoji",
        4,
        "pk id=a1b2c3 name=6e616d65 added=1700000000 used=1700000001 emoji=9223372036854775807 "
        "obj=-1200601505 outid=a1b2c3 outname=6e616d65 outadded=1700000000 outused=1700000001 "
        "outemoji=9223372036854775807",
    ),
    ("dates", 0, row(BASE_ID, NAME_ASCII, 0, 0, 5)),
    ("dates", 1, row(BASE_ID, NAME_ASCII, 0, -1, 5)),
    ("dates", 2, row(BASE_ID, NAME_ASCII, -1, 0, 5)),
    ("dates", 3, row(BASE_ID, NAME_ASCII, 2147483647, 2147483647, 5)),
    ("dates", 5, row(BASE_ID, NAME_ASCII, -2147483648, 2147483647, 5)),
    (
        "names",
        0,
        "pk id=a1b2c3 name=c3a90062 added=1 used=2 emoji=0 obj=-1200601505 "
        "outid=a1b2c3 outname=c3a90062 outadded=1 outused=2 outemoji=0",
    ),
    (
        "names",
        1,
        "pk id=a1b2c3 name= added=1 used=2 emoji=0 obj=-1200601505 "
        "outid=a1b2c3 outname= outadded=1 outused=2 outemoji=0",
    ),
    ("names", 2, row(BASE_ID, NAME_LONG, 1, 2, 0)),
    ("names", 3, row("-", NAME_MIXED, 1, 2, 0)),
    (
        "ids",
        0,
        "pk id= name= added=0 used=0 emoji=0 obj=-1200601505 "
        "outid= outname= outadded=0 outused=0 outemoji=0",
    ),
    (
        "ids",
        1,
        "pk id=00 name=00 added=0 used=0 emoji=-1 obj=-1200601505 "
        "outid=00 outname=00 outadded=0 outused=0 outemoji=-1",
    ),
    ("ids", 2, row("00010203ff", NAME_MIXED, -1, 5, 1)),
    ("skips", 0, row("a1b2c3", "6e", 7, 8, 0)),
    ("skips", 1, row("-", "6e", 7, 8, 9)),
]

# (case, [(id token, name token, added, used, emoji), ...]) for the derived
# predictions.
INPUTS = {
    "emoji": [(BASE_ID, NAME_ASCII, 1700000000, 1700000001, emoji) for emoji in EMOJIS],
    "dates": [(BASE_ID, NAME_ASCII, added, used, 5) for added, used in DATES],
    "names": [
        (BASE_ID, NAME_MIXED, 1, 2, 0),
        (BASE_ID, "-", 1, 2, 0),
        (BASE_ID, NAME_LONG, 1, 2, 0),
        ("-", NAME_MIXED, 1, 2, 0),
    ],
    "ids": [
        ("-", "-", 0, 0, 0),
        ("00", "00", 0, 0, -1),
        ("00010203ff", NAME_MIXED, -1, 5, 1),
    ],
    "skips": [
        ("a1b2c3", "6e", 7, 8, 0),
        ("-", "6e", 7, 8, 9),
    ],
}

DERIVED_CELLS = 4

EXPECTED_ROWS = {
    "emoji": len(EMOJIS),
    "dates": len(DATES),
    "names": len(NAMES),
    "ids": len(IDS),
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


def check_no_aborts() -> bool:
    """The lane declares `CHECK_CASES = none`; prove it against the source."""
    if CHECK_CASES:
        print("CHECK FAIL: CHECK_CASES must stay empty for this lane")
        return False
    text = (REPO / "td/telegram/Passkey.cpp").read_text(encoding="utf-8")
    for token in ("CHECK(", "UNREACHABLE"):
        if token in text:
            print(f"CHECK FAIL: abort pair {token!r} present in td/telegram/Passkey.cpp")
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

    for name, count in EXPECTED_ROWS.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, (id_token, name_token, added, used, emoji) in enumerate(rows):
            if index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            line = lines[index]
            # Derived prediction 1: the emoji id is stored verbatim -- the
            # `A && !A` guard has no reachable reset branch.
            if field(line, "emoji") != str(emoji) or field(line, "outemoji") != str(emoji):
                print(f"CHECK FAIL {name}[{index}]: emoji changed in {line!r}")
                ok = False
            # Derived prediction 2: id/name round-trip byte for byte.
            if field(line, "id") != unhex(id_token) or field(line, "outid") != unhex(id_token):
                print(f"CHECK FAIL {name}[{index}]: id changed in {line!r}")
                ok = False
            if field(line, "name") != unhex(name_token) or field(line, "outname") != unhex(name_token):
                print(f"CHECK FAIL {name}[{index}]: name changed in {line!r}")
                ok = False
            # Derived prediction 3: dates are exactly the int32 inputs.
            if field(line, "added") != str(i32(added)) or field(line, "used") != str(i32(used)):
                print(f"CHECK FAIL {name}[{index}]: date changed in {line!r}")
                ok = False
            # Derived prediction 4: a second getter call returns the same
            # object (the getter copies and never mutates the passkey).
            for key, out in (("id", "outid"), ("name", "outname"), ("added", "outadded"), ("used", "outused"), ("emoji", "outemoji")):
                if field(line, key) != field(line, out):
                    print(f"CHECK FAIL {name}[{index}]: {key} != {out} in {line!r}")
                    ok = False
            if field(line, "obj") != str(OBJECT_CLASS_ID):
                print(f"CHECK FAIL {name}[{index}]: wrong object {line!r}")
                ok = False

    if not check_no_aborts():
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
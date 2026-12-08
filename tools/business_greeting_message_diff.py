"""Judge `td/telegram/BusinessGreetingMessage.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/business_greeting_message_diff.py
    uv run python tools/business_greeting_message_diff.py --selftest

The oracle is `tools/fixtures/business_greeting_message_probe.cpp` over
`libtdcore.a` (no `Td` for the judged half; the object/input builders need one
and `add_dependencies` only touches a private `Dependencies` set). The face is
the two constructors, `is_valid`/`is_empty`, `operator==` and `operator<<`:

  * the wire constructor copies the shortcut and recipients (plain
    `businessRecipients`), then clamps `no_activity_days / 7 * 7` into
    `[7, 28]` with C++ truncating division (-8 -> 7, 35 -> 28);
  * the td_api constructor leaves a fully default object for any
    `inactivity_days` outside {7,14,21,28}, otherwise copies the shortcut,
    recipients (`allow_excluded = false`) and days;
  * `is_valid` is `0 < shortcut <= 1999999999`; `is_empty` negates it;
  * `operator<<` is `greeting message shortcut <id> <recipients> after <days>
    inactivity days`.

Criteria:

  (a) narration line by line over five fixed cases: shortcut-validity edges,
      twenty wire day values around every 7-day boundary plus negative and
      int32 extremes, the same day values through the td_api constructor, user
      filtering/duplicate retention, all recipient switch patterns, `tdnull`,
      and six `==` shapes including the clamp collapse (wire 0 and 7 are equal);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: the judged paths have no `CHECK`/`UNREACHABLE`; a null wire
      pointer would dereference (UB) and is not fed;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- the wire days are the documented clamp, every td_api row is either
      the echo or the all-default rejection, and the print is the three parts
      joined.

Unmeasured (printed below): the two `Td` builders, `add_dependencies`, a null
wire pointer (UB), `store`/`parse`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_greeting_message_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_greeting_message_probe.exe"
WORK = REPO / "work" / "business_greeting_message"

MAX_USER_ID = (1 << 40) - 1
MAX_SHORTCUT = 1999999999

WIRE_SPECS = [
    # (shortcut, users, flags5, days)
    ("0", "-", "00000", "0"),
    ("1", "-", "00000", "0"),
    ("1", "5", "10101", "0"),
    (str(MAX_SHORTCUT), "-", "00000", "0"),
    (str(MAX_SHORTCUT + 1), "-", "00000", "0"),
    ("-1", "-", "00000", "0"),
    ("2147483647", "-", "00000", "0"),
    ("1", "0,-1,1099511627775,1099511627776,5,5", "11111", "7"),
    ("1", "-", "00000", "1"),
    ("1", "-", "00000", "6"),
    ("1", "-", "00000", "7"),
    ("1", "-", "00000", "8"),
    ("1", "-", "00000", "13"),
    ("1", "-", "00000", "14"),
    ("1", "-", "00000", "15"),
    ("1", "-", "00000", "20"),
    ("1", "-", "00000", "21"),
    ("1", "-", "00000", "22"),
    ("1", "-", "00000", "27"),
    ("1", "-", "00000", "28"),
    ("1", "-", "00000", "29"),
    ("1", "-", "00000", "35"),
    ("1", "-", "00000", "-1"),
    ("1", "-", "00000", "-7"),
    ("1", "-", "00000", "-8"),
    ("1", "-", "00000", "-2147483648"),
    ("1", "-", "00000", "2147483647"),
]

TD_SPECS = [
    # (shortcut, chat_ids, flags5, days)
    ("7", "42,-5,43", "01010", "7"),
    ("7", "-", "00000", "14"),
    ("7", "-", "00000", "21"),
    ("7", "-", "00000", "28"),
    ("0", "42", "00000", "7"),
    (str(MAX_SHORTCUT + 1), "-", "00000", "7"),
    ("7", "-", "00000", "0"),
    ("7", "-", "00000", "6"),
    ("7", "-", "00000", "8"),
    ("7", "-", "00000", "13"),
    ("7", "-", "00000", "15"),
    ("7", "-", "00000", "20"),
    ("7", "-", "00000", "22"),
    ("7", "-", "00000", "27"),
    ("7", "-", "00000", "29"),
    ("7", "-", "00000", "35"),
    ("7", "-", "00000", "-7"),
    ("7", "42", "00001", "28"),
]

EQ_SPECS = [
    # identical
    ("1", "5", "10101", "7", "1", "5", "10101", "7"),
    # the wire clamp collapses 0 and 7 into the same object
    ("1", "-", "00000", "0", "1", "-", "00000", "7"),
    # different shortcut
    ("1", "-", "00000", "7", "2", "-", "00000", "7"),
    # different recipient
    ("1", "5", "00000", "7", "1", "6", "00000", "7"),
    # different switch
    ("1", "-", "00000", "7", "1", "-", "10000", "7"),
    # 0 and 35 clamp apart (7 vs 28)
    ("1", "-", "00000", "0", "1", "-", "00000", "35"),
]

CASES = [
    ("wire", ["wire " + " ".join(spec) for spec in WIRE_SPECS]),
    ("td", ["td " + " ".join(spec) for spec in TD_SPECS]),
    ("nulls", ["tdnull"]),
    ("eq", ["eq " + ":".join(spec[:4]) + " ;; " + ":".join(spec[4:]) for spec in EQ_SPECS]),
    ("skips", ["# comment", "", "   # indented", "wire 1 - 00000 7", "", "tdnull"]),
]

CHECK_CASES = []

SELFTEST_CELLS = [
    (
        "wire",
        0,
        "wire valid=0 empty=1 shortcut=0 recips="
        + b"received by {}".hex()
        + " days=7 print="
        + b"greeting message shortcut 0 received by {} after 7 inactivity days".hex(),
    ),
    (
        "wire",
        2,
        "wire valid=1 empty=0 shortcut=1 recips="
        + b"received by all private chats except {user 5}, contacts , existing chats "
        .hex()
        + " days=7 print="
        + b"greeting message shortcut 1 received by all private chats except {user 5}, contacts , existing chats  after 7 inactivity days".hex(),
    ),
]

EXPECTED_ROWS = {"wire": 27, "td": 18, "nulls": 1, "eq": 6, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "Td_builders: get_business_greeting_message_settings_object / "
    "get_input_business_greeting_message need a live Td",
    "add_dependencies: only the private user set of Dependencies changes",
    "wire_null: the wire constructor dereferences the pointer (UB)",
    "store_parse: the TL storer/parser templates are off-lane",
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


def decode_hex(value: str) -> bytes:
    return b"" if value == "-" else bytes.fromhex(value)


def wire_days(days: int) -> int:
    # C++ `clamp(days / 7 * 7, 7, 28)` with truncating division.
    truncated = int(days / 7) * 7
    return min(28, max(7, truncated))


def recipients_text(users, flags) -> str:
    existing, new, contacts, non_contacts, exclude = flags
    out = "received by "
    if exclude:
        out += "all private chats except "
    out += "{" + ", ".join(f"user {user}" for user in users) + "}"
    if contacts:
        out += ", contacts "
    if non_contacts:
        out += ", non-contacts "
    if existing:
        out += ", existing chats "
    if new:
        out += ", new chats "
    return out


def parse_flags5(token: str):
    return [bit == "1" for bit in token]


def valid_user_ids(ids):
    return [user for user in ids if 0 < user <= MAX_USER_ID]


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

    # Prediction 1: wire days are the documented clamp.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("wire", []), WIRE_SPECS)):
        if field(row, "days") != str(wire_days(int(spec[3]))):
            print(f"CHECK FAIL wire[{index}]: days is not the clamp {row!r}")
            ok = False

    # Prediction 2: td rows are either the echo or the all-default rejection.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("td", []), TD_SPECS)):
        shortcut = int(spec[0])
        days = int(spec[3])
        if days in (7, 14, 21, 28):
            users = valid_user_ids(int(chat) for chat in spec[1].split(",") if chat != "-")
            expected_recips = recipients_text(users, parse_flags5(spec[2])).encode()
            if (
                field(row, "shortcut") != spec[0]
                or field(row, "days") != spec[3]
                or decode_hex(field(row, "recips")) != expected_recips
            ):
                print(f"CHECK FAIL td[{index}]: valid row is not the echo {row!r}")
                ok = False
        else:
            if (
                field(row, "shortcut") != "0"
                or field(row, "days") != "0"
                or decode_hex(field(row, "recips")) != b"received by {}"
            ):
                print(f"CHECK FAIL td[{index}]: rejected row is not the default {row!r}")
                ok = False

    # Prediction 3: the print is the three parts joined.
    for name in ("wire", "td", "nulls"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            parts = (
                b"greeting message shortcut "
                + field(row, "shortcut").encode()
                + b" "
                + decode_hex(field(row, "recips"))
                + b" after "
                + field(row, "days").encode()
                + b" inactivity days"
            )
            if decode_hex(field(row, "print")) != parts:
                print(f"CHECK FAIL {name}[{index}]: print is not the three parts {row!r}")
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
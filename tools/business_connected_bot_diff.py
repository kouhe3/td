"""Judge `td/telegram/BusinessConnectedBot.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/business_connected_bot_diff.py
    uv run python tools/business_connected_bot_diff.py --selftest

The oracle is `tools/fixtures/business_connected_bot_probe.cpp` over
`libtdcore.a` (no `Td` for the judged half; the two object builders need a live
`Td` and are out of scope). The face is the two constructors, `is_valid`,
`operator==` and `operator<<`:

  * the wire constructor `CHECK`s the pointer (an abort pair), copies the bot id
    verbatim, builds recipients through the `businessBotRecipients` overload
    (users + exclude_users + five switches) and rights through the wire
    overload, and copies device/location/date;
  * the td_api constructor maps `chat_ids`/`excluded_chat_ids` through
    `DialogId` (User only) with `allow_excluded = true`, reads rights through
    the td_api overload, and leaves device/location/date at their defaults;
  * `is_valid` is `0 < user <= 2^40 - 1`;
  * `operator<<` is `connected bot user <id> <recipients> with <rights>` --
    device, location and date are NOT printed;
  * `operator==` compares all six fields, so two bots can print identically
    and still be unequal.

Criteria:

  (a) narration line by line over seven fixed cases: bot-id validity edges,
      filtered user ids (0/negative/2^40/duplicates), the five recipient
      switches, all-zero/all-one rights, raw device/location bytes including
      NUL and invalid UTF-8, date extremes, User/Chat/Channel/Secret dialog ids
      in the td_api constructor, both null/default arms, and seven `==` shapes
      where device/location/date differ but the print does not;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair (`--check wirenull`): the wire constructor with a null
      pointer dies at `CHECK(connected_bot != nullptr)`;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- the print is exactly the three parts joined, the td_api/default
      rows keep empty device/location and date 0 while the wire rows echo the
      command, and `==` is `print` plus the three hidden fields.

Unmeasured (printed below): the two object builders (`Td`), `store`/`parse`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_connected_bot_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_connected_bot_probe.exe"
WORK = REPO / "work" / "business_connected_bot"

ZERO14 = "0" * 14
ONES14 = "1" * 14

WIRE_SPECS = [
    # (bot, users, exusers, flags5, rights14, device, location, date)
    ("0", "-", "-", "00000", ZERO14, "-", "-", "0"),
    ("-1", "-", "-", "00000", ZERO14, "-", "-", "0"),
    ("1099511627775", "-", "-", "00000", ZERO14, "-", "-", "0"),
    ("1099511627776", "-", "-", "00000", ZERO14, "-", "-", "0"),
    ("9223372036854775807", "-", "-", "00000", ZERO14, "-", "-", "0"),
    ("42", "5", "-", "00000", ZERO14, "-", "-", "1"),
    ("42", "0,-1,1099511627775,1099511627776", "-", "10101", "10101010101010", "-", "-", "-1"),
    ("42", "5,5", "6,6", "11111", ONES14, "00ff", "ffff", "2147483647"),
    ("42", "7", "8", "11111", ONES14, "-", "-", "-2147483648"),
]

TD_SPECS = [
    # (bot, chat_ids, excluded_chat_ids, flags5, rights14)
    ("42", "-", "-", "00000", ZERO14),
    ("42", "42", "-", "00000", ZERO14),
    ("42", "42,-5,-1000000000003,-1999999999996", "-", "01010", "10000000000001"),
    ("42", "42", "43", "00001", "11111111111111"),
    ("42", "42", "43", "00000", "11111111111111"),
    ("42", "0", "0", "11111", "01010101010101"),
]

EQ_SPECS = [
    # identical
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "42", "5", "6", "01101", "10000000000000", "6869", "7879", "123"),
    # bot id differs
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "43", "5", "6", "01101", "10000000000000", "6869", "7879", "123"),
    # one recipient switch differs
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "42", "5", "6", "01100", "10000000000000", "6869", "7879", "123"),
    # one rights bit differs
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "42", "5", "6", "01101", "10000000000001", "6869", "7879", "123"),
    # device only (print identical)
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "42", "5", "6", "01101", "10000000000000", "6868", "7879", "123"),
    # location only (print identical)
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "42", "5", "6", "01101", "10000000000000", "6869", "7878", "123"),
    # date only (print identical)
    ("42", "5", "6", "01101", "10000000000000", "6869", "7879", "123",
     "42", "5", "6", "01101", "10000000000000", "6869", "7879", "124"),
]


def wire_line(parts) -> str:
    return "wire " + " ".join(parts)


CASES = [
    ("wire", [wire_line(spec) for spec in WIRE_SPECS]),
    ("td", ["td " + " ".join(spec) for spec in TD_SPECS]),
    ("nulls", ["tdnull", "def"]),
    (
        "eq",
        ["eq " + ":".join(spec[:8]) + " ;; " + ":".join(spec[8:]) for spec in EQ_SPECS],
    ),
    (
        "skips",
        ["# comment", "", "   # indented", wire_line(WIRE_SPECS[0]), "", "tdnull"],
    ),
]

CHECK_CASES = ["wirenull"]

SELFTEST_CELLS = [
    (
        "wire",
        0,
        "wire valid=0 user=0 recips="
        + b"received by {}"
        .hex()
        + " rights="
        + b"BusinessBotRights]".hex()
        + " device=- location=- date=0 print="
        + b"connected bot user 0 received by {} with BusinessBotRights]".hex(),
    ),
    (
        "nulls",
        0,
        "tdnull valid=0 user=0 recips="
        + b"received by {}"
        .hex()
        + " rights="
        + b"BusinessBotRights]".hex()
        + " device=- location=- date=0 print="
        + b"connected bot user 0 received by {} with BusinessBotRights]".hex(),
    ),
]

EXPECTED_ROWS = {"wire": 9, "td": 6, "nulls": 2, "eq": 7, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object_builders: get_business_connected_bot_{,info_}object need a live Td",
    "store_parse: the TL storer/parser templates are off-lane",
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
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


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def decode_hex(value: str) -> bytes:
    return b"" if value == "-" else bytes.fromhex(value)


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

    for name, count in EXPECTED_ROWS.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # Prediction 1: the print is exactly the three parts joined.
    for name in ("wire", "td", "nulls"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            parts = (
                b"connected bot user "
                + field(row, "user").encode()
                + b" "
                + decode_hex(field(row, "recips"))
                + b" with "
                + decode_hex(field(row, "rights"))
            )
            if decode_hex(field(row, "print")) != parts:
                print(f"CHECK FAIL {name}[{index}]: print is not the three parts {row!r}")
                ok = False

    # Prediction 2: td/default rows keep the hidden fields empty; wire echoes.
    tds = dict(CASES)["td"]
    for name in ("td", "nulls"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            if field(row, "device") != "-" or field(row, "location") != "-" or field(row, "date") != "0":
                print(f"CHECK FAIL {name}[{index}]: td/default hidden fields are not empty {row!r}")
                ok = False
    for index, (row, spec) in enumerate(zip(cpp_lines.get("wire", []), WIRE_SPECS)):
        expected_device = "-" if spec[5] == "-" else spec[5].lower()
        expected_location = "-" if spec[6] == "-" else spec[6].lower()
        if (
            field(row, "device") != expected_device
            or field(row, "location") != expected_location
            or field(row, "date") != spec[7]
        ):
            print(f"CHECK FAIL wire[{index}]: hidden fields do not echo the wire command {row!r}")
            ok = False

    # Prediction 3: == is print plus the three hidden fields.
    for index, row in enumerate(cpp_lines.get("eq", [])):
        expected = (
            field(row, "a") == field(row, "b")
            and field(row, "adate") == field(row, "bdate")
            and field(row, "adevice") == field(row, "bdevice")
            and field(row, "aloc") == field(row, "bloc")
        )
        if field(row, "eq") != ("1" if expected else "0"):
            print(f"CHECK FAIL eq[{index}]: eq disagrees with the six fields {row!r}")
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

    if not check_abort_pair(args, env):
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
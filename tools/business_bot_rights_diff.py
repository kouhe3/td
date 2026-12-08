"""Judge `td/telegram/BusinessBotRights.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/business_bot_rights_diff.py
    uv run python tools/business_bot_rights_diff.py --selftest

The oracle is `tools/fixtures/business_bot_rights_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is a 14-bool value type:

  * both constructors copy the booleans **positionally**; the wire name at
    index 3 is `delete_received_messages_` while the td_api name is
    `can_delete_all_messages_`, but the internal field is the same one;
  * a null pointer (either direction) leaves every flag false;
  * `legacy(can_reply)` sets only the first flag;
  * `get_business_bot_rights_object()` and `get_input_business_bot_rights()`
    put the flags back in the same order (the wire builder always writes
    `flags_ = 0`);
  * `operator==` is the 14-way conjunction;
  * `operator<<` prints `BusinessBotRights` followed by `(name)` for each set
    flag in declaration order and a bare `]` with no opening bracket.

Criteria:

  (a) narration line by line over seven fixed cases: all-zero/all-one, every
      single bit for both constructors, two alternating patterns, five
      `flags_` values, both nulls, and eighteen `==` shapes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: the file has no `CHECK`/`UNREACHABLE` and the grammar has
      no aborting input;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- the td_api and wire object builders echo the input flags
      positionally with `flags_ = 0`, the print string is the documented
      name list, `eq` is the flags' equality, `st` is the four-byte flag word,
      and `p`'s restore keeps the 14 bits `parse` copied before
      `END_PARSE_FLAGS`;
  (e) the wire face (`st`/`p`): one `uint32`, bit `i` = the `i`-th flag; a bit
      above the 14th is an `END_PARSE_FLAGS` error at offset 4 **after** the
      flags were already copied, so `p ff7f0000` reports `ok=0` yet
      `flags=11111111111111` and restores `ff3f0000`.

Nothing is unmeasured.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_bot_rights_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_bot_rights_probe.exe"
WORK = REPO / "work" / "business_bot_rights"

TD_ID = "1224839038"
INPUT_ID = "-1604170505"

NAMES = [
    "reply",
    "read_messages",
    "delete_sent_messages",
    "delete_received_messages",
    "edit_name",
    "edit_bio",
    "edit_profile_photo",
    "edit_username",
    "view_gifts",
    "sell_gifts",
    "change_gift_settings",
    "transfer_and_upgrade_gifts",
    "transfer_stars",
    "manage_stories",
]

ZERO = "0" * 14
ONES = "1" * 14
SINGLES = [ZERO[:i] + "1" + ZERO[i + 1 :] for i in range(14)]
ALTERNATING = ["10" * 7, "01" * 7]

CASES = [
    (
        "wire",
        [f"wire {flags}" for flags in [ZERO, ONES] + SINGLES + ALTERNATING],
    ),
    (
        "wireflags",
        [
            f"wireflags 0 {ZERO}",
            f"wireflags 1 {ONES}",
            f"wireflags -1 {ALTERNATING[0]}",
            f"wireflags 2147483647 {ALTERNATING[1]}",
            f"wireflags -2147483648 {SINGLES[3]}",
        ],
    ),
    (
        "tdc",
        [f"tdc {flags}" for flags in [ZERO, ONES] + SINGLES],
    ),
    ("legacy", ["legacy 0", "legacy 1"]),
    ("nulls", ["wirenull", "tdnull"]),
    (
        "eq",
        [f"eq {ONES} ;; {ONES}", "eq " + ZERO + " ;; " + ZERO]
        + [f"eq {ONES} ;; {flags}" for flags in SINGLES]
        + [f"eq {ALTERNATING[0]} ;; {ALTERNATING[1]}", "eq " + ONES + " ;; " + ZERO],
    ),
    (
        "skips",
        ["# comment", "", "   # indented", f"wire {SINGLES[0]}", "", f"eq {ZERO} ;; {ZERO}"],
    ),
    (
        "storer",
        [
            f"st {ZERO}",
            f"st {ONES}",
            f"st {SINGLES[0]}",
            f"st {SINGLES[13]}",
            f"st {ALTERNATING[0]}",
            f"st {ALTERNATING[1]}",
            "p 00000000",
            "p ff3f0000",
            "p 00400000",
            "p ff7f0000",
            "p 0000000000",
            "p 0100",
            "p -",
        ],
    ),
]

CHECK_CASES = []

SELFTEST_CELLS = [
    (
        "wire",
        1,
        f"wire flags={ONES} print=BusinessBotRights"
        + "".join(f"({name})" for name in NAMES)
        + f"] td={TD_ID} tdflags={ONES} in={INPUT_ID} inflags=0 inbools={ONES}",
    ),
    (
        "wireflags",
        2,
        f"wireflags flags={ALTERNATING[0]} print=BusinessBotRights"
        + "".join(f"({NAMES[i]})" for i in (0, 2, 4, 6, 8, 10, 12))
        + f"] td={TD_ID} tdflags={ALTERNATING[0]} in={INPUT_ID} inflags=0 inbools={ALTERNATING[0]}",
    ),
    (
        "tdc",
        3,
        f"tdc flags={SINGLES[1]} print=BusinessBotRights(read_messages)] "
        f"td={TD_ID} tdflags={SINGLES[1]} in={INPUT_ID} inflags=0 inbools={SINGLES[1]}",
    ),
    (
        "tdc",
        5,
        f"tdc flags={SINGLES[3]} print=BusinessBotRights(delete_received_messages)] "
        f"td={TD_ID} tdflags={SINGLES[3]} in={INPUT_ID} inflags=0 inbools={SINGLES[3]}",
    ),
    (
        "legacy",
        1,
        f"legacy flags={SINGLES[0]} print=BusinessBotRights(reply)] "
        f"td={TD_ID} tdflags={SINGLES[0]} in={INPUT_ID} inflags=0 inbools={SINGLES[0]}",
    ),
    (
        "nulls",
        0,
        f"wirenull flags={ZERO} print=BusinessBotRights] "
        f"td={TD_ID} tdflags={ZERO} in={INPUT_ID} inflags=0 inbools={ZERO}",
    ),
    ("eq", 1 + 1 + 3, f"eq eq=0 a={ONES} b={SINGLES[3]}"),
    ("storer", 1, f"st flags={ONES} len=4 bytes=ff3f0000"),
    ("storer", 5, f"st flags={ALTERNATING[1]} len=4 bytes=aa2a0000"),
    ("storer", 9, f"p ok=0 errpos=4 left=0 flags={ONES} restore=ff3f0000"),
    ("storer", 11, f"p ok=0 errpos=0 left=0 flags={ZERO} restore=00000000"),
]

EXPECTED_ROWS = {
    "wire": 18,
    "wireflags": 5,
    "tdc": 16,
    "legacy": 2,
    "nulls": 2,
    "eq": 18,
    "skips": 2,
    "storer": 13,
}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = []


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


def expected_print(flags: str) -> str:
    return "BusinessBotRights" + "".join(
        f"({NAMES[i]})" for i, bit in enumerate(flags) if bit == "1"
    ) + "]"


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

    # Prediction 1: the builders echo the flags positionally, flags_ is 0.
    for name in ("wire", "wireflags", "tdc", "legacy", "nulls"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            flags = field(row, "flags")
            if field(row, "tdflags") != flags or field(row, "inbools") != flags:
                print(f"CHECK FAIL {name}[{index}]: builders do not echo the flags {row!r}")
                ok = False
            if field(row, "inflags") != "0":
                print(f"CHECK FAIL {name}[{index}]: input flags_ is not 0 {row!r}")
                ok = False

    # Prediction 2: the print string is the documented name list.
    for name in ("wire", "wireflags", "tdc", "legacy", "nulls"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            flags = field(row, "flags")
            if field(row, "print") != expected_print(flags):
                print(f"CHECK FAIL {name}[{index}]: print is not the name list {row!r}")
                ok = False

    # Prediction 3: eq is the flags' equality.
    for index, row in enumerate(cpp_lines.get("eq", [])):
        a = field(row, "a")
        b = field(row, "b")
        if field(row, "eq") != ("1" if a == b else "0"):
            print(f"CHECK FAIL eq[{index}]: eq disagrees with the flags {row!r}")
            ok = False

    # Prediction 4 (storer): the store word is the 14 bits in declaration order,
    # always 4 bytes.
    def word_of(flags: str) -> int:
        return sum(1 << index for index, bit in enumerate(flags) if bit == "1")

    for index, row in enumerate(cpp_lines.get("storer", [])):
        if not row.startswith("st "):
            continue
        flags = field(row, "flags")
        if field(row, "len") != "4" or field(row, "bytes") != word_of(flags).to_bytes(4, "little").hex():
            print(f"CHECK FAIL storer[{index}]: store is not the flag word {row!r}")
            ok = False

    # Prediction 5 (storer): a parse succeeded exactly when `errpos` is -1, and
    # the re-store keeps the 14 bits `parse` copied before `END_PARSE_FLAGS`.
    for index, row in enumerate(cpp_lines.get("storer", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL storer[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        restored = int.from_bytes(bytes.fromhex(field(row, "restore")), "little") & 0x3FFF
        if restored != word_of(field(row, "flags")):
            print(f"CHECK FAIL storer[{index}]: restore disagrees with the flags {row!r}")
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
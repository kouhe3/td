"""Judge the last three small wires: C++ oracle vs Rust.

    uv run python tools/misc_value_wires_diff.py
    uv run python tools/misc_value_wires_diff.py --selftest
    uv run python tools/misc_value_wires_diff.py --dump

The oracle is `tools/fixtures/misc_value_wires_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is three `store`/`parse` template pairs:

  * `BusinessGreetingMessage` (`BusinessGreetingMessage.hpp:16-33`): a zero-bit
    flag word (still written), a bare int32 `QuickReplyShortcutId`, the judged
    `BusinessRecipients` pair and the int32 inactivity days; 16 bytes default;
  * `StarGiftBackground` (`StarGiftBackground.hpp:15-31`): the zero-bit flag
    word and three int32 colours (centre, edge, text); 16 bytes default;
  * `Birthdate` (`Birthdate.hpp:15-23`): one int32, no validation, `is_empty()`
    being `== 0`.

Criteria:

  (a) narration line by line over one fixed case: four `g` shapes, seven `gp`
      wires, four `s` shapes, seven `sp` wires, three `b` shapes and five `bp`
      wires;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: none of the three templates has a `CHECK`/`UNREACHABLE`
      path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `g`/`s`/`b` byte string equals the Python-built wire, `ok` iff
      `errpos == -1` with nothing left over, every `gp`/`sp`/`bp` restore equals
      the store model of its printed fields, and `empty` is exactly `value == 0`.

Unmeasured (printed below): the `telegram_api`/`td_api` constructors and the
object getters live in the three object lanes; the nested `UserId` version
branch is judged elsewhere, so the probe pins version 61.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/misc_value_wires_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/misc_value_wires_probe.exe"
WORK = REPO / "work" / "misc_value_wires"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def bits_string(value: int, count: int) -> str:
    return "".join("1" if value & (1 << index) else "0" for index in range(count))


def recipients_wire(rbits: int, users: list, excluded: list) -> bytes:
    flags = rbits | (0x20 if users else 0) | (0x40 if excluded else 0)
    data = le32(flags)
    for ids in (users, excluded):
        if ids:
            data += le32(len(ids)) + b"".join(le64(value) for value in ids)
    return data


def greeting_wire(spec: dict) -> bytes:
    return le32(0) + le32(spec["sid"]) + recipients_wire(spec["rbits"], spec["users"], spec["excl"]) + le32(spec["days"])


def background_wire(spec: dict) -> bytes:
    return le32(0) + le32(spec["center"]) + le32(spec["edge"]) + le32(spec["text"])


def birthdate_wire(value: int) -> bytes:
    return le32(value)


GREETINGS = [
    dict(sid=0, rbits=0, users=[], excl=[], days=0),
    dict(sid=7, rbits=0b10101, users=[], excl=[], days=3),
    dict(sid=-1, rbits=0b00110, users=[1, 2], excl=[], days=-4),
    dict(sid=(1 << 31) - 1, rbits=0b11111, users=[-1], excl=[5, 6], days=-(1 << 31)),
]

GP_WIRES = [
    b"",
    b"\x00" * 12,
    b"\x00" * 16,
    le32(1) + b"\x00" * 12,
    greeting_wire(dict(sid=9, rbits=0b00110, users=[1, 2], excl=[], days=5)),
    le32(0) + le32(0) + le32(0x20) + le32(1),
    greeting_wire(dict(sid=0, rbits=0, users=[], excl=[], days=0)) + b"\x00",
]

BACKGROUNDS = [
    dict(center=0, edge=0, text=0),
    dict(center=1, edge=-2, text=(1 << 31) - 1),
    dict(center=-(1 << 31), edge=7, text=-1),
    dict(center=255, edge=256, text=65535),
]

SP_WIRES = [
    b"",
    le32(0),
    b"\x00" * 16,
    le32(0x10) + b"\x00" * 12,
    background_wire(BACKGROUNDS[1]),
    background_wire(BACKGROUNDS[0])[:-4],
    background_wire(BACKGROUNDS[0]) + b"\x00",
]

BIRTHDATES = [0, 12345, -1]

BP_WIRES = [
    b"",
    le32(0),
    le32(-1),
    b"\x00\x00\x00",
    le32(0) + b"\x00",
]


def greeting_line(spec: dict) -> str:
    recipients = f"{bits_string(spec['rbits'], 5)}/{','.join(map(str, spec['users'])) or '-'}/"
    recipients += ",".join(map(str, spec["excl"])) or "-"
    return f"g {spec['sid']} {recipients} {spec['days']}"


def case_body() -> list[str]:
    lines = ["# g"]
    lines.extend(greeting_line(spec) for spec in GREETINGS)
    lines.append("# gp")
    lines.extend(f"gp {hexs(data)}" for data in GP_WIRES)
    lines.append("# s")
    lines.extend(f"s {spec['center']} {spec['edge']} {spec['text']}" for spec in BACKGROUNDS)
    lines.append("# sp")
    lines.extend(f"sp {hexs(data)}" for data in SP_WIRES)
    lines.append("# b")
    lines.extend(f"b {value}" for value in BIRTHDATES)
    lines.append("# bp")
    lines.extend(f"bp {hexs(data)}" for data in BP_WIRES)
    return lines


CASES = [("wire", case_body())]

CHECK_CASES = []

G_START = 0
GP_START = len(GREETINGS)
S_START = GP_START + len(GP_WIRES)
SP_START = S_START + len(BACKGROUNDS)
B_START = SP_START + len(SP_WIRES)
BP_START = B_START + len(BIRTHDATES)

SELFTEST_CELLS = [
    ("wire", 0, "g len=16 bytes=" + "00" * 16),
    ("wire", GP_START + 3, "gp ok=0 errpos=4 left=0 sid=0 rbits=00000 users=- excl=- days=0 restore=" + "00" * 16),
    ("wire", S_START, "s len=16 bytes=" + "00" * 16),
    ("wire", B_START, "b len=4 bytes=00000000"),
    ("wire", BP_START + 2, "bp ok=1 errpos=-1 left=0 value=-1 empty=0 restore=ffffffff"),
]

EXPECTED_ROWS = {"wire": BP_START + len(BP_WIRES)}

DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the telegram_api/td_api constructors and the object getters live in the "
    "business_greeting_message / star_gift_background / birthdate object lanes; the nested UserId "
    "version branch is judged elsewhere (version 61 pinned)",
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
        timeout=120,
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


def parse_bits(token: str) -> int:
    value = 0
    for index, char in enumerate(token):
        if char == "1":
            value |= 1 << index
    return value


def parse_ids(token: str) -> list:
    return [] if token == "-" else [int(part) for part in token.split(",")]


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

    rows = cpp_lines.get("wire", [])

    # Prediction 1: every `g` row equals the Python-built greeting wire.
    for index, spec in enumerate(GREETINGS):
        expected = hexs(greeting_wire(spec))
        if field(rows[index], "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: g bytes disagree with the model {rows[index]!r} != {expected!r}")
            ok = False

    # Prediction 2: every `s` row equals the Python-built background wire.
    for index, spec in enumerate(BACKGROUNDS):
        expected = hexs(background_wire(spec))
        if field(rows[S_START + index], "bytes") != expected:
            print(f"CHECK FAIL wire[{S_START + index}]: s bytes disagree with the model {rows[S_START + index]!r} != {expected!r}")
            ok = False

    # Prediction 3: every `b` row equals the Python-built birthdate wire.
    for index, value in enumerate(BIRTHDATES):
        expected = hexs(birthdate_wire(value))
        if field(rows[B_START + index], "bytes") != expected:
            print(f"CHECK FAIL wire[{B_START + index}]: b bytes disagree with the model {rows[B_START + index]!r} != {expected!r}")
            ok = False

    # Prediction 4: `ok` is exactly `errpos == -1` with nothing left over and
    # every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if row.startswith(("g ", "s ", "b ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False
        if row.startswith("gp "):
            expected = hexs(
                greeting_wire(
                    dict(
                        sid=int(field(row, "sid")),
                        rbits=parse_bits(field(row, "rbits")),
                        users=parse_ids(field(row, "users")),
                        excl=parse_ids(field(row, "excl")),
                        days=int(field(row, "days")),
                    )
                )
            )
        elif row.startswith("sp "):
            expected = hexs(
                background_wire(
                    dict(
                        center=int(field(row, "center")),
                        edge=int(field(row, "edge")),
                        text=int(field(row, "text")),
                    )
                )
            )
        else:
            expected = hexs(birthdate_wire(int(field(row, "value"))))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {expected!r}")
            ok = False

    # Prediction 5: `bp`'s `empty` is exactly `value == 0`.
    for index, row in enumerate(rows[BP_START:]):
        expected = "1" if int(field(row, "value")) == 0 else "0"
        if field(row, "empty") != expected:
            print(f"CHECK FAIL wire[{BP_START + index}]: empty disagrees with the value {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def dump(cpp_lines: dict[str, list[str]]) -> None:
    for index, row in enumerate(cpp_lines.get("wire", [])):
        print(f"[{index}] {row}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--dump", action="store_true")
    args = parser.parse_args()

    if not Path(args.cpp).exists():
        print(f"MISSING {args.cpp}")
        return 2
    if not args.dump and not Path(args.rs).exists():
        print(f"MISSING {args.rs}")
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
        if cpp_rc != 0:
            print(f"FAIL {name}: the oracle exited {cpp_rc}: {cpp_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        if args.dump:
            dump(cpp_lines)
            return 0
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if rs_rc != 0:
            print(f"FAIL {name}: both sides exited {rs_rc}: {rs_err!r}")
            return 1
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

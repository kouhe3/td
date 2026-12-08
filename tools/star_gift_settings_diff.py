"""Judge `td::StarGiftSettings`: C++ oracle vs Rust.

    uv run python tools/star_gift_settings_diff.py
    uv run python tools/star_gift_settings_diff.py --selftest
    uv run python tools/star_gift_settings_diff.py --dump

The oracle is `tools/fixtures/star_gift_settings_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair
(`StarGiftSettings.hpp:15-40`), which nests `DisallowedGiftsSettings.hpp:14-40`:

  * a `uint32` flag word with two bits: bit0 `display_gifts_button_` (a real
    stored member) and bit1
    `has_default_disallowed_gifts = disallowed_gifts.is_default()`
    (**derived** on every store: true iff all five disallow bits are false);
  * the nested five-bit `uint32` word (unlimited, limited, unique, premium,
    gifts from channels) follows only when bit1 is clear;
  * both words refuse nonzero unknown bits but keep reading; the outer check
    runs before the nested word is read;
  * nothing CHECKs, so every `p` row restores.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (default,
      display only, one disallow bit, all five, two middle bits, display plus
      the last bit) and twelve `p` shapes (both flag values, an unknown outer
      bit, an unknown nested bit, the outer bit1 suppressing the nested read,
      truncations, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore equals the model of its printed fields, and the
      restore's bit1 is exactly `all five bits clear`.

Unmeasured (printed below): the four constructors, `allow_nothing`,
`get_gift_settings_object`, `is_default` and the printers need generated API
objects or a live `Td`; `is_default` is covered through the wire flag.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/star_gift_settings_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_gift_settings_probe.exe"
WORK = REPO / "work" / "star_gift_settings"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def disallowed_wire(bits) -> bytes:
    flags = 0
    for index, value in enumerate(bits):
        if value:
            flags |= 1 << index
    return le32(flags)


def settings_wire(display: int, bits) -> bytes:
    has_default = not any(bits)
    flags = (1 if display else 0) | (2 if has_default else 0)
    data = le32(flags)
    if not has_default:
        data += disallowed_wire(bits)
    return data


# st constructions, written as script lines: <display> <d0..d4>.
ST_SPECS = [
    "st 0 0 0 0 0 0",  # default object
    "st 1 0 0 0 0 0",  # display only
    "st 0 1 0 0 0 0",  # one disallow bit
    "st 1 1 1 1 1 1",  # everything set
    "st 0 0 1 0 1 0",  # two middle bits
    "st 1 0 0 0 0 1",  # display plus the last bit
]

# Raw wires the probe parses.
P_WIRES = [
    le32(2),  # canonical default: bit1 set by the derived flag
    le32(3),  # display plus the derived default bit
    settings_wire(0, (1, 0, 0, 0, 0)),  # one nested bit
    settings_wire(1, (1, 1, 1, 1, 1)),  # everything
    le32(4),  # unknown outer bit2 -> errpos 4; bit1=0 so the nested word is read next
    le32(0) + le32(0x20),  # unknown nested bit5 -> errpos 8
    le32(0) + le32(0),  # bit1=0 but the nested word is all zero: re-stores the default
    le32(2) + le32(0),  # bit1=1 suppresses the nested read -> trailing at 4
    b"",  # empty
    le32(0),  # bit1=0 but the nested word is missing -> errpos 4
    le32(3) + le32(0x1F),  # bit1=1 suppresses the nested read -> trailing at 4
    le32(1) + le32(0x3F),  # nested bits 0..4 plus unknown bit5 -> errpos 8
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=02000000"),
    ("wire", 1, "st len=4 bytes=03000000"),
    ("wire", 2, "st len=8 bytes=0000000001000000"),
    ("wire", 3, "st len=8 bytes=010000001f000000"),
    ("wire", 5, "st len=8 bytes=0100000010000000"),
    ("wire", 6, "p ok=1 errpos=-1 left=0 display=0 d0=0 d1=0 d2=0 d3=0 d4=0 restore=02000000"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 display=1 d0=0 d1=0 d2=0 d3=0 d4=0 restore=03000000"),
    (
        "wire",
        8,
        "p ok=1 errpos=-1 left=0 display=0 d0=1 d1=0 d2=0 d3=0 d4=0 restore=0000000001000000",
    ),
    (
        "wire",
        9,
        "p ok=1 errpos=-1 left=0 display=1 d0=1 d1=1 d2=1 d3=1 d4=1 restore=010000001f000000",
    ),
    ("wire", 10, "p ok=0 errpos=4 left=0 display=0 d0=0 d1=0 d2=0 d3=0 d4=0 restore=02000000"),
    ("wire", 11, "p ok=0 errpos=8 left=0 display=0 d0=0 d1=0 d2=0 d3=0 d4=0 restore=02000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 display=0 d0=0 d1=0 d2=0 d3=0 d4=0 restore=02000000"),
    ("wire", 13, "p ok=0 errpos=4 left=0 display=0 d0=0 d1=0 d2=0 d3=0 d4=0 restore=02000000"),
    ("wire", 14, "p ok=0 errpos=0 left=0 display=0 d0=0 d1=0 d2=0 d3=0 d4=0 restore=02000000"),
    ("wire", 16, "p ok=0 errpos=4 left=0 display=1 d0=0 d1=0 d2=0 d3=0 d4=0 restore=03000000"),
    (
        "wire",
        17,
        "p ok=0 errpos=8 left=0 display=1 d0=1 d1=1 d2=1 d3=1 d4=1 restore=010000001f000000",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the four constructors, allow_nothing, get_gift_settings_object, "
    "is_default and the printers need generated API objects or a live Td",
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

    # Prediction 1: each `st` byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        expected = hexs(settings_wire(int(tokens[1]), tuple(token == "1" for token in tokens[2:7])))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 4 bytes, and its bit1 is the
    # derived default flag (so the word is 2, not 0).
    if rows[0] != "st len=4 bytes=02000000":
        print(f"CHECK FAIL wire[0]: default object is not 4 bytes with the derived bit {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Predictions 4 and 5: every restore equals the model of the printed fields,
    # and its bit1 is exactly "all five bits clear".
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        display = int(field(row, "display"))
        bits = tuple(int(field(row, key)) == 1 for key in ("d0", "d1", "d2", "d3", "d4"))
        restore = bytes.fromhex(field(row, "restore"))
        if restore != settings_wire(display, bits):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
            ok = False
        if (int.from_bytes(restore[0:4], "little") & 2) != (2 if not any(bits) else 0):
            print(f"CHECK FAIL wire[{index}]: restore bit1 disagrees with the nested flags {row!r}")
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
        if args.dump:
            dump(cpp_lines)
            return 0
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
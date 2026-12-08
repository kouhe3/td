"""Judge `td::StarGiftAttributeRarity`: C++ oracle vs Rust.

    uv run python tools/star_gift_attribute_rarity_diff.py
    uv run python tools/star_gift_attribute_rarity_diff.py --selftest
    uv run python tools/star_gift_attribute_rarity_diff.py --dump

The oracle is `tools/fixtures/star_gift_attribute_rarity_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`StarGiftAttributeRarity.hpp:14-46`):

  * new wire (version >= 58): a `uint32` flag word with one **derived** bit
    (`has_rarity_permille = rarity_permille >= 0`; parse refuses a nonzero
    higher bit but keeps reading), then `type_` (`Type : int32`,
    `{Permille=0, Uncommon=1, Rare=2, Epic=3, Legendary=4}`, any value kept
    verbatim), then `rarity_permille` (`int32`) only when the flag is set; the
    member defaults to `-1`, so a zero-flag wire parses back to `-1`;
  * old wire (version < `Version::AddStarGiftAttributeRarity`, 58): no flag
    word and no type -- `type_` is forced to `Permille` and a bare `int32` is
    read into `rarity_permille`;
  * `store` is version-independent and always writes the new layout, so an
    old-version parse of a 4-byte wire re-stores as 8 or 12 bytes;
  * `is_valid()` (the 0..1000 window) is a runtime predicate, not part of the
    wire: `store` happily writes out-of-range permilles.

The probe's `VersionedParser` shim supplies `parser.version()` from the script,
so both sides of the boundary are judged at exactly 57/58.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (default,
      a real value, out-of-range permilles, negative type, int32 extremes) and
      fourteen `p` shapes (versions 57/58 on both layouts, a 4-byte wire at 58,
      a new wire at 57, unknown flag bits, a zero flag, flag set with a
      negative permille, two truncations, trailing bytes and empty wires);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 8 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore is 8 or 12 bytes with its flag bit equal to
      `rarity >= 0`, and every old-version ok row prints `type=0`.

Unmeasured (printed below): the `telegram_api` constructor,
`get_upgraded_gift_attribute_rarity_object` and `is_valid` (the validation
window is not on the wire).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/star_gift_attribute_rarity_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_gift_attribute_rarity_probe.exe"
WORK = REPO / "work" / "star_gift_attribute_rarity"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
OLD_VERSION = 57
NEW_VERSION = 58


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(type_: int, rarity: int) -> bytes:
    flags = 1 if rarity >= 0 else 0
    data = le32(flags) + le32(type_)
    if rarity >= 0:
        data += le32(rarity)
    return data


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 -1",  # default object
    "st 1 250",  # a real value
    "st 4 -1",  # a real type without a permille
    "st 0 0",  # zero permille still sets the flag
    "st 0 1000",  # the is_valid upper bound
    "st 0 1001",  # one past it: still stored
    "st -1 -1",  # raw negative type
    f"st {I32_MAX} {I32_MAX}",  # extremes
    f"st {I32_MIN} {I32_MIN}",  # the other extreme
]

# (version, wire) pairs the probe parses.
P_SPECS = [
    (NEW_VERSION, wire(0, -1)),  # 8 bytes, ok, rarity stays -1
    (NEW_VERSION, wire(2, 7)),  # 12 bytes, ok
    (OLD_VERSION, le32(250)),  # old layout: a bare permille, type forced to Permille
    (OLD_VERSION, le32(-3)),  # old layout, negative permille
    (NEW_VERSION, le32(250)),  # 4 bytes at 58: flags then a missing type
    (OLD_VERSION, wire(0, -1)),  # new wire at 57: first int32 read as the permille
    (NEW_VERSION, le32(2) + le32(0) + le32(5)),  # unknown flag bit 1
    (NEW_VERSION, wire(1, 0) + b""),  # canonical zero permille
    (NEW_VERSION, b""),  # empty
    (NEW_VERSION, le32(0)),  # flags only, type missing
    (NEW_VERSION, wire(1, 7)[:8]),  # flag set, permille missing
    (NEW_VERSION, wire(1, 7) + b"\x00\x00\x00\x00"),  # trailing -> fetch_end at 12
    (OLD_VERSION, b""),  # empty old wire
    (NEW_VERSION, le32(1) + le32(0) + le32(-5)),  # flag set with a negative permille
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {version} {hexs(data)}" for version, data in P_SPECS]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=" + "00" * 8),
    ("wire", 1, "st len=12 bytes=0100000001000000fa000000"),
    ("wire", 2, "st len=8 bytes=0000000004000000"),
    ("wire", 3, "st len=12 bytes=010000000000000000000000"),
    ("wire", 6, "st len=8 bytes=00000000ffffffff"),
    ("wire", 7, "st len=12 bytes=01000000ffffff7fffffff7f"),
    ("wire", 8, "st len=8 bytes=0000000000000080"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 type=0 rarity=-1 restore=0000000000000000"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 type=2 rarity=7 restore=010000000200000007000000"),
    ("wire", 11, "p ok=1 errpos=-1 left=0 type=0 rarity=250 restore=0100000000000000fa000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 type=0 rarity=-3 restore=0000000000000000"),
    ("wire", 13, "p ok=0 errpos=4 left=0 type=0 rarity=-1 restore=0000000000000000"),
    (
        "wire",
        14,
        "p ok=0 errpos=4 left=0 type=0 rarity=0 restore=010000000000000000000000",
    ),
    ("wire", 16, "p ok=1 errpos=-1 left=0 type=1 rarity=0 restore=010000000100000000000000"),
    ("wire", 17, "p ok=0 errpos=0 left=0 type=0 rarity=-1 restore=0000000000000000"),
    ("wire", 19, "p ok=0 errpos=8 left=0 type=1 rarity=0 restore=010000000100000000000000"),
    ("wire", 20, "p ok=0 errpos=12 left=0 type=1 rarity=7 restore=010000000100000007000000"),
    (
        "wire",
        21,
        "p ok=0 errpos=0 left=0 type=0 rarity=0 restore=010000000000000000000000",
    ),
    ("wire", 22, "p ok=1 errpos=-1 left=0 type=0 rarity=-5 restore=0000000000000000"),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the telegram_api constructor and get_upgraded_gift_attribute_rarity_object "
    "need generated API objects; is_valid's 0..1000 window is a runtime predicate, not the wire",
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

    # Prediction 1: each `st` byte string equals the Python-built derived-flag wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        expected = hexs(wire(int(tokens[1]), int(tokens[2])))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 8 zero bytes.
    if rows[0] != "st len=8 bytes=" + "00" * 8:
        print(f"CHECK FAIL wire[0]: default object is not 8 zero bytes {rows[0]!r}")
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

    # Predictions 4 and 5: every restore's flag bit matches `rarity >= 0` with an
    # 8/12-byte body, and every old-version ok row prints type 0.
    offset = len(ST_SPECS)
    for p_index, (version, _data) in enumerate(P_SPECS):
        row = rows[offset + p_index]
        if not row.startswith("p "):
            continue
        restore = bytes.fromhex(field(row, "restore"))
        rarity = int(field(row, "rarity"))
        expected_size = 12 if rarity >= 0 else 8
        if len(restore) != expected_size:
            print(f"CHECK FAIL wire[{offset + p_index}]: restore is {len(restore)} bytes, wanted {expected_size} {row!r}")
            ok = False
        if (int.from_bytes(restore[0:4], "little") & 1) != (1 if rarity >= 0 else 0):
            print(f"CHECK FAIL wire[{offset + p_index}]: restore flag disagrees with rarity {row!r}")
            ok = False
        if field(row, "ok") == "1" and version < NEW_VERSION and field(row, "type") != "0":
            print(f"CHECK FAIL wire[{offset + p_index}]: old layout kept a type {row!r}")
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
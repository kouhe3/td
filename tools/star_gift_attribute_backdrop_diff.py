"""Judge `td::StarGiftAttributeBackdrop`: C++ oracle vs Rust.

    uv run python tools/star_gift_attribute_backdrop_diff.py
    uv run python tools/star_gift_attribute_backdrop_diff.py --selftest
    uv run python tools/star_gift_attribute_backdrop_diff.py --dump

The oracle is `tools/fixtures/star_gift_attribute_backdrop_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`StarGiftAttribute.hpp:45-77`):

  * a `uint32` flag word with one **derived** bit (`has_id = id != 0`; parse
    refuses a nonzero higher bit but keeps reading), then `name` (TL string),
    the four colors (`int32` each, not validated on the wire), the nested
    `StarGiftAttributeRarity` wire (version-dependent: before version 58 it is
    a bare `int32`), then `id` (`int32`) only when the flag is set;
  * `store` starts with `CHECK(is_valid())`, where
    `is_valid() = rarity.is_valid() && is_valid_color(all four)` and
    `is_valid_color(c) = 0 <= c <= 0xFFFFFF`; the default object is invalid and
    storing it aborts — that is the abort pair;
  * `parse` never validates: `p` prints `valid=` and only restores valid
    objects (an invalid restore would abort); `id` and `name` never feed
    validity.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (default-ish
      valid object, a real one, a non-Permille rarity with a negative permille,
      extreme colors and the 1000 boundary, a 254-byte name, int32 extremes)
      and fourteen `p` shapes (valid and invalid round-trips, an unknown
      backdrop flag bit, an unknown rarity flag bit, truncations at every
      field, trailing bytes, empty, and two version-57 old-layout wires plus a
      new wire fed to 57);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) four abort pairs through `--check store`: the default object, a negative
      color, `0x1000000` and a `Permille` rarity of 1001;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, `ok` iff
      `errpos == -1` with nothing left over, every printed `valid` equals the
      Python `is_valid()` model, every restore is present iff valid and equals
      the model of the printed fields, and every version-57 ok row prints the
      forced `Permille` type.

Unmeasured (printed below): the `telegram_api` constructor,
`get_upgraded_gift_backdrop_object` and `get_id` need generated API objects or
`CHECK(is_valid())` on an invalid object; the wire face covers the validity
predicate only through `store`'s CHECK.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/star_gift_attribute_backdrop_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/star_gift_attribute_backdrop_probe.exe"
WORK = REPO / "work" / "star_gift_attribute_backdrop"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
OLD_VERSION = 57
NEW_VERSION = 58


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        head = bytes([size])
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
    else:
        head = bytes([255, size & 255, (size >> 8) & 255, (size >> 16) & 255, (size >> 24) & 255, 0, 0, 0])
    body = head + data
    return body + b"\x00" * (-len(body) % 4)


def rarity_wire(type_: int, permille: int) -> bytes:
    flags = 1 if permille >= 0 else 0
    data = le32(flags) + le32(type_)
    if flags:
        data += le32(permille)
    return data


def backdrop_wire(id_: int, name: bytes, colors, type_: int, permille: int) -> bytes:
    data = le32(1 if id_ != 0 else 0) + tl_string(name) + b"".join(le32(color) for color in colors)
    data += rarity_wire(type_, permille)
    if id_ != 0:
        data += le32(id_)
    return data


def backdrop_wire_old(id_: int, name: bytes, colors, permille: int) -> bytes:
    data = le32(1 if id_ != 0 else 0) + tl_string(name) + b"".join(le32(color) for color in colors)
    data += le32(permille)
    if id_ != 0:
        data += le32(id_)
    return data


def color_valid(color: int) -> bool:
    return 0 <= color <= 0xFFFFFF


def rarity_valid(type_: int, permille: int) -> bool:
    return type_ != 0 or 0 <= permille <= 1000


LONG_NAME = bytes([0xAB]) * 254

# st constructions, written as script lines: <id> <name> <c1..c4> <rtype> <rperm>.
ST_SPECS = [
    "st 0 - 0 0 0 0 1 -1",  # default-ish but valid: Uncommon with permille -1
    "st 5 616263 1122867 4482406 7833753 11189196 0 500",  # a real backdrop
    "st -7 - 0 0 0 0 2 -5",  # non-Permille with a negative permille is valid
    "st 9 00ff 0 16777215 8388608 1 0 1000",  # extreme colors and the 1000 bound
    f"st 1 {LONG_NAME.hex()} 0 0 0 0 3 0",  # 254-byte name: the fe form
    f"st {I32_MAX} - 0 16777215 0 16777215 4 -1",  # id extreme; colors stay inside 0..0xFFFFFF
]

# (version, wire) pairs the probe parses.
P_SPECS = [
    (NEW_VERSION, backdrop_wire(5, b"abc", (0x112233, 0x445566, 0x778899, 0xAABBCC), 0, 500)),  # valid
    (NEW_VERSION, backdrop_wire(0, b"", (0, 0, 0, 0), 0, -1)),  # invalid rarity, valid parse
    (NEW_VERSION, backdrop_wire(0, b"", (-1, 0, 0, 0), 1, -1)),  # invalid color
    (NEW_VERSION, le32(2) + tl_string(b"") + le32(0) * 4 + rarity_wire(1, 0)),  # unknown backdrop bit
    (NEW_VERSION, le32(0) + tl_string(b"") + le32(0) * 4 + le32(2) + le32(0)),  # unknown rarity bit
    (NEW_VERSION, le32(0)),  # name missing
    (NEW_VERSION, le32(0) + tl_string(b"")),  # colors missing
    (
        NEW_VERSION,
        (le32(0) + tl_string(b"") + le32(0) * 4 + rarity_wire(1, 0))[:22],
    ),  # colour 4 truncated
    (NEW_VERSION, le32(0) + tl_string(b"") + le32(0) * 4 + le32(1) + le32(1)),  # rarity permille missing
    (NEW_VERSION, backdrop_wire(0, b"", (0, 0, 0, 0), 1, 0) + b"\x00\x00\x00\x00"),  # trailing
    (NEW_VERSION, b""),  # empty
    (OLD_VERSION, backdrop_wire_old(3, b"x", (1, 2, 3, 4), 250)),  # old layout, valid
    (OLD_VERSION, backdrop_wire_old(0, b"", (0, 0, 0, 0), -1)),  # old layout, invalid rarity
    (OLD_VERSION, backdrop_wire(4, b"", (0, 0, 0, 0), 1, 0)),  # new wire fed to 57
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {version} {hexs(data)}" for version, data in P_SPECS]

CASES = [("wire", WIRE)]

# `--check store <spec>`: both sides must abort, with the same (empty) stdout.
CHECK_CASES = [
    "0 - 0 0 0 0 0 -1",  # default object: rarity invalid
    "5 616263 -1 0 0 0 1 -1",  # negative color
    "0 - 0 0 0 16777216 1 -1",  # one past 0xFFFFFF
    "0 - 0 0 0 0 0 1001",  # Permille 1001
]

SELFTEST_CELLS = [
    ("wire", 0, "st len=32 bytes=" + "00" * 28 + "01000000"),
    (
        "wire",
        1,
        "st len=40 bytes=0100000003616263332211006665440099887700ccbbaa000100000000000000"
        "f401000005000000",
    ),
    (
        "wire",
        3,
        "st len=40 bytes=010000000200ff0000000000ffffff0000008000010000000100000000000000"
        "e803000009000000",
    ),
    (
        "wire",
        6,
        "p ok=1 errpos=-1 left=0 valid=1 id=5 name=616263 c1=1122867 c2=4478310 c3=7833753 "
        "c4=11189196 rtype=0 rperm=500 restore=0100000003616263332211006655440099887700ccbbaa00"
        "0100000000000000f401000005000000",
    ),
    ("wire", 7, "p ok=1 errpos=-1 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    ("wire", 8, "p ok=1 errpos=-1 left=0 valid=0 id=0 name=- c1=-1 c2=0 c3=0 c4=0 rtype=1 rperm=-1 restore=-"),
    ("wire", 9, "p ok=0 errpos=4 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    ("wire", 10, "p ok=0 errpos=28 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    ("wire", 11, "p ok=0 errpos=4 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    ("wire", 12, "p ok=0 errpos=8 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    ("wire", 13, "p ok=0 errpos=20 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    (
        "wire",
        14,
        "p ok=0 errpos=32 left=0 valid=1 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=1 rperm=0 "
        "restore=000000000000000000000000000000000000000000000000010000000100000000000000",
    ),
    ("wire", 16, "p ok=0 errpos=0 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    (
        "wire",
        17,
        "p ok=1 errpos=-1 left=0 valid=1 id=3 name=78 c1=1 c2=2 c3=3 c4=4 rtype=0 rperm=250 "
        "restore=0100000001780000010000000200000003000000040000000100000000000000fa00000003000000",
    ),
    ("wire", 18, "p ok=1 errpos=-1 left=0 valid=0 id=0 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=-1 restore=-"),
    (
        "wire",
        19,
        "p ok=0 errpos=32 left=0 valid=1 id=1 name=- c1=0 c2=0 c3=0 c4=0 rtype=0 rperm=1 "
        "restore=01000000000000000000000000000000000000000000000001000000000000000100000001000000",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the telegram_api constructor, get_upgraded_gift_backdrop_object and get_id "
    "need generated API objects or a live Td",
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


def run_check(exe: Path, spec: str, env: dict):
    proc = subprocess.run(
        [str(exe), "--check", "store", spec],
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


def parse_fields(row: str):
    keys = ("id", "name", "c1", "c2", "c3", "c4", "rtype", "rperm")
    values = {key: field(row, key) for key in keys}
    return (
        int(values["id"]),
        values["name"],
        int(values["c1"]),
        int(values["c2"]),
        int(values["c3"]),
        int(values["c4"]),
        int(values["rtype"]),
        int(values["rperm"]),
    )


def restore_model(id_: int, name_text: str, colors, type_: int, permille: int) -> str:
    name = b"" if name_text == "-" else bytes.fromhex(name_text)
    return hexs(backdrop_wire(id_, name, colors, type_, permille))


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
        name = b"" if tokens[2] == "-" else bytes.fromhex(tokens[2])
        colors = tuple(int(token) for token in tokens[3:7])
        expected = hexs(backdrop_wire(int(tokens[1]), name, colors, int(tokens[7]), int(tokens[8])))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Predictions 3-5 over every `p` row.
    offset = len(ST_SPECS)
    for p_index, (version, _data) in enumerate(P_SPECS):
        row = rows[offset + p_index]
        if not row.startswith("p "):
            continue
        id_, name_text, c1, c2, c3, c4, rtype, rperm = parse_fields(row)
        expected_valid = rarity_valid(rtype, rperm) and all(color_valid(c) for c in (c1, c2, c3, c4))
        if field_int(row, "valid") != (1 if expected_valid else 0):
            print(f"CHECK FAIL wire[{offset + p_index}]: valid disagrees with the model {row!r}")
            ok = False
        restore = field(row, "restore")
        if not expected_valid:
            if restore != "-":
                print(f"CHECK FAIL wire[{offset + p_index}]: invalid object still restored {row!r}")
                ok = False
        elif restore != restore_model(id_, name_text, (c1, c2, c3, c4), rtype, rperm):
            print(f"CHECK FAIL wire[{offset + p_index}]: restore disagrees with the model {row!r}")
            ok = False
        if version < NEW_VERSION and field(row, "ok") == "1" and rtype != 0:
            print(f"CHECK FAIL wire[{offset + p_index}]: old layout kept a type {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def field_int(row: str, key: str) -> int:
    return int(field(row, key))


def check_abort_pairs(args, env) -> bool:
    # 每次 abort 都要等系统处理完崩溃现场；四个 pair 的八个探针互不相关，并行跑。
    tasks = [
        (index, side, Path(getattr(args, side)), spec)
        for index, spec in enumerate(CHECK_CASES)
        for side in ("cpp", "rs")
    ]
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures = {
            (index, side): pool.submit(run_check, exe, spec, env)
            for index, side, exe, spec in tasks
        }
        results = {key: future.result() for key, future in futures.items()}
    for index, spec in enumerate(CHECK_CASES):
        cpp_rc, cpp_out, cpp_err = results[(index, "cpp")]
        rs_rc, rs_out, rs_err = results[(index, "rs")]
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {spec!r}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {spec!r} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {spec!r}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc} {cpp_err[:40]!r})")
    return True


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

    if not check_abort_pairs(args, env):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
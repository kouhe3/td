"""Judge `td::ReactionManager::ActiveEffects`: C++ oracle vs Rust.

    uv run python tools/reaction_manager_active_effects_diff.py
    uv run python tools/reaction_manager_active_effects_diff.py --selftest
    uv run python tools/reaction_manager_active_effects_diff.py --dump

The oracle is `tools/fixtures/reaction_manager_active_effects_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/ReactionManager.hpp:188-224`):

  * a `uint32` flag word with two **derived** bits:
    `!reaction_effects_.empty()` and `!sticker_effects_.empty()`;
  * each nonempty vector is an int32 count followed by the bare int64
    `MessageEffectId`s (`MessageEffectId.h:44-52`), the reaction vector first;
  * the default object is 4 bytes; a set bit with a zero count consumes the
    count and drops the bit on restore;
  * the `vector` count guard is `left_len() < size` in **bytes**
    (`tl_helpers.h:164-176`): a count above the remaining byte count records the
    error right after the count, a smaller count continues and fails at the
    first truncated element;
  * nothing validates -- ids 0 and negative round-trip; no CHECK and no version
    branch.

Criteria:

  (a) narration line by line over one fixed case: ten `st` shapes (the default,
      one id on each side, two ids, both vectors, id 0, a negative id, the two
      int64 extremes, and a small mixed object) and twenty-four `p` shapes (the
      empty wire, the default object, a bit with the count missing, a zero
      count behind each bit, one element, both vectors, unknown bits, the count
      guard at zero, above and below the remaining bytes, a huge count, zero
      and negative ids, three truncations, trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every printed `empty` equals the model, and every restore equals
      the model of its printed vectors.

Unmeasured (printed below): `ReactionManager` itself, the database
save/load paths and `get_active_effects` need a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/reaction_manager_active_effects_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/reaction_manager_active_effects_probe.exe"
WORK = REPO / "work" / "reaction_manager_active_effects"

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def td_vector(ids) -> bytes:
    data = le32(len(ids))
    for value in ids:
        data += le64(value)
    return data


def active_effects_wire(reaction_ids, sticker_ids) -> bytes:
    flags = (1 if reaction_ids else 0) | (2 if sticker_ids else 0)
    data = le32(flags)
    if reaction_ids:
        data += td_vector(reaction_ids)
    if sticker_ids:
        data += td_vector(sticker_ids)
    return data


# st constructions, written as script lines.
ST_SPECS = [
    "st - -",  # default object
    "st 1 -",  # one reaction effect
    "st - 2",  # one sticker effect
    "st 1,2 -",  # two reaction effects
    "st 1,2 3,4",  # both vectors
    "st 0 -",  # id 0 is stored as-is
    "st - -5",  # negative id
    f"st {I64_MAX} -",  # INT64_MAX
    f"st {I64_MIN} -",  # INT64_MIN
    "st 7 8,9",  # small mixed object
]

# Raw wires the probe parses.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    le32(0),  # default object: 4 zero bytes
    le32(1),  # reaction bit with the count missing -> errpos 4
    le32(1) + le32(0),  # zero count behind the bit: dropped on restore
    le32(1) + td_vector([7]),  # one reaction element
    le32(2) + td_vector([8]),  # sticker element only
    le32(3) + td_vector([1, 2]) + td_vector([3]),  # both vectors
    le32(4) + le32(0),  # unknown bit2 -> errpos 4
    le32(0x80000000),  # high unknown bit -> errpos 4
    le32(1) + le32(2),  # count 2 with zero bytes left: the guard fires at 8
    le32(1) + le32(2) + le32(9),  # guard passes (4 >= 2), the element fails at 8
    le32(1) + le32(1) + le32(9),  # guard passes (4 >= 1), the element fails at 8
    le32(1) + le32(0xFFFFFFFF),  # huge count -> the guard fires at 8
    le32(1) + le32(0x7FFFFFFF),  # INT32_MAX count -> the guard fires at 8
    le32(1) + td_vector([0]),  # element 0 round-trips
    le32(1) + td_vector([-1]),  # negative element round-trips
    le32(1) + le32(3) + le64(1) + le64(2),  # count 3: two elements read, the third fails
    le32(3) + td_vector([1]),  # sticker count missing after a full reaction vector
    le32(3) + td_vector([1]) + le32(0),  # sticker count zero behind the bit
    le32(2) + le32(0),  # sticker bit with a zero count
    le32(0) + b"\x00",  # trailing byte -> fetch_end errpos 4
    le32(1) + td_vector([1]) + b"\x00",  # trailing byte after a vector
    le32(3) + le32(2) + le64(1),  # both bits, count 2, the second element fails
    le32(3) + td_vector([5]) + le32(1),  # both bits, the sticker element is missing
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=" + "00" * 4),
    (
        "wire",
        4,
        "st len=44 bytes=0300000002000000010000000000000002000000000000000200000003000000000000000400000000000000",
    ),
    (
        "wire",
        9,
        "st len=36 bytes=030000000100000007000000000000000200000008000000000000000900000000000000",
    ),
    ("wire", 11, "p ok=1 errpos=-1 left=0 r=- s=- empty=1 restore=00000000"),
    ("wire", 12, "p ok=0 errpos=4 left=0 r=- s=- empty=1 restore=00000000"),
    (
        "wire",
        14,
        "p ok=1 errpos=-1 left=0 r=7 s=- empty=0 restore=01000000010000000700000000000000",
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 r=1,2 s=3 empty=0 restore=030000000200000001000000000000000200000000000000010000000300000000000000",
    ),
    ("wire", 19, "p ok=0 errpos=8 left=0 r=- s=- empty=1 restore=00000000"),
    (
        "wire",
        20,
        "p ok=0 errpos=8 left=0 r=0,0 s=- empty=0 restore=010000000200000000000000000000000000000000000000",
    ),
    ("wire", 22, "p ok=0 errpos=8 left=0 r=- s=- empty=1 restore=00000000"),
    (
        "wire",
        26,
        "p ok=0 errpos=24 left=0 r=1,2,0 s=- empty=0 restore=0100000003000000010000000000000002000000000000000000000000000000",
    ),
    (
        "wire",
        28,
        "p ok=1 errpos=-1 left=0 r=1 s=- empty=0 restore=01000000010000000100000000000000",
    ),
    (
        "wire",
        31,
        "p ok=0 errpos=16 left=0 r=1 s=- empty=0 restore=01000000010000000100000000000000",
    ),
    (
        "wire",
        33,
        "p ok=0 errpos=20 left=0 r=5 s=- empty=0 restore=01000000010000000500000000000000",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: ReactionManager itself, the database save/load paths and "
    "get_active_effects need a live Td",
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


def spec_ids(token: str):
    if token == "-":
        return []
    return [int(part) for part in token.split(",")]


def print_ids(token: str):
    if token == "-":
        return []
    return [int(part) for part in token.split(",")]


def spec_fields(spec: str):
    tokens = spec.split(" ")
    return spec_ids(tokens[1]), spec_ids(tokens[2])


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

    # Prediction 1: each st byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        expected = hexs(active_effects_wire(*spec_fields(spec)))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 4 zero bytes.
    if rows[0] != "st len=4 bytes=" + "00" * 4:
        print(f"CHECK FAIL wire[0]: default object is not 4 zero bytes {rows[0]!r}")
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

    # Prediction 4: every printed `empty` equals the model.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = not print_ids(field(row, "r")) and not print_ids(field(row, "s"))
        if field(row, "empty") != str(int(expected)):
            print(f"CHECK FAIL wire[{index}]: empty disagrees with the model {row!r}")
            ok = False

    # Prediction 5: every restore equals the store model of its printed vectors.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = active_effects_wire(print_ids(field(row, "r")), print_ids(field(row, "s")))
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {hexs(expected)!r}")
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
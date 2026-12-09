"""Judge `td::ReactionManager::ReactionList`: C++ oracle vs Rust.

    uv run python tools/reaction_manager_reaction_list_diff.py
    uv run python tools/reaction_manager_reaction_list_diff.py --selftest
    uv run python tools/reaction_manager_reaction_list_diff.py --dump

The oracle is `tools/fixtures/reaction_manager_reaction_list_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/ReactionManager.hpp:98-120`), with `ReactionType`
as the nested string wire (`ReactionType.hpp:16-25`):

  * a `uint32` flag word with one **derived** bit
    (`!reaction_types_.empty()`); when it is set, the int32 count and one TL
    string per `ReactionType` follow, then the int64 `hash_` **inside the same
    branch**; the struct's `is_loaded_from_database_` / `is_being_reloaded_`
    never enter the wire;
  * the default object is 4 bytes; a set bit with a zero count consumes the
    count, drops the bit on restore and also drops the hash;
  * nothing validates on parse: an empty reaction string parses fine, but
    `ReactionType::store` is `CHECK(!is_empty())`, so the object cannot be
    written back (`restore=-`) and serializing it aborts -- the single abort
    pair, driven by `--check store <spec>`;
  * the vector count guard is `left_len() < size` in bytes
    (`tl_helpers.h:164-176`);
  * no version branch.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (the
      default, one/two/three types, hash-only-after-empty-vector, negative
      hash, INT64_MAX/INT64_MIN hashes, a longer type) and twenty-four `p`
      shapes (the empty wire, the default object, a bit with the count missing,
      a zero count with and without a trailing hash, a full vector, an empty
      string element, unknown bits, the count guard at zero/above/below the
      remaining bytes, every truncation, trailing bytes, a long string header);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair: `--check store` with one and with two empty reaction
      types, both sides must die (oracle `CHECK`, Rust assert) with equal
      (empty) stdout;
  (d) `--selftest`: hand-pinned cells plus four derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, and every non-`-` restore equals the model of its printed fields.

Unmeasured (printed below): `ReactionManager` itself, the database save/load
paths and the reaction-list getters need a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/reaction_manager_reaction_list_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/reaction_manager_reaction_list_probe.exe"
WORK = REPO / "work" / "reaction_manager_reaction_list"

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def td_string(value: bytes) -> bytes:
    n = len(value)
    assert n < 254
    data = bytes([n]) + value
    while len(data) % 4 != 0:
        data += b"\x00"
    return data


def reaction_list_wire(types, hash_value: int) -> bytes:
    has_reaction_types = bool(types)
    data = le32(1 if has_reaction_types else 0)
    if has_reaction_types:
        data += le32(len(types))
        for reaction in types:
            data += td_string(reaction)
        data += le64(hash_value)
    return data


# st constructions, written as script lines.
ST_SPECS = [
    "st - 0",  # default object
    "st a 1",  # one type and a hash
    "st a,b 2",  # two types
    "st a,b,c 0",  # three types, hash 0
    f"st - -1",  # empty vector: the hash is dropped
    f"st - {I64_MAX}",  # empty vector with INT64_MAX
    f"st -7 9",  # negative hash with one type
    f"st x {I64_MIN}",  # INT64_MIN hash
    "st abcdef 3",  # a longer type
]

# Raw wires the probe parses.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    le32(0),  # default object: 4 zero bytes
    le32(1),  # bit set, count missing -> errpos 4
    le32(1) + le32(0),  # zero count behind the bit: dropped on restore
    le32(1) + le32(0) + le64(9),  # zero count plus a trailing hash: the hash is dropped
    le32(1) + le32(1) + td_string(b"a"),  # hash missing -> errpos 12
    le32(1) + le32(1) + td_string(b"a") + le64(5),  # one full element
    le32(1) + le32(2) + td_string(b"a") + td_string(b"b") + le64(6),  # two elements
    le32(1) + le32(1) + td_string(b"") + le64(0),  # empty string element: restore is impossible
    le32(0x80000000),  # unknown bit -> errpos 4
    le32(2) + le32(0),  # unknown bit1 -> errpos 4
    le32(1) + le32(2),  # count 2 with zero bytes left: the guard fires at 8
    le32(1) + le32(1) + le32(9),  # guard passes (4 >= 1), the string fails at 8
    le32(1) + le32(0xFFFFFFFF),  # huge count -> the guard fires at 8
    le32(1) + le32(1) + bytes([5]) + b"abc",  # string data truncated inside the header chunk
    le32(0) + b"\x00",  # trailing byte -> fetch_end errpos 4
    le32(1) + le32(1) + td_string(b"a") + le64(5) + b"\x00",  # trailing byte after the hash
    le32(1) + le32(2) + td_string(b"a"),  # second string missing -> errpos 12
    le32(1) + le32(1) + td_string(b"a") + le32(5),  # hash truncated -> errpos 12
    le32(1) + le32(3) + td_string(b"a") + td_string(b"b") + le64(1),  # third string missing
    le32(1) + le32(1) + td_string(b"x") + le64(I64_MIN),  # INT64_MIN hash round-trip
    le32(1) + le32(1) + bytes([254, 5, 0, 0]) + b"hello" + b"\x00\x00\x00" + le64(7),  # long header
    le32(1) + le32(1) + td_string(b"a") + le64(5) + le64(0),  # eight trailing bytes
    le32(1) + le32(1) + td_string(b"") + le64(0) + b"\x00",  # empty element plus a trailing byte
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = ["a,-,b 5", "-,- 0"]

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=" + "00" * 4),
    ("wire", 1, "st len=20 bytes=0100000001000000016100000100000000000000"),
    (
        "wire",
        3,
        "st len=28 bytes=01000000030000000161000001620000016300000000000000000000",
    ),
    ("wire", 4, "st len=4 bytes=" + "00" * 4),
    ("wire", 7, "st len=20 bytes=0100000001000000017800000000000000000080"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 n=0 types=- hash=0 restore=00000000"),
    ("wire", 11, "p ok=0 errpos=4 left=0 n=0 types=- hash=0 restore=00000000"),
    ("wire", 13, "p ok=1 errpos=-1 left=0 n=0 types=- hash=9 restore=00000000"),
    (
        "wire",
        15,
        "p ok=1 errpos=-1 left=0 n=1 types=61 hash=5 restore=0100000001000000016100000500000000000000",
    ),
    ("wire", 17, "p ok=1 errpos=-1 left=0 n=1 types=- hash=0 restore=-"),
    ("wire", 20, "p ok=0 errpos=8 left=0 n=0 types=- hash=0 restore=00000000"),
    (
        "wire",
        25,
        "p ok=0 errpos=20 left=0 n=1 types=61 hash=5 restore=0100000001000000016100000500000000000000",
    ),
    (
        "wire",
        28,
        "p ok=0 errpos=20 left=0 n=3 types=61,62,00 hash=0 restore=01000000030000000161000001620000010000000000000000000000",
    ),
    (
        "wire",
        29,
        "p ok=1 errpos=-1 left=0 n=1 types=78 hash=-9223372036854775808 restore=0100000001000000017800000000000000000080",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: ReactionManager itself, the database save/load paths and the "
    "reaction-list getters need a live Td",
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


def spec_types(token: str):
    if token == "-":
        return []
    return [b"" if part == "-" else part.encode() for part in token.split(",")]


def print_types(token: str, count: int):
    if count == 0:
        return []
    return [b"" if part == "-" else bytes.fromhex(part) for part in token.split(",")]


def spec_fields(spec: str):
    tokens = spec.split(" ")
    return spec_types(tokens[1]), int(tokens[2])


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
        expected = hexs(reaction_list_wire(*spec_fields(spec)))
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

    # Prediction 4: a `-` restore means an empty element is present; any other
    # restore equals the model of the printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        types = print_types(field(row, "types"), int(field(row, "n")))
        if field(row, "restore") == "-":
            if not any(not reaction for reaction in types):
                print(f"CHECK FAIL wire[{index}]: restore is impossible without an empty element {row!r}")
                ok = False
            continue
        expected = reaction_list_wire(types, int(field(row, "hash")))
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {hexs(expected)!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def dump(cpp_lines: dict[str, list[str]]) -> None:
    for index, row in enumerate(cpp_lines.get("wire", [])):
        print(f"[{index}] {row}")


def check_abort_pairs(args, env) -> bool:
    for spec in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), spec, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), spec, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {spec}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {spec} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {spec}: both aborted (oracle rc={cpp_rc:#x} rust rc={rs_rc})")
    return True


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

    if not check_abort_pairs(args, env):
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
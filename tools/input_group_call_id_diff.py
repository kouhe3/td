"""Judge `td/telegram/InputGroupCallId.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/input_group_call_id_diff.py
    uv run python tools/input_group_call_id_diff.py --selftest

The oracle is `tools/fixtures/input_group_call_id_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is the two-int64 struct
`td::InputGroupCallId` and its predicates:

  * `operator==` / `operator!=` compare ONLY `group_call_id_`, so two values
    that differ only in `access_hash_` are equal;
  * `is_identical` compares both fields -- the only input that separates it
    from `operator==` is a pair with equal ids and different access hashes;
  * `is_valid()` is `group_call_id_ != 0` and ignores the access hash;
  * `get_hash()` is `Hash<int64>()(group_call_id_)`, i.e.
    `randomize_hash(static_cast<uint32>(value + (value >> 32)))` with td's
    murmur3 finalizer -- a function of the id alone, not of the access hash;
  * `operator<<` renders `input group call <id>` with no access hash;
  * the object constructor stores `id_`/`access_hash_` for a real
    `inputGroupCall`, LOG(ERROR)-s and leaves BOTH fields zero for a wrong
    class (`inputGroupCallSlug`), and `CHECK`s a null pointer.

Criteria:

  (a) narration line by line: `mk <id> <hash>` (validity, the print string, the
      hash and the id getter), `eq <id1> <hash1> <id2> <hash2>` (`eq`/`ne`/
      `ident`), `tl <id> <hash>` (`get_input_group_call()` -> construct a second
      value from that object -> its id and access hash), `tlslug` (the
      wrong-class arm), and comment/blank lines that must not disturb the
      commands around them. The corpus covers ids 0/1/-1/INT64_MAX and a zero id
      with a non-zero access hash, hashes 0/7/-1/INT64_MIN, and the three
      equality shapes (hash-only difference, id-only difference, identical);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair (`--check null`): both sides print `before`, then die at
      `CHECK(input_group_call != nullptr)`; compared by exit status and
      pre-abort stdout only;
  (d) `--selftest`: 16 hand-computed cells -- `Hash<int64>` values derived from
      the documented formula, the exact `operator<<` text, `==` vs
      `is_identical` separation, zero-id invalidity, the slug arm's zeros --
      plus two derived mutual predictions (the two same-id `mk` rows carry one
      and the same hash although their access hashes differ, and every `eq` row
      keeps `ne = 1 - eq` with no row equal-but-not-identical inverted).

Not covered: `Hash<int64>` itself and the store/parse templates (they need
`Td`); `LOG(ERROR)`'s stderr text is not part of the criteria.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/input_group_call_id_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/input_group_call_id_probe.exe"
WORK = REPO / "work" / "input_group_call_id"

INT64_MAX = 9223372036854775807
INT64_MIN = -9223372036854775808

CASES = [
    # `mk` at the zero value, one valid id with two access hashes, a negative
    # id, both int64 extremes, and a zero id with a non-zero access hash (which
    # must still be invalid and must not move the hash).
    (
        "mk",
        [
            "mk 0 0",
            "mk 1 0",
            "mk 1 7",
            "mk -1 -1",
            f"mk {INT64_MAX} {INT64_MIN}",
            "mk 0 5",
        ],
    ),
    # Only the hash differs, only the id differs, identical, both zero, and a
    # negative id whose hash differs: `eq` must follow the id alone while
    # `ident` follows both fields.
    (
        "eq",
        [
            "eq 1 7 1 9",
            "eq 1 7 2 7",
            "eq 3 5 3 5",
            "eq 0 0 0 0",
            "eq -5 1 -5 2",
            "eq 0 5 0 0",
        ],
    ),
    # `get_input_group_call()` -> construct from that object -> read both fields
    # back, at a small value and at both int64 extremes.
    ("tl", ["tl 1 7", f"tl {INT64_MIN} {INT64_MAX}"]),
    # A wrong-class object (`inputGroupCallSlug`): LOG(ERROR), both fields zero.
    ("tlslug", ["tlslug"]),
    # Comments and blank/whitespace-only lines are skipped without disturbing
    # the command after them.
    ("skips", ["# comment", "", "   # indented comment", "mk 2 3", "", "   "]),
]

CHECK_CASES = ["null"]

# Hand-computed cells: (case, 0-based line index, expected text).
# `Hash<int64>(v) = randomize_hash(uint32(v + (v >> 32)))` with
#   h ^= h >> 16; h *= 0x85ebca6b; h ^= h >> 13; h *= 0xc2b2ae35; h ^= h >> 16,
# all on 32-bit unsigned words. By hand: 0 -> 0; 1 -> 1364076727;
# 2 -> 821347078; -1 -> 2039857924; INT64_MAX (0x7FFF... + 0x7FFFFFFF wraps to
# 0x800000007FFFFFFE, low word 0x7FFFFFFE) -> 1427853558.
SELFTEST_CELLS = [
    ("mk", 0, "mk id=0 hash=0 valid=0 print=input group call 0 hash=0 get=0"),
    ("mk", 1, "mk id=1 hash=0 valid=1 print=input group call 1 hash=1364076727 get=1"),
    ("mk", 2, "mk id=1 hash=7 valid=1 print=input group call 1 hash=1364076727 get=1"),
    ("mk", 3, "mk id=-1 hash=-1 valid=1 print=input group call -1 hash=2039857924 get=-1"),
    (
        "mk",
        4,
        f"mk id={INT64_MAX} hash={INT64_MIN} valid=1 "
        f"print=input group call {INT64_MAX} hash=1427853558 get={INT64_MAX}",
    ),
    ("mk", 5, "mk id=0 hash=5 valid=0 print=input group call 0 hash=0 get=0"),
    # Same id, different access hashes: equal, not identical.
    ("eq", 0, "eq eq=1 ne=0 ident=0"),
    # Different ids, same access hash: unequal.
    ("eq", 1, "eq eq=0 ne=1 ident=0"),
    # Identical pair.
    ("eq", 2, "eq eq=1 ne=0 ident=1"),
    ("eq", 3, "eq eq=1 ne=0 ident=1"),
    # Negative id, hash differs: still equal, still not identical.
    ("eq", 4, "eq eq=1 ne=0 ident=0"),
    ("eq", 5, "eq eq=1 ne=0 ident=0"),
    ("tl", 0, "tl id=1 hash=7 backid=1 backhash=7"),
    (
        "tl",
        1,
        f"tl id={INT64_MIN} hash={INT64_MAX} backid={INT64_MIN} backhash={INT64_MAX}",
    ),
    # The slug arm logs and leaves both fields zero: id 0, access hash 0,
    # invalid, and the print string of the default value.
    ("tlslug", 0, "tlslug id=0 hash=0 valid=0 print=input group call 0"),
    ("skips", 0, "mk id=2 hash=3 valid=1 print=input group call 2 hash=821347078 get=2"),
]

# Two derived mutual predictions over the whole corpus, not single cells:
#   * `get_hash()` is a function of the id alone -- the two `mk 1 *` rows carry
#     one and the same hash although their access hashes differ;
#   * `!=` is exactly the negation of `==` on every `eq` row.
DERIVED_CELLS = 2


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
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


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def mk_fields(line: str) -> dict[str, str]:
    """The `mk` row carries the access hash (`hash=`) before the print text and
    the id hash (`hash=`) after it; split from the right so the print string may
    contain spaces."""
    body = line[len("mk ") :]
    body, get_value = body.rsplit(" get=", 1)
    body, get_hash = body.rsplit(" hash=", 1)
    body, print_text = body.split(" print=", 1)
    return {
        "id": field(body, "id"),
        "hash": field(body, "hash"),
        "valid": field(body, "valid"),
        "print": print_text,
        "get_hash": get_hash,
        "get": get_value,
    }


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

    expected_rows = {"mk": 6, "eq": 6, "tl": 2, "tlslug": 1, "skips": 1}
    for name, count in expected_rows.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # `get_hash()` is a function of the group call id alone: same id, different
    # access hashes, one and the same hash.
    mk_rows = [mk_fields(row) for row in cpp_lines.get("mk", [])]
    same_id = [fields for fields in mk_rows if fields["id"] == "1"]
    if len(same_id) != 2:
        print(f"CHECK FAIL mk: expected two id=1 rows, got {len(same_id)}")
        ok = False
    else:
        hashes = {fields["get_hash"] for fields in same_id}
        access_hashes = {fields["hash"] for fields in same_id}
        if len(access_hashes) != 2:
            print(f"CHECK FAIL mk: the two id=1 rows share an access hash {access_hashes}")
            ok = False
        if len(hashes) != 1:
            print(f"CHECK FAIL mk: get_hash follows the access hash {sorted(hashes)}")
            ok = False

    # `!=` is exactly the negation of `==` on every pair.
    eq_rows = cpp_lines.get("eq", [])
    for index, row in enumerate(eq_rows):
        if field(row, "ne") != str(1 - int(field(row, "eq"))):
            print(f"CHECK FAIL eq[{index}]: ne is not the negation of eq: {row!r}")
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
    print(
        f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} "
        f"elapsed={elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
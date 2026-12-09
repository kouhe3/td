"""Judge `td::GroupCallMessageLimit` / `td::GroupCallMessageLimits`: C++ vs Rust.

    uv run python tools/group_call_message_limits_diff.py
    uv run python tools/group_call_message_limits_diff.py --selftest
    uv run python tools/group_call_message_limits_diff.py --dump

The oracle is `tools/fixtures/group_call_message_limits_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the two `store`/`parse`
template pairs in `td/telegram/GroupCallMessageLimit.hpp:15-57`:

  * `GroupCallMessageLimit`: a `uint32` flag word with **no declared bits** (the
    zero word is still written), the int64 `star_count_`, then six int32
    fields: `pin_duration_`, `max_text_length_`, `max_emoji_count_`, `color1_`,
    `color2_`, `color_bg_`; always 36 bytes;
  * `GroupCallMessageLimits`: the same zero flag word, then the int32 count
    (written even when empty) and the elements; the default object is 8 bytes;
  * neither parse validates (no `is_valid` call, no CHECK, no version branch),
    so negatives and out-of-range values round-trip;
  * the count guard is `left_len() < size` in bytes
    (`tl_helpers.h:164-176`): a count above the remaining byte count records the
    error right after the count, a smaller count continues and fails at the
    first truncated element;
  * a set flag bit records the error at 4 and parsing continues on zeros.

Criteria:

  (a) narration line by line over one fixed case: eight `st` shapes (default,
      a small one, all negatives, INT64_MAX/INT32 extremes, star-only,
      pin-only, colours-only, all fields distinct), six `sl` shapes (empty,
      one default element, one full, two, a negative one, three), fourteen `p`
      shapes (the empty wire, the 36-byte default, every truncation boundary,
      a full element, an unknown flag bit, trailing bytes), and eight `pl`
      shapes (the empty wire, the 8-byte default, truncations, one element,
      a count-versus-bytes case, a huge count, trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus six derived predictions over every
      row -- each `st`/`sl` byte string equals the Python-built wire, the
      default limit is exactly 36 zero bytes, the empty container is exactly
      8 zero bytes, `ok` iff `errpos == -1` with nothing left over on both
      `p` and `pl`, and every `p` restore equals the model of its printed
      fields.

Unmeasured (printed below): the JSON constructors, `basic()`, `is_valid()`,
`get_level()` and the object getters need `telegram_api`/`Td` objects.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/group_call_message_limits_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/group_call_message_limits_probe.exe"
WORK = REPO / "work" / "group_call_message_limits"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def limit_wire(star: int, pin: int, text: int, emoji: int, c1: int, c2: int, cbg: int) -> bytes:
    return le32(0) + le64(star) + le32(pin) + le32(text) + le32(emoji) + le32(c1) + le32(c2) + le32(cbg)


def limits_wire(elems) -> bytes:
    data = le32(0) + le32(len(elems))
    for elem in elems:
        data += limit_wire(*elem)
    return data


def spec_limit(token: str):
    return [int(part) for part in token.split("/")]


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 0 0 0 0",  # default limit
    "st 1 60 100 5 1 2 3",  # a small one
    "st -1 -1 -1 -1 -1 -1 -1",  # all negatives
    f"st {I64_MAX} {I32_MAX} {I32_MIN} 7 8 9 10",  # scalar extremes
    "st 100 0 0 0 0 0 0",  # star only
    "st 0 5 0 0 0 0 0",  # pin only
    "st 0 0 0 0 11 22 33",  # colours only
    "st 77 88 99 111 222 333 444",  # all fields distinct
]

# sl constructions, written as script lines.
SL_SPECS = [
    "sl -",  # empty vector
    "sl 0/0/0/0/0/0/0",  # one default element
    "sl 1/60/100/5/1/2/3",  # one full element
    "sl 1/2/3/4/5/6/7,8/9/10/11/12/13/14",  # two elements
    "sl -1/-1/-1/-1/-1/-1/-1",  # a negative element
    "sl 1/0/0/0/0/0/0,2/0/0/0/0/0/0,3/0/0/0/0/0/0",  # three elements
]

# Raw limit wires.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    limit_wire(0, 0, 0, 0, 0, 0, 0),  # default object: 36 zero bytes
    le32(0),  # star missing -> errpos 4
    le32(0) + le64(5),  # pin missing -> errpos 12
    le32(0) + le64(5) + le32(1),  # text missing -> errpos 16
    le32(0) + le64(5) + le32(1) + le32(2),  # emoji missing -> errpos 20
    le32(0) + le64(5) + le32(1) + le32(2) + le32(3),  # color1 missing -> errpos 24
    limit_wire(0, 0, 0, 0, 0, 0, 0)[:-8],  # color2 and color_bg missing -> errpos 28
    limit_wire(0, 0, 0, 0, 0, 0, 0)[:-2],  # color_bg truncated -> errpos 32
    limit_wire(9, 8, 7, 6, 5, 4, 3),  # a full element
    le32(1) + limit_wire(0, 0, 0, 0, 0, 0, 0),  # unknown flag bit -> errpos 4
    limit_wire(0, 0, 0, 0, 0, 0, 0) + b"\x00",  # trailing byte -> errpos 36
    limit_wire(-1, -2, -3, -4, -5, -6, -7),  # a negative element
    limit_wire(-1, 1, 2, 3, 4, 5, 6),  # mixed signs
]

# Raw container wires.
PL_WIRES = [
    b"",  # empty wire -> errpos 0
    le32(0) + le32(0),  # default container: 8 zero bytes
    le32(0),  # count missing -> errpos 4
    le32(1) + le32(0),  # unknown flag bit -> errpos 4
    le32(0) + le32(1) + limit_wire(1, 2, 3, 4, 5, 6, 7),  # one element
    le32(0) + le32(2) + limit_wire(1, 2, 3, 4, 5, 6, 7),  # count 2, one element: the second fails at 44
    le32(0) + le32(0xFFFFFFFF),  # huge count -> the guard fires at 8
    le32(0) + le32(1) + limit_wire(1, 2, 3, 4, 5, 6, 7) + b"\x00",  # trailing byte -> errpos 44
]

CASES = [
    ("wire", ["# st"] + ST_SPECS + ["# sl"] + SL_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]
     + ["# pl"] + [f"pl {hexs(data)}" for data in PL_WIRES]),
]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=36 bytes=" + "00" * 36),
    (
        "wire",
        1,
        "st len=36 bytes=0000000001000000000000003c0000006400000005000000010000000200000003000000",
    ),
    (
        "wire",
        3,
        "st len=36 bytes=00000000ffffffffffffff7fffffff7f000000800700000008000000090000000a000000",
    ),
    ("wire", 8, "sl len=8 bytes=" + "00" * 8),
    (
        "wire",
        11,
        "sl len=80 bytes=0000000002000000000000000100000000000000020000000300000004000000050000000600000007000000000000000800000000000000090000000a0000000b0000000c0000000d0000000e000000",
    ),
    (
        "wire",
        13,
        "sl len=116 bytes=0000000003000000000000000100000000000000000000000000000000000000000000000000000000000000000000000200000000000000000000000000000000000000000000000000000000000000000000000300000000000000000000000000000000000000000000000000000000000000",
    ),
    (
        "wire",
        15,
        "p ok=1 errpos=-1 left=0 star=0 pin=0 text=0 emoji=0 c1=0 c2=0 cbg=0 restore=" + "00" * 36,
    ),
    (
        "wire",
        21,
        "p ok=0 errpos=28 left=0 star=0 pin=0 text=0 emoji=0 c1=0 c2=0 cbg=0 restore=" + "00" * 36,
    ),
    (
        "wire",
        23,
        "p ok=1 errpos=-1 left=0 star=9 pin=8 text=7 emoji=6 c1=5 c2=4 cbg=3 restore=000000000900000000000000080000000700000006000000050000000400000003000000",
    ),
    (
        "wire",
        25,
        "p ok=0 errpos=36 left=0 star=0 pin=0 text=0 emoji=0 c1=0 c2=0 cbg=0 restore=" + "00" * 36,
    ),
    ("wire", 29, "pl ok=1 errpos=-1 left=0 n=0 restore=" + "00" * 8),
    ("wire", 30, "pl ok=0 errpos=4 left=0 n=0 restore=" + "00" * 8),
    (
        "wire",
        33,
        "pl ok=0 errpos=44 left=0 n=2 restore=0000000002000000000000000100000000000000020000000300000004000000050000000600000007000000000000000000000000000000000000000000000000000000000000000000000000000000",
    ),
    ("wire", 34, "pl ok=0 errpos=8 left=0 n=0 restore=" + "00" * 8),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(SL_SPECS) + len(P_WIRES) + len(PL_WIRES)}

# Six derived predictions over every row, not single cells.
DERIVED_CELLS = 6

UNMEASURED = [
    "object face: the JSON constructors, basic(), is_valid(), get_level() and "
    "the object getters need telegram_api/Td objects",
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


def spec_st(token: str):
    return [int(part) for part in token.split(" ")[1:]]


def spec_sl(token: str):
    body = token.split(" ")[1]
    if body == "-":
        return []
    return [spec_limit(part) for part in body.split(",")]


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
        expected = hexs(limit_wire(*spec_st(spec)))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: each sl byte string equals the Python-built wire.
    base = len(ST_SPECS)
    for index, spec in enumerate(SL_SPECS):
        expected = hexs(limits_wire(spec_sl(spec)))
        row = rows[base + index]
        if row.startswith("sl len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{base + index}]: sl bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 3: the default limit is exactly 36 zero bytes.
    if rows[0] != "st len=36 bytes=" + "00" * 36:
        print(f"CHECK FAIL wire[0]: default limit is not 36 zero bytes {rows[0]!r}")
        ok = False

    # Prediction 4: the empty container is exactly 8 zero bytes.
    empty_row = rows[len(ST_SPECS)]
    if empty_row != "sl len=8 bytes=" + "00" * 8:
        print(f"CHECK FAIL wire[{len(ST_SPECS)}]: empty container is not 8 zero bytes {empty_row!r}")
        ok = False

    # Prediction 5: `ok` is exactly `errpos == -1` with nothing left over.
    for index, row in enumerate(rows):
        if not (row.startswith("p ") or row.startswith("pl ")):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 6: every p restore equals the store model of its fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = limit_wire(
            int(field(row, "star")),
            int(field(row, "pin")),
            int(field(row, "text")),
            int(field(row, "emoji")),
            int(field(row, "c1")),
            int(field(row, "c2")),
            int(field(row, "cbg")),
        )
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
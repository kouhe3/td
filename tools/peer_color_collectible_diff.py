"""Judge `td::PeerColorCollectible`: C++ oracle vs Rust.

    uv run python tools/peer_color_collectible_diff.py
    uv run python tools/peer_color_collectible_diff.py --selftest
    uv run python tools/peer_color_collectible_diff.py --dump

The oracle is `tools/fixtures/peer_color_collectible_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/PeerColorCollectible.hpp:18-61`):

  * a `uint32` flag word with two derived bits: the dark accent differs from
    the light one, and the dark colour vector differs from the light one;
  * the unconditional payload `unique_gift_id`, `gift_custom_emoji_id` and
    `background_custom_emoji_id` (int64 each), `light_accent_color` (int32) and
    `light_colors` (int32 count plus 4 bytes each), then the optional
    `dark_accent_color` (int32) and `dark_colors` (the same vector shape);
  * `parse` fills each missing dark field from its light counterpart, so the
    all-zero object is 36 bytes;
  * `is_valid()` (both colour vectors non-empty) does not gate the store, and
    there is no CHECK, no parse-time validation and no versioned field: nothing
    aborts and nothing is reset.

Criteria:

  (a) narration line by line over one fixed case: eight `st` shapes (the
      all-zero object, equal dark/light fields, each difference bit, both bits,
      the int64/int32 extremes, a dark vector against an empty light one and a
      100-entry pair of colour vectors) and fourteen `p` shapes (the all-zero
      object, flag flips where a set bit disagrees with its value, the parse
      fill, an unknown bit above the second, truncation at every field, the
      vector count guard, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the all-zero
      object restores to 36 zero bytes, `ok` iff `errpos == -1` with nothing
      left over, every restore equals the store model of its printed fields,
      and every missing-bit row has its dark fields filled from the light ones.

Unmeasured (printed below): the object face (`get_upgraded_gift_colors_object`,
the telegram_api constructor and the comparison) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/peer_color_collectible_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/peer_color_collectible_probe.exe"
WORK = REPO / "work" / "peer_color_collectible"

INT32_MAX = (1 << 31) - 1
INT32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def i32_vector(values) -> bytes:
    return le32(len(values)) + b"".join(le32(value) for value in values)


def collectible_wire(gift: int, emoji: int, bg: int, light: int, light_colors, dark: int, dark_colors) -> bytes:
    flags = (1 if dark != light else 0) | (2 if dark_colors != light_colors else 0)
    data = le32(flags) + le64(gift) + le64(emoji) + le64(bg) + le32(light) + i32_vector(light_colors)
    if dark != light:
        data += le32(dark)
    if dark_colors != light_colors:
        data += i32_vector(dark_colors)
    return data


def raw_wire(flags: int, gift: int, emoji: int, bg: int, light: int, light_colors, tail: bytes = b"") -> bytes:
    return le32(flags) + le64(gift) + le64(emoji) + le64(bg) + le32(light) + i32_vector(light_colors) + tail


LONG_COLORS = list(range(100))

# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 0 - 0 -",  # the all-zero object
    "st 1 2 3 10 1,2,3 10 1,2,3",  # equal dark and light: no bits
    "st 1 2 3 10 1,2,3 11 1,2,3",  # the dark accent alone
    "st 1 2 3 10 1,2,3 10 4,5",  # the dark vectors alone
    "st 1 2 3 10 1,2,3 11 4,5",  # both bits
    "st 9223372036854775807 -1 -2 -2147483648 -2147483648 2147483647 2147483647",  # extremes
    "st 0 0 0 0 - 5 7",  # an empty light vector against a dark one
    f"st 7 8 9 1 {','.join(str(value) for value in LONG_COLORS)} 2 "
    f"{','.join(str(value + 1000) for value in LONG_COLORS)}",  # 100-entry vectors
]

# Raw wires the probe parses.
P_WIRES = [
    raw_wire(0, 0, 0, 0, 0, []),  # the all-zero object: 36 zero bytes
    raw_wire(1, 1, 2, 3, 10, [1, 2], tail=le32(10)),  # bit0 set but the dark accent equals the light one
    raw_wire(2, 1, 2, 3, 10, [1, 2], tail=i32_vector([1, 2])),  # bit1 set but the dark vector equals the light one
    raw_wire(3, 1, 2, 3, 10, [1, 2], tail=le32(11) + i32_vector([4, 5])),  # both dark fields really differ
    raw_wire(0, 1, 2, 3, 10, [1, 2]),  # no bits: the parse fills the dark fields from the light ones
    raw_wire(4, 0, 0, 0, 0, []),  # an unknown bit above the second -> errpos 4
    le32(0),  # truncated inside the first int64 -> errpos 4
    le32(0) + le64(1),  # truncated inside the second int64 -> errpos 12
    le32(0) + le64(1) + le64(2) + le64(3) + le32(0) + le32(5) + le32(1) + le32(2),  # count 5, two colours
    raw_wire(0, 1, 2, 3, 10, [1, 2]) + le32(0),  # trailing bytes -> errpos 44 (the object is 44 bytes)
    b"",  # empty wire -> errpos 0
    raw_wire(3, 1, 2, 3, 10, [1, 2], tail=le32(11)),  # the dark vector is missing -> errpos 48
    raw_wire(0, I64_MAX, -1, -2, INT32_MAX, [INT32_MIN]),  # int64 and int32 extremes
    raw_wire(0, 1, 2, 3, 10, LONG_COLORS),  # the light vector alone: the dark one is filled
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=36 bytes=" + "00" * 36),
    (
        "wire",
        1,
        "st len=48 bytes=000000000100000000000000020000000000000003000000000000000a00000003000000010000000200000003000000",
    ),
    (
        "wire",
        2,
        "st len=52 bytes=010000000100000000000000020000000000000003000000000000000a00000003000000010000000200000003000000"
        "0b000000",
    ),
    (
        "wire",
        3,
        "st len=60 bytes=020000000100000000000000020000000000000003000000000000000a00000003000000010000000200000003000000"
        "020000000400000005000000",
    ),
    (
        "wire",
        4,
        "st len=64 bytes=030000000100000000000000020000000000000003000000000000000a00000003000000010000000200000003000000"
        "0b000000020000000400000005000000",
    ),
    (
        "wire",
        6,
        "st len=48 bytes=030000000000000000000000000000000000000000000000000000000000000000000000050000000100000007000000",
    ),
    ("wire", 8, "p ok=1 errpos=-1 left=0 gift=0 emoji=0 bg=0 light=0 light_colors=- dark=0 dark_colors=- restore=" + "00" * 36),
    (
        "wire",
        9,
        "p ok=1 errpos=-1 left=0 gift=1 emoji=2 bg=3 light=10 light_colors=1,2 dark=10 dark_colors=1,2 "
        "restore=000000000100000000000000020000000000000003000000000000000a000000020000000100000002000000",
    ),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 gift=1 emoji=2 bg=3 light=10 light_colors=1,2 dark=10 dark_colors=1,2 "
        "restore=000000000100000000000000020000000000000003000000000000000a000000020000000100000002000000",
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 gift=1 emoji=2 bg=3 light=10 light_colors=1,2 dark=11 dark_colors=4,5 "
        "restore=030000000100000000000000020000000000000003000000000000000a0000000200000001000000020000000b00000002000000"
        "0400000005000000",
    ),
    (
        "wire",
        12,
        "p ok=1 errpos=-1 left=0 gift=1 emoji=2 bg=3 light=10 light_colors=1,2 dark=10 dark_colors=1,2 "
        "restore=000000000100000000000000020000000000000003000000000000000a000000020000000100000002000000",
    ),
    ("wire", 13, "p ok=0 errpos=4 left=0 gift=0 emoji=0 bg=0 light=0 light_colors=- dark=0 dark_colors=- restore=" + "00" * 36),
    (
        "wire",
        16,
        "p ok=0 errpos=44 left=0 gift=1 emoji=2 bg=3 light=0 light_colors=1,2,0,0,0 dark=0 dark_colors=1,2,0,0,0 "
        "restore=00000000010000000000000002000000000000000300000000000000000000000500000001000000020000000000000000000000"
        "00000000",
    ),
    (
        "wire",
        19,
        "p ok=0 errpos=48 left=0 gift=1 emoji=2 bg=3 light=10 light_colors=1,2 dark=11 dark_colors=- "
        "restore=030000000100000000000000020000000000000003000000000000000a0000000200000001000000020000000b00000000000000",
    ),
    (
        "wire",
        20,
        "p ok=1 errpos=-1 left=0 gift=9223372036854775807 emoji=-1 bg=-2 light=2147483647 light_colors=-2147483648 "
        "dark=2147483647 dark_colors=-2147483648 "
        "restore=00000000ffffffffffffff7ffffffffffffffffffeffffffffffffffffffff7f0100000000000080",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: get_upgraded_gift_colors_object, the telegram_api constructor and the "
    "comparison need a live Td",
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


def parse_i32_list(text: str):
    if text == "-":
        return []
    return [int(item) for item in text.split(",")]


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
        tokens = spec.split(" ")
        expected = hexs(
            collectible_wire(
                int(tokens[1]),
                int(tokens[2]),
                int(tokens[3]),
                int(tokens[4]),
                parse_i32_list(tokens[5]),
                int(tokens[6]),
                parse_i32_list(tokens[7]),
            )
        )
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the all-zero object restores to 36 zero bytes.
    if rows[0] != "st len=36 bytes=" + "00" * 36:
        print(f"CHECK FAIL wire[0]: the all-zero object is not 36 zero bytes {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` leaves nothing.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 4: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = collectible_wire(
            int(field(row, "gift")),
            int(field(row, "emoji")),
            int(field(row, "bg")),
            int(field(row, "light")),
            parse_i32_list(field(row, "light_colors")),
            int(field(row, "dark")),
            parse_i32_list(field(row, "dark_colors")),
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
            ok = False

    # Prediction 5: a clear bit means the dark field was filled from the light one.
    for offset, data in enumerate(P_WIRES):
        row = rows[len(ST_SPECS) + offset]
        flags = int.from_bytes(data[:4], "little") if len(data) >= 4 else 0
        if flags & 1 == 0 and field(row, "dark") != field(row, "light"):
            print(f"CHECK FAIL wire[{len(ST_SPECS) + offset}]: a clear bit0 did not fill the dark accent {row!r}")
            ok = False
        if flags & 2 == 0 and field(row, "dark_colors") != field(row, "light_colors"):
            print(f"CHECK FAIL wire[{len(ST_SPECS) + offset}]: a clear bit1 did not fill the dark colours {row!r}")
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
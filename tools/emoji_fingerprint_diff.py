"""Judge `td/telegram/misc.cpp` lines 323-388: `get_emoji_fingerprint(uint64)`
and `get_emoji_fingerprints(const unsigned char *)`, C++ oracle vs Rust.

    uv run python tools/emoji_fingerprint_diff.py
    uv run python tools/emoji_fingerprint_diff.py --selftest

The oracle is `tools/fixtures/emoji_fingerprint_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). Both faces are pure: a 333-entry table of
`u8""` literals indexed by `(num & 0x7FFFFFFFFFFFFFFF) % 333`, and the same
mapping applied to the four big-endian `uint64` of a 32-byte buffer.

Criteria:

  (a) narration line by line: every index 0..332 (`fp <i>`), the wrap family
      (333/334/665/666/1000/0x7FFFFFFFFFFFFFFF), the sign-bit pairs (`n` and
      `n | 1 << 63`) and four 32-byte buffers (all-zero, all-FF, an asymmetric
      pattern that separates the two endiannesses, and one whose four values
      land on four different indices);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: the table is re-derived here by parsing the `u8""` escapes
      out of `td/telegram/misc.cpp` (`\\UXXXXXXXX`, `\\uXXXX`, bare bytes) —
      so the oracle is not grading itself — and every one of the 333 `fp`
      lines must equal the parsed entry byte for byte; plus hand-computed
      cells, the table length 333, `fp 333` == `fp 0`,
      `fp 0x8000000000000000` == `fp 0` and one full `fps` row set.

Not covered: there are no abort paths in either function (no CHECK, no
UNREACHABLE, and `get_emoji_fingerprints` never validates the buffer length),
so the corpus feeds only well-formed commands and 32-byte buffers; `fpmask`
is not needed because `fp` already shows the mask through the sign-bit pairs.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/emoji_fingerprint_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/emoji_fingerprint_probe.exe"
WORK = REPO / "work" / "emoji_fingerprint"
MISC_CPP = REPO / "td" / "telegram" / "misc.cpp"

TABLE_SIZE = 333
SIGN_BIT = 1 << 63
MASK = 0x7FFFFFFFFFFFFFFF

WRAP_NUMBERS = [333, 334, 665, 666, 1000, 0x7FFFFFFFFFFFFFFF]

SIGNBIT_NUMBERS = [0, 1, 332, 333, 0x0123456789ABCDEF, 0x7FFFFFFFFFFFFFFF, 0xFFFFFFFFFFFFFFFF]

# Four 32-byte buffers: all zero, all 0xFF, a big/little-endian separator whose
# four values land on distinct indices (195/217/11/149), and one built so the
# four values are 0, 7, 333005 and 123456789 -> indices 0/7/5/36.
BUFFERS = [
    "00" * 32,
    "ff" * 32,
    "0123456789abcdeffedcba987654321000112233445566778899aabbccddeeff",
    "0000000000000000" "0000000000000007" "00000000000514cd" "00000000075bcd15",
]


def signbit_lines() -> list[str]:
    lines = []
    for num in SIGNBIT_NUMBERS:
        for value in (num, num | SIGN_BIT):
            lines.append(f"fp 0x{value:x}")
    return lines


CASES = [
    ("indices", [f"fp {index}" for index in range(TABLE_SIZE)]),
    ("wrap", [f"fp {num}" for num in WRAP_NUMBERS[:-1]] + [f"fp 0x{WRAP_NUMBERS[-1]:x}"]),
    ("signbit", signbit_lines()),
    ("buffers", [f"fps {buffer}" for buffer in BUFFERS]),
]

# Hand-computed cells: (case, 0-based line index, expected text). The bytes are
# the UTF-8 encodings of the escapes in `misc.cpp`: index 43 is `\u270c`,
# index 320 is `\u0031\u20e3`, index 332 is the entry after the
# `// comment for clang-format` line.
SELFTEST_CELLS = [
    ("indices", 0, "fp n=0 len=4 hex=f09f9889"),
    ("indices", 1, "fp n=1 len=4 hex=f09f988d"),
    ("indices", 43, "fp n=43 len=3 hex=e29c8c"),
    ("indices", 100, "fp n=100 len=4 hex=f09f9094"),
    ("indices", 320, "fp n=320 len=4 hex=30e283a3"),
    ("indices", 331, "fp n=331 len=4 hex=f09f94b6"),
    ("indices", 332, "fp n=332 len=4 hex=f09f94b7"),
    ("wrap", 0, "fp n=333 len=4 hex=f09f9889"),
    ("wrap", 1, "fp n=334 len=4 hex=f09f988d"),
    ("wrap", 2, "fp n=665 len=4 hex=f09f94b7"),
    ("wrap", 3, "fp n=666 len=4 hex=f09f9889"),
    ("wrap", 4, "fp n=1000 len=4 hex=f09f988d"),
    ("wrap", 5, "fp n=9223372036854775807 len=4 hex=f09f928d"),
    ("signbit", 0, "fp n=0 len=4 hex=f09f9889"),
    ("signbit", 1, "fp n=9223372036854775808 len=4 hex=f09f9889"),
    ("signbit", 13, "fp n=18446744073709551615 len=4 hex=f09f928d"),
    ("buffers", 0, "fps i=0 n=0 len=4 hex=f09f9889"),
    ("buffers", 5, "fps i=1 n=18446744073709551615 len=4 hex=f09f928d"),
    ("buffers", 8, "fps i=0 n=81985529216486895 len=4 hex=f09f8eac"),
    ("buffers", 15, "fps i=3 n=123456789 len=4 hex=f09f9183"),
]

# (case, line, case, line): the two fingerprint lines must agree on everything
# after `n=`, i.e. the mask makes them select the same entry.
EQUALS_PINS = [
    ("wrap", 0, "indices", 0),  # fp 333 == fp 0
    ("signbit", 1, "indices", 0),  # fp 0x8000000000000000 == fp 0
]

# The four `fps` lines of BUFFERS[3], recomputed from the parsed table.
FPS_PIN_CASE = "buffers"
FPS_PIN_FIRST_LINE = 4 * (len(BUFFERS) - 1)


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


def decode_escape(literal: str) -> bytes:
    """Decode the body of one C++ `u8""` literal into UTF-8 bytes."""
    out = bytearray()
    index = 0
    while index < len(literal):
        char = literal[index]
        if char != "\\":
            out.extend(char.encode("utf-8"))
            index += 1
            continue
        escape = literal[index + 1]
        if escape == "U":
            out.extend(chr(int(literal[index + 2 : index + 10], 16)).encode("utf-8"))
            index += 10
        elif escape == "u":
            out.extend(chr(int(literal[index + 2 : index + 6], 16)).encode("utf-8"))
            index += 6
        elif escape == "x":
            out.append(int(literal[index + 2 : index + 4], 16))
            index += 4
        else:
            raise ValueError(f"unsupported escape \\{escape} in {literal!r}")
    return bytes(out)


def parse_table() -> list[bytes]:
    """Re-derive the table straight from the `u8""` escapes in `misc.cpp`."""
    text = MISC_CPP.read_text(encoding="utf-8")
    start = text.index("vector<Slice> emojis{")
    body = text[start : text.index("}", start)]
    literals = re.findall(r'u8"((?:[^"\\]|\\.)*)"', body)
    return [decode_escape(literal) for literal in literals]


def fp_tail(line: str):
    """`len=.. hex=..` of an `fp n=.. len=.. hex=..` line, or None."""
    parts = line.split(" ", 2)
    if len(parts) != 3 or parts[0] != "fp" or not parts[1].startswith("n="):
        return None
    return parts[2]


def expected_fps_lines(buffer: bytes, table: list[bytes]) -> list[str]:
    lines = []
    for i in range(4):
        num = int.from_bytes(buffer[8 * i : 8 * i + 8], "big")
        entry = table[(num & MASK) % len(table)]
        lines.append(f"fps i={i} n={num} len={len(entry)} hex={entry.hex()}")
    return lines


def selftest(cpp_lines: dict[str, list[str]]) -> bool:
    ok = True
    checks = 0

    table = parse_table()
    if len(table) != TABLE_SIZE:
        print(f"CHECK FAIL table: parsed {len(table)} entries from misc.cpp, expected {TABLE_SIZE}")
        return False
    checks += 1

    indices = cpp_lines.get("indices", [])
    if len(indices) != TABLE_SIZE:
        print(f"CHECK FAIL indices: {len(indices)} lines, expected {TABLE_SIZE}")
        return False
    mismatch = 0
    for index, entry in enumerate(table):
        expected = f"fp n={index} len={len(entry)} hex={entry.hex()}"
        if indices[index] != expected:
            if mismatch == 0:
                print(f"CHECK FAIL indices[{index}]: oracle={indices[index]!r} parsed={expected!r}")
            mismatch += 1
        else:
            checks += 1
    if mismatch:
        print(f"CHECK FAIL indices: {mismatch} of {TABLE_SIZE} lines disagree with the parsed table")
        ok = False

    for name, index, expected in SELFTEST_CELLS:
        lines = cpp_lines.get(name)
        if lines is None or index >= len(lines):
            print(f"CHECK FAIL {name}[{index}]: missing line")
            ok = False
            continue
        if lines[index] != expected:
            print(f"CHECK FAIL {name}[{index}]: oracle={lines[index]!r} expected={expected!r}")
            ok = False
        else:
            checks += 1

    for name_a, index_a, name_b, index_b in EQUALS_PINS:
        lines_a = cpp_lines.get(name_a, [])
        lines_b = cpp_lines.get(name_b, [])
        if index_a >= len(lines_a) or index_b >= len(lines_b):
            print(f"CHECK FAIL pin {name_a}[{index_a}] == {name_b}[{index_b}]: missing line")
            ok = False
            continue
        tail_a = fp_tail(lines_a[index_a])
        tail_b = fp_tail(lines_b[index_b])
        if tail_a is None or tail_a != tail_b:
            print(
                f"CHECK FAIL pin {name_a}[{index_a}] == {name_b}[{index_b}]: "
                f"{lines_a[index_a]!r} vs {lines_b[index_b]!r}"
            )
            ok = False
        else:
            checks += 1

    buffer = bytes.fromhex(BUFFERS[-1])
    nums = [int.from_bytes(buffer[8 * i : 8 * i + 8], "big") for i in range(4)]
    selected = [(num & MASK) % TABLE_SIZE for num in nums]
    if len(set(selected)) != 4:
        print(f"CHECK FAIL fps buffer: indices {selected} are not four distinct ones")
        ok = False
    else:
        checks += 1
    expected = expected_fps_lines(buffer, table)
    actual = cpp_lines.get(FPS_PIN_CASE, [])[FPS_PIN_FIRST_LINE : FPS_PIN_FIRST_LINE + 4]
    for i, (a, b) in enumerate(zip(actual, expected)):
        if a != b:
            print(f"CHECK FAIL fps row {i}: oracle={a!r} parsed={b!r}")
            ok = False
        else:
            checks += 1
    if len(actual) != len(expected):
        print(f"CHECK FAIL fps rows: oracle lines={len(actual)} expected={len(expected)}")
        ok = False

    if ok:
        print(f"  selftest {checks} cells OK")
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
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
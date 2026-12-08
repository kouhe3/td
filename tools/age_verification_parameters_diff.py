"""Judge `td::AgeVerificationParameters` (`td/telegram/AgeVerificationParameters.hpp`): C++ vs Rust.

    uv run python tools/age_verification_parameters_diff.py
    uv run python tools/age_verification_parameters_diff.py --selftest

The oracle is `tools/fixtures/age_verification_parameters_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/AgeVerificationParameters.hpp:14-32`): a `uint32`
flag word with one bit (`need_verification_`, a real stored member; parse refuses
a nonzero higher bit but keeps reading on zeros), then `bot_username_` (TL
string), `country_` (TL string), `min_age_` (`int32`). No validation, so the
default object is 16 bytes.

Criteria:

  (a) narration line by line over one fixed case: `st` shapes for both flag
      values, non-empty/empty strings, the `INT32` extremes and a >253-byte
      string, plus `p` shapes for clean round-trips, a nonzero higher flag bit,
      truncations and trailing bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus derived predictions over every row --
      the default object is exactly 16 bytes, `ok` iff `errpos == -1` with
      nothing left over, every `st` byte string equals the Python-built wire, and
      every clean `p` round-trips its fields verbatim.

Unmeasured (printed below): the object face needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/age_verification_parameters_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/age_verification_parameters_probe.exe"
WORK = REPO / "work" / "age_verification_parameters"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def tl_string(data: bytes) -> bytes:
    n = len(data)
    if n < 254:
        prefix = bytes([n])
    elif n < (1 << 24):
        prefix = bytes([254, n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF])
    else:
        prefix = bytes([255]) + (n & 0xFFFFFFFF).to_bytes(4, "little") + b"\x00\x00\x00"
    body = prefix + data
    return body + b"\x00" * ((-len(body)) % 4)


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def wire(need: int, bot: bytes, country: bytes, min_age: int) -> bytes:
    return le32(need) + tl_string(bot) + tl_string(country) + le32(min_age)


# st constructions: (need_verification, bot-hex, country-hex, min_age).
ST_SPECS = [
    ("0", "-", "-", "0"),  # default object
    ("1", "626f74", "5553", "18"),  # need + "bot" / "US"
    ("1", "-", "-", str(I32_MAX)),
    ("0", "626f74", "5553", str(I32_MIN)),
    ("1", "62" * 260, "55", "1"),  # 260-byte bot_username: `fe` prefix
]

# p wires: raw bytes the probe parses.
P_WIRES = [
    wire(0, b"", b"", 0),  # default 16 bytes
    wire(1, b"bot", b"US", 18),  # round-trip
    wire(1, b"", b"", 0),  # need only
    wire(1, b"", b"", 0)[:4],  # flags only -> bot fetch fails at 4
    wire(1, b"", b"", 0)[:8],  # flags+bot -> country fetch fails at 8
    wire(1, b"", b"", 0)[:12],  # flags+bot+country -> min_age fetch fails at 12
    le32(2) + tl_string(b"") + tl_string(b"") + le32(0),  # flag bit1 -> errpos 4
    wire(0, b"", b"", 0) + b"\x00\x00\x00\x00",  # trailing bytes -> fetch_end error at 16
    b"",  # empty wire -> errpos 0
    wire(1, b"a" * 260, b"US", 7),  # long string round-trip
]

WIRE = [f"st {n} {b} {c} {m}" for n, b, c, m in ST_SPECS] + [f"p {hexs(w)}" for w in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=16 bytes=00000000000000000000000000000000"),
    ("wire", 1, "st len=16 bytes=0100000003626f740255530012000000"),
    ("wire", 2, "st len=16 bytes=010000000000000000000000ffffff7f"),
    ("wire", 3, "st len=16 bytes=0000000003626f740255530000000080"),
    ("wire", 5, "p ok=1 errpos=-1 left=0 need=0 bot=- country=- min_age=0 restore=00000000000000000000000000000000"),
    ("wire", 6, "p ok=1 errpos=-1 left=0 need=1 bot=626f74 country=5553 min_age=18 restore=0100000003626f740255530012000000"),
    ("wire", 7, "p ok=1 errpos=-1 left=0 need=1 bot=- country=- min_age=0 restore=01000000000000000000000000000000"),
    ("wire", 8, "p ok=0 errpos=4 left=0 need=1 bot=- country=- min_age=0 restore=01000000000000000000000000000000"),
    ("wire", 9, "p ok=0 errpos=8 left=0 need=1 bot=- country=- min_age=0 restore=01000000000000000000000000000000"),
    ("wire", 10, "p ok=0 errpos=12 left=0 need=1 bot=- country=- min_age=0 restore=01000000000000000000000000000000"),
    ("wire", 11, "p ok=0 errpos=4 left=0 need=0 bot=- country=- min_age=0 restore=00000000000000000000000000000000"),
    ("wire", 12, "p ok=0 errpos=16 left=0 need=0 bot=- country=- min_age=0 restore=00000000000000000000000000000000"),
    ("wire", 13, "p ok=0 errpos=0 left=0 need=0 bot=- country=- min_age=0 restore=00000000000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the AgeVerificationParameters constructor and converter need a live Td",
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


def build_wire(need: str, bot_hex: str, country_hex: str, min_age: str) -> bytes:
    bot = b"" if bot_hex == "-" else bytes.fromhex(bot_hex)
    country = b"" if country_hex == "-" else bytes.fromhex(country_hex)
    return wire(int(need), bot, country, int(min_age))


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
        expected = hexs(build_wire(*spec))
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

    # Prediction 3: the default object is exactly 16 zero bytes.
    default_index = ST_SPECS.index(("0", "-", "-", "0"))
    if rows[default_index] != "st len=16 bytes=" + "00" * 16:
        print(f"CHECK FAIL wire[{default_index}]: default object is not 16 zero bytes {rows[default_index]!r}")
        ok = False

    # Prediction 4: the clean `p` round-trips reproduce the reported fields.
    for index, row in enumerate(rows):
        if not row.startswith("p ") or field(row, "ok") != "1":
            continue
        # Re-derive the strings from the reported hex and re-store them.
        bot = b"" if field(row, "bot") == "-" else bytes.fromhex(field(row, "bot"))
        country = b"" if field(row, "country") == "-" else bytes.fromhex(field(row, "country"))
        expected = hexs(wire(int(field(row, "need")), bot, country, int(field(row, "min_age"))))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{index}]: restore differs from the reconstructed wire {row!r}")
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
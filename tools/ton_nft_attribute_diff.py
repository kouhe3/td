"""Judge `td::TonNftAttribute` (`td/telegram/TonNft.hpp`): C++ oracle vs Rust.

    uv run python tools/ton_nft_attribute_diff.py
    uv run python tools/ton_nft_attribute_diff.py --selftest

The oracle is `tools/fixtures/ton_nft_attribute_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair:

  * a `uint32` flag word with **zero** declared bits: `store` always writes 0
    and `parse` rejects any set bit at offset 4;
  * `trait_type_` and `value_` (two TL strings), neither validated, so the empty
    object is 12 bytes;
  * no CHECK: nothing aborts. `TonNft` itself reads `storer.context()` and stays
    out of this lane.

Criteria:

  (a) narration line by line over one fixed case: four `st` shapes (empty, a real
      `name`/`Handsome Dog` pair, an empty trait with `1`, and two one-byte
      strings) and eight `p` shapes (a round-trip, three undeclared-bit forms,
      missing trait, missing value, a trailing byte, and `a`/`bc` with and
      without its trailing pad);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the flag word is always 0, the two strings account for the whole
      buffer, and `ok` iff `errpos == -1` with nothing left over.

Unmeasured (printed below): the object face (the `telegram_api` constructor,
`get_ton_nft_attribute_object`, `operator==` and the printers) and `TonNft`
itself (it needs `storer.context()`) are out of scope.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/ton_nft_attribute_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/ton_nft_attribute_probe.exe"
WORK = REPO / "work" / "ton_nft_attribute"

WIRE = [
    "st - -",
    "st 6e616d65 48616e64736f6d6520446f67",
    "st - 31",
    "st 04 05",
    "p 000000000000000000000000",
    "p 01000000",
    "p 010000000000000000000000",
    "p 00000000",
    "p 0000000000000000",
    "p 00000000000000000000000000",
    "p 000000000161000002626300",
    "p 00000000016100000262630000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000000000000000000"),
    ("wire", 1, "st len=28 bytes=00000000046e616d650000000c48616e64736f6d6520446f67000000"),
    ("wire", 2, "st len=12 bytes=000000000000000001310000"),
    ("wire", 3, "st len=12 bytes=000000000104000001050000"),
    ("wire", 4, "p ok=1 errpos=-1 left=0 restore=000000000000000000000000"),
    ("wire", 5, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 6, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 7, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 8, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    ("wire", 9, "p ok=0 errpos=12 left=0 restore=000000000000000000000000"),
    ("wire", 10, "p ok=1 errpos=-1 left=0 restore=000000000161000002626300"),
    ("wire", 11, "p ok=0 errpos=12 left=0 restore=000000000161000002626300"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the telegram_api constructor, get_ton_nft_attribute_object, operator== and the "
    "printers; TonNft itself needs storer.context()",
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


def string_size(prefix: int, length: int) -> int:
    if length < 254:
        stored = length + 1
    elif length < (1 << 24):
        stored = length + 4
    else:
        stored = length + 8
    return (stored + 3) & ~3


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

    def rows():
        for index, row in enumerate(cpp_lines.get("wire", [])):
            if row.startswith("st "):
                yield index, row, field(row, "bytes")
            elif row.startswith("p "):
                yield index, row, field(row, "restore")

    # Prediction 1: the flag word is always zero.
    for index, row, text in rows():
        if text[:8] != "00000000":
            print(f"CHECK FAIL wire[{index}]: non-zero flag word {row!r}")
            ok = False

    # Prediction 2: the two strings account for the whole buffer.
    for index, row, text in rows():
        data = bytes.fromhex(text)
        position = 4
        for _ in range(2):
            if position + 4 > len(data):
                print(f"CHECK FAIL wire[{index}]: a string header runs past the buffer {row!r}")
                ok = False
                break
            prefix = data[position]
            if prefix < 254:
                length = prefix
            elif prefix == 254:
                length = data[position + 1] | (data[position + 2] << 8) | (data[position + 3] << 16)
            else:
                length = int.from_bytes(data[position + 1 : position + 8], "little")
            position += string_size(prefix, length)
        else:
            if position != len(data):
                print(f"CHECK FAIL wire[{index}]: the strings do not fill the buffer {row!r}")
                ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves
    # a byte behind.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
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
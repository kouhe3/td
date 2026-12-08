"""Judge `td::WebBrowserSettings` (`td/telegram/WebBrowserSettings.hpp`): C++ oracle vs Rust.

    uv run python tools/web_browser_settings_diff.py
    uv run python tools/web_browser_settings_diff.py --selftest

The oracle is `tools/fixtures/web_browser_settings_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair, with
the nested (already judged) `WebDomainException` as its payload:

  * a `uint32` of four flags — bit 0 `open_external_browser_`, bit 1
    `display_close_button_` (copied), bit 2 `has_external_exceptions`, bit 3
    `has_inapp_exceptions` (both computed from `!empty()`);
  * the optional external vector, the optional inapp vector, and the
    **unconditional** `int64 hash_` at the tail, so the empty object is exactly
    12 bytes;
  * the nested exception is 1 computed flag + three TL strings + an optional
    `int64`;
  * no CHECK: nothing aborts.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes (empty, each
      copied bit, external only, inapp only with `-1`, and both vectors with
      `-2`) and eleven `p` shapes (a round-trip, an undeclared bit with and
      without a payload, a missing hash, a declared vector with no count, a
      count of zero, the `0x7fffffff` count, a truncated first exception,
      trailing bytes and an inapp-only header);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the flag word never carries an undeclared bit, every object is at
      least flags + hash (12 bytes), and `ok` iff `errpos == -1` with nothing
      left over.

Unmeasured (printed below): the object face (`get_browser_settings_object`,
`update_from`, `get_open_external_browser`, `get_hash`, the `telegram_api`
constructor and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/web_browser_settings_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/web_browser_settings_probe.exe"
WORK = REPO / "work" / "web_browser_settings"

WIRE = [
    "st 0000 - -",
    "st 1000 - -",
    "st 1100 - -",
    "st 0001 6578616d706c652e636f6d,68747470733a2f2f6578616d706c652e636f6d,6869,0 -",
    "st 0000 - 6578616d706c652e636f6d,-,-,-1",
    "st 0011 6578616d706c652e636f6d,-,6869,42 612e636f6d,68747470733a2f2f612e636f6d,,-2",
    "p 000000000000000000000000",
    "p 10000000",
    "p 100000000000000000000000",
    "p 00000000",
    "p 04000000",
    "p 0400000000000000",
    "p 04000000000000000000000000000000",
    "p 040000007fffffff",
    "p 0400000001000000",
    "p 00000000000000000000000000",
    "p 0800000001000000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000000000000000000"),
    ("wire", 1, "st len=12 bytes=010000000000000000000000"),
    ("wire", 2, "st len=12 bytes=030000000000000000000000"),
    (
        "wire",
        3,
        "st len=56 bytes=0400000001000000000000000b6578616d706c652e636f6d"
        "1368747470733a2f2f6578616d706c652e636f6d026869000000000000000000",
    ),
    (
        "wire",
        4,
        "st len=48 bytes=0800000001000000010000000b6578616d706c652e636f6d"
        "0000000000000000ffffffffffffffff0000000000000000",
    ),
    ("wire", 6, "p ok=1 errpos=-1 left=0 restore=000000000000000000000000"),
    ("wire", 7, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 8, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 9, "p ok=0 errpos=4 left=0 restore=000000000000000000000000"),
    ("wire", 11, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    ("wire", 12, "p ok=1 errpos=-1 left=0 restore=000000000000000000000000"),
    ("wire", 13, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    ("wire", 14, "p ok=0 errpos=8 left=0 restore=000000000000000000000000"),
    ("wire", 15, "p ok=0 errpos=12 left=0 restore=000000000000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_browser_settings_object, update_from, get_open_external_browser, get_hash, "
    "the telegram_api constructor and the printers need a live Td",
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

    def rows():
        for index, row in enumerate(cpp_lines.get("wire", [])):
            if row.startswith("st "):
                yield index, row, field(row, "bytes")
            elif row.startswith("p "):
                yield index, row, field(row, "restore")

    # Prediction 1: the flag word only ever carries the four declared bits.
    for index, row, text in rows():
        flags = int.from_bytes(bytes.fromhex(text[:8]), "little")
        if flags & ~0xF:
            print(f"CHECK FAIL wire[{index}]: flags {flags:#x} carry an undeclared bit {row!r}")
            ok = False

    # Prediction 2: flags + the unconditional hash is the floor.
    for index, row, text in rows():
        if len(text) < 24:
            print(f"CHECK FAIL wire[{index}]: object shorter than flags + hash {row!r}")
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
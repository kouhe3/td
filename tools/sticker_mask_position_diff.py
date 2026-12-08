"""Judge `td::StickerMaskPosition` (`td/telegram/StickerMaskPosition.hpp`): C++ oracle vs Rust.

    uv run python tools/sticker_mask_position_diff.py
    uv run python tools/sticker_mask_position_diff.py --selftest

The oracle is `tools/fixtures/sticker_mask_position_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair:

  * `point_` (`int32`) and three `double`s — no flag word, so the empty object
    is 28 bytes;
  * a `double` is `store_binary`, i.e. the raw 8-byte IEEE-754 pattern, and
    `fetch_double` is the same `memcpy`: the corpus feeds bit patterns, so the
    comparison is bit-exact for NaN, ±inf, `-0.0` and subnormals;
  * no CHECK: nothing aborts.

Criteria:

  (a) narration line by line over one fixed case: four `st` shapes (zeros,
      1/2/3, a NaN/inf/-NaN triple with point `-1`, and subnormal/-1/subnormal
      with `INT32_MAX`) and eight `p` shapes (the empty wire, the empty object, a
      point-only tail, 8/12/16-byte truncations, one trailing byte and the
      1/2/3 round-trip);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the object is exactly 28 bytes, `ok` iff `errpos == -1` with nothing
      left over, and the NaN/inf bit patterns survive verbatim (no
      canonicalisation).

Unmeasured (printed below): the object face (`mask_position` constructors,
`get_input_mask_coords`, `get_mask_position_object`, `operator==` and the
printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/sticker_mask_position_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/sticker_mask_position_probe.exe"
WORK = REPO / "work" / "sticker_mask_position"

ZERO28 = "00" * 28
NAN_BITS = "00000000000000ff"
INF_BITS = "000000000000f07f"
NEG_NAN_BITS = "000000000000f8ff"
SUB_BITS = "0100000000000000"
NEG_ONE_BITS = "000000000000f0bf"

WIRE = [
    "st 0 " + " ".join([ZERO28[:16], ZERO28[:16], ZERO28[:16]]),
    "st 1 000000000000f03f 0000000000000040 0000000000000840",
    f"st -1 {NAN_BITS} {INF_BITS} {NEG_NAN_BITS}",
    f"st 2147483647 {SUB_BITS} {NEG_ONE_BITS} {SUB_BITS}",
    f"p {ZERO28}",
    "p -",
    "p 00000000",
    "p 0000000000000000",
    "p 000000000000000000000000",
    "p 00000000000000000000000000000000",
    "p 01000000000000000000f03f00000000000000400000000000000840" + "00",
    "p 01000000000000000000f03f00000000000000400000000000000840",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, f"st len=28 bytes={ZERO28}"),
    (
        "wire",
        1,
        "st len=28 bytes=01000000000000000000f03f00000000000000400000000000000840",
    ),
    (
        "wire",
        2,
        "st len=28 bytes=ffffffff00000000000000ff000000000000f07f000000000000f8ff",
    ),
    (
        "wire",
        3,
        "st len=28 bytes=ffffff7f0100000000000000000000000000f0bf0100000000000000",
    ),
    ("wire", 4, f"p ok=1 errpos=-1 left=0 restore={ZERO28}"),
    ("wire", 5, f"p ok=0 errpos=0 left=0 restore={ZERO28}"),
    ("wire", 6, f"p ok=0 errpos=4 left=0 restore={ZERO28}"),
    ("wire", 7, f"p ok=0 errpos=4 left=0 restore={ZERO28}"),
    ("wire", 8, f"p ok=0 errpos=12 left=0 restore={ZERO28}"),
    ("wire", 9, f"p ok=0 errpos=12 left=0 restore={ZERO28}"),
    (
        "wire",
        10,
        "p ok=0 errpos=28 left=0 restore=01000000000000000000f03f00000000000000400000000000000840",
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 restore=01000000000000000000f03f00000000000000400000000000000840",
    ),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the mask_position/mask_coords constructors, get_input_mask_coords, "
    "get_mask_position_object, operator== and the printers need a live Td",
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

    # Prediction 1: int32 + three doubles is exactly 28 bytes.
    for index, row, text in rows():
        if len(text) != 56:
            print(f"CHECK FAIL wire[{index}]: object is not 28 bytes {row!r}")
            ok = False

    # Prediction 2: `ok` is exactly `errpos == -1` and `fetch_end` never leaves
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

    # Prediction 3: the NaN/±inf bit patterns survive verbatim (no
    # canonicalisation): row 2 stores exactly those three patterns.
    row = cpp_lines.get("wire", [None] * 3)[2]
    if row is None or field(row, "bytes")[8:] != NAN_BITS + INF_BITS + NEG_NAN_BITS:
        print(f"CHECK FAIL wire[2]: NaN/inf bits were rewritten {row!r}")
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
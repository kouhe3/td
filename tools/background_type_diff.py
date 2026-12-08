"""Judge `td::BackgroundType` (`td/telegram/BackgroundType.hpp`): C++ oracle vs Rust.

    uv run python tools/background_type_diff.py
    uv run python tools/background_type_diff.py --selftest

The oracle is `tools/fixtures/background_type_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair plus
`BackgroundFill::get_type()`:

  * seven flag bits in `STORE_FLAG` order; `is_blurred`/`is_moving` are copied
    and the other five are computed (`has_fill`, `has_intensity`,
    `is_gradient`, `is_freeform_gradient`, `has_theme_name`);
  * `BackgroundFill::get_type()` checks `third_color_ != -1` first (freeform),
    then `top_color_ == bottom_color_` (solid), else gradient — `fourth_color_`
    takes part in `==` only;
  * the payload is `type_` (`int32`, cast, never validated), four colors for a
    freeform fill (or `top_color_` and, for a gradient, `bottom_color_` +
    `rotation_angle_`), the optional `intensity_` and theme name;
  * `parse`'s solid branch copies `top_color_` into `bottom_color_`, and the
    computed bits mean a wire whose flags disagree with its colors re-stores
    differently: a gradient with equal colors collapses to solid (rotation
    lost), a freeform whose third color is `-1` collapses to solid/gradient.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (empty,
      solid with intensity, gradient, theme, freeform, `third = -1` with a
      stray fourth color, a solid with a rotation, an out-of-range type,
      intensity `-1`) and fourteen `p` shapes (round-trips, truncations at the
      flag word / type / theme / colors, the two collapse shapes, the stray
      high bit);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: `store`/`parse` have no `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — `st`'s `len` is half the hex length, `ok` is `1` exactly when
      `errpos` is `-1`, and every restore is at least the eight bytes of an
      empty object with a flag word inside the seven declared bits.

Unmeasured (printed below): the object face (the four constructors,
`get_background_fill`, the `td_api`/`telegram_api` getters and the printers)
needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/background_type_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/background_type_probe.exe"
WORK = REPO / "work" / "background_type"

WIRE = [
    "st 2 0 0 0 0 0 0 -1 -1 -",
    "st 2 1 0 45 5 5 0 -1 -1 -",
    "st 0 0 1 30 5 9 45 -1 -1 -",
    "st 1 1 1 0 5 9 90 -1 -1 7468756d62",
    "st 1 0 0 0 1 2 0 3 4 -",
    "st 1 0 0 0 1 2 0 -1 4 -",
    "st 1 0 0 0 5 5 45 -1 -1 -",
    "st 9 0 0 0 5 5 0 -1 -1 -",
    "st 1 0 0 -1 0 0 0 -1 -1 61",
    "p 0000000002000000",
    "p 20000000",
    "p 00",
    "p 01000000",
    "p 0100000002000000",
    "p 040000000200000005000000",
    "p 440000000000000005000000090000002d000000",
    "p 240000000000000005000000",
    "p 200000000200000001000000020000000300000004000000",
    "p 140000000200000005000000050000002d000000",
    "p 24000000020000000500000009000000ffffffff04000000",
    "p 24000000020000000500000005000000ffffffff00000000",
    "p 80000000",
    "p 400000000200000001610000",
]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=0000000002000000"),
    ("wire", 1, "st len=16 bytes=0d00000002000000050000002d000000"),
    ("wire", 2, "st len=24 bytes=1e0000000000000005000000090000002d0000001e000000"),
    ("wire", 3, "st len=28 bytes=570000000100000005000000090000005a000000057468756d620000"),
    ("wire", 4, "st len=24 bytes=240000000100000001000000020000000300000004000000"),
    ("wire", 5, "st len=20 bytes=1400000001000000010000000200000000000000"),
    ("wire", 6, "st len=12 bytes=040000000100000005000000"),
    ("wire", 8, "st len=16 bytes=4800000001000000ffffffff01610000"),
    ("wire", 12, "p ok=0 errpos=4 left=0 restore=0100000000000000"),
    ("wire", 13, "p ok=1 errpos=-1 left=0 restore=0100000002000000"),
    ("wire", 14, "p ok=1 errpos=-1 left=0 restore=040000000200000005000000"),
    ("wire", 18, "p ok=1 errpos=-1 left=0 restore=040000000200000005000000"),
    ("wire", 19, "p ok=1 errpos=-1 left=0 restore=1400000002000000050000000900000000000000"),
    ("wire", 20, "p ok=1 errpos=-1 left=0 restore=040000000200000005000000"),
    ("wire", 21, "p ok=0 errpos=4 left=0 restore=0000000000000000"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: the four constructors, get_background_fill, the td_api/telegram_api getters "
    "and the printers need a live Td",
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

    # Prediction 1: `st` is exactly `len` bytes, hex or not.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("st "):
            continue
        length = int(field(row, "len"))
        if len(field(row, "bytes")) != 2 * length:
            print(f"CHECK FAIL wire[{index}]: store length disagrees with the hex {row!r}")
            ok = False

    # Prediction 2: a parse succeeded exactly when `errpos` is -1.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False

    # Prediction 3: `store` always writes the flag word and the type, so a
    # restore is at least 8 bytes and its flags never exceed the seven bits.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        hex_field = "bytes" if row.startswith("st ") else "restore" if row.startswith("p") else None
        if hex_field is None:
            continue
        text = field(row, hex_field)
        if len(text) < 16:
            print(f"CHECK FAIL wire[{index}]: restore shorter than an empty object {row!r}")
            ok = False
            continue
        flags = int.from_bytes(bytes.fromhex(text[:8]), "little")
        if flags & ~0x7F:
            print(f"CHECK FAIL wire[{index}]: restore flags {flags:#x} carry an undeclared bit {row!r}")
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
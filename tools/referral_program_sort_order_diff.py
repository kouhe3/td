"""Judge `td/telegram/ReferralProgramSortOrder.cpp`: C++ oracle vs Rust.

    uv run python tools/referral_program_sort_order_diff.py
    uv run python tools/referral_program_sort_order_diff.py --selftest

The oracle is `tools/fixtures/referral_program_sort_order_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is
`enum class ReferralProgramSortOrder : int32 { Profitability, Date, Revenue }`
and the single function
`get_referral_program_sort_order(const object_ptr<AffiliateProgramSortOrder> &)`.

Criteria:

  (a) narration line by line: `rso 0..2` over the three td_api classes plus
      `rsonull`, each printing the enum value and the lane's own name table;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair: a forged `object_ptr<AffiliateProgramSortOrder>` that
      really holds a `td_api::stickerTypeMask` vtable (so `get_id()` returns
      -1765394796) hits the `default:` `UNREACHABLE`, through `--check forge`
      and through a script `rsoforge`;
  (d) `--selftest`: hand-computed cells pinning the three enum values, the
      three td_api class ids read out of `td/generate/auto/td/telegram/td_api.h`
      and `rsonull` being `Profitability`, plus two derived mutual predictions
      (the mapping is injective and ordered 0/1/2 with distinct names, and
      nullptr shares the Profitability row).

Not covered: nothing in the file is clock- or thread-dependent; the only
unreproducible output of the face is the abort itself (stderr text), which the
check cases compare by exit status and pre-abort stdout only.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/referral_program_sort_order_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/referral_program_sort_order_probe.exe"
WORK = REPO / "work" / "referral_program_sort_order"

CLASS_NAMES = (
    "affiliateProgramSortOrderProfitability",
    "affiliateProgramSortOrderCreationDate",
    "affiliateProgramSortOrderRevenue",
)

CASES = [
    # The three td_api classes: Profitability -> 0, CreationDate -> 1,
    # Revenue -> 2.
    ("classes", ["rso 0", "rso 1", "rso 2"]),
    # The nullptr arm.
    ("null", ["rsonull"]),
    # Comments and blank/whitespace-only lines must be skipped without
    # disturbing the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "rso 1", "", "rso 2"]),
]

CHECK_CASES = ["forge"]

# Hand-computed cells. `row` pins an emitted line; `id` pins a class id from
# td/generate/auto/td/telegram/td_api.h (read out of the header, not the probe).
SELFTEST_CELLS = [
    ("row", "classes", 0, "rso n=0 enum=0 name=Profitability"),
    ("row", "classes", 1, "rso n=1 enum=1 name=Date"),
    ("row", "classes", 2, "rso n=2 enum=2 name=Revenue"),
    ("row", "null", 0, "rsonull enum=0 name=Profitability"),
    ("row", "skips", 0, "rso n=1 enum=1 name=Date"),
    ("row", "skips", 1, "rso n=2 enum=2 name=Revenue"),
    ("id", "affiliateProgramSortOrderProfitability", "-1963282585"),
    ("id", "affiliateProgramSortOrderCreationDate", "-1558628083"),
    ("id", "affiliateProgramSortOrderRevenue", "1923269304"),
]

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


def check_script_forge(args, env, scripts_dir: Path) -> bool:
    """`rsoforge` inside a script: the same UNREACHABLE, same flushed prefix."""
    script = scripts_dir / "forge_script.txt"
    script.write_text(script_text(["rsoforge"]))
    cpp_rc, cpp_out, _ = run(Path(args.cpp), script, env)
    rs_rc, rs_out, _ = run(Path(args.rs), script, env)
    if cpp_rc == 0 or rs_rc == 0:
        print(f"DIFF script forge: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
        return False
    if cpp_out != rs_out:
        print(f"DIFF script forge stdout: oracle={cpp_out!r} rust={rs_out!r}")
        return False
    print(f"  check script forge: both aborted (oracle rc={cpp_rc} rust rc={rs_rc})")
    return True


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def class_ids_from_td_api() -> dict[str, str]:
    """The three `static const std::int32_t ID` values from the generated header."""
    text = (REPO / "td/generate/auto/td/telegram/td_api.h").read_text(encoding="utf-8", errors="replace")
    ids: dict[str, str] = {}
    for name in CLASS_NAMES:
        match = re.search(
            r"class\s+" + name + r"\s+final\s*:\s*public\s+AffiliateProgramSortOrder\s*\{.*?"
            r"static const std::int32_t ID = (-?\d+);",
            text,
            re.S,
        )
        if match is not None:
            ids[name] = match.group(1)
    return ids


def selftest(cpp_lines: dict[str, list[str]], td_api_ids: dict[str, str]) -> bool:
    ok = True
    for entry in SELFTEST_CELLS:
        if entry[0] == "row":
            _, name, index, expected = entry
            lines = cpp_lines.get(name)
            if lines is None or index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            if lines[index] != expected:
                print(f"CHECK FAIL {name}[{index}]: oracle={lines[index]!r} expected={expected!r}")
                ok = False
        else:
            _, class_name, expected = entry
            actual = td_api_ids.get(class_name)
            if actual != expected:
                print(f"CHECK FAIL id {class_name}: header={actual!r} expected={expected!r}")
                ok = False

    expected_rows = {"classes": 3, "null": 1, "skips": 2}
    for name, count in expected_rows.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # Derived 1: the three class rows are injective and ordered 0/1/2 with the
    # lane's names, and the skip case really re-runs `rso 1` / `rso 2`.
    classes = cpp_lines.get("classes", [])
    skips = cpp_lines.get("skips", [])
    if len(classes) == 3:
        enums = [field(line, "enum") for line in classes]
        names = [field(line, "name") for line in classes]
        if enums != ["0", "1", "2"] or len(set(enums)) != 3:
            print(f"CHECK FAIL injective: classes enums={enums}")
            ok = False
        if names != ["Profitability", "Date", "Revenue"] or len(set(names)) != 3:
            print(f"CHECK FAIL injective: classes names={names}")
            ok = False
        if len(skips) == 2 and (skips[0] != classes[1] or skips[1] != classes[2]):
            print(f"CHECK FAIL skips: {skips!r} vs classes={classes!r}")
            ok = False

    # Derived 2: nullptr is the Profitability row, value 0.
    nulls = cpp_lines.get("null", [])
    if len(nulls) == 1:
        if field(nulls[0], "enum") != "0" or field(nulls[0], "name") != "Profitability":
            print(f"CHECK FAIL nullptr: {nulls[0]!r}")
            ok = False
        if len(classes) == 3 and field(nulls[0], "enum") != field(classes[0], "enum"):
            print(f"CHECK FAIL nullptr: {nulls[0]!r} vs {classes[0]!r}")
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
    if not check_script_forge(args, env, scripts_dir):
        return 1
    if args.selftest and not selftest(cpp_lines, class_ids_from_td_api()):
        return 1

    elapsed = time.time() - started
    print(
        f"PASS cases={len(CASES)} checks={len(CHECK_CASES) + 1} lines={total_lines} "
        f"elapsed={elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
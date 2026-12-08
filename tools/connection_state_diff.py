"""Judge `td/telegram/ConnectionState.cpp`: C++ oracle vs Rust.

    uv run python tools/connection_state_diff.py
    uv run python tools/connection_state_diff.py --selftest

The oracle is `tools/fixtures/connection_state_probe.cpp` over `libtdcore.a` (no
`Td`, no actor, no clock). The face is `enum class ConnectionState : int32
{ WaitingForNetwork, ConnectingToProxy, Connecting, Updating, Ready, Empty }`
with the file-static `get_connection_state_object` switch and its only exported
caller, `get_update_connection_state_object`.

Criteria:

  (a) narration line by line: the five legal states through the wrapper
      (`update` = the updateConnectionState class id, `state` = the inner
      td_api ConnectionState class id) and the six enum ordinals 0..5 through
      the probe's own name table;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) two abort pairs: `static_cast<ConnectionState>(5)` reaches the `Empty`
      arm's `UNREACHABLE`, `(6)` falls to `default:`'s `LOG(FATAL)`. Both are
      compared by exit status and pre-abort stdout only;
  (d) `--selftest`: hand-computed cells pinning the five inner class ids, the
      update class id and the six enum ordinals, plus derived mutual
      predictions (the wrapper is an identity pass-through, so all five rows
      carry one and the same `update` id; the five inner ids are pairwise
      distinct, so no two states collapse onto one arm).

Not covered: nothing in the file is clock- or thread-dependent; the only
unreproducible output of the face is the abort itself (stderr text), i.e. C++'s
`LOG(FATAL) << "State = N"` vs the Rust panic message.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/connection_state_probe.exe"
DEFAULT_RS = (
    REPO / "rust/target/x86_64-pc-windows-gnu/release/connection_state_probe.exe"
)
WORK = REPO / "work" / "connection_state"

CASES = [
    # The five legal states through get_update_connection_state_object.
    ("states", [f"st {value}" for value in range(5)]),
    # The six enum ordinals 0..5 (WaitingForNetwork .. Empty).
    ("names", [f"name {value}" for value in range(6)]),
    # Comments and blank/whitespace-only lines must be skipped without
    # disturbing the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "st 4", "", "name 5"]),
]

CHECK_CASES = [
    "st_empty",
    "st_oor",
]

# Hand-computed cells: (case, 0-based line index, expected text). The `states`
# cells pin `td/generate/auto/td/telegram/td_api.h`'s updateConnectionState::ID
# plus the five connectionState*::ID values, `names` the enum declaration order
# (`Empty` is the sixth enumerator, value 5).
SELFTEST_CELLS = [
    ("states", 0, "st n=0 update=1469292078 state=1695405912"),
    ("states", 1, "st n=1 update=1469292078 state=-93187239"),
    ("states", 2, "st n=2 update=1469292078 state=-1298400670"),
    ("states", 3, "st n=3 update=1469292078 state=-188104009"),
    ("states", 4, "st n=4 update=1469292078 state=48608492"),
    ("names", 0, "name n=0 text=WaitingForNetwork"),
    ("names", 1, "name n=1 text=ConnectingToProxy"),
    ("names", 2, "name n=2 text=Connecting"),
    ("names", 3, "name n=3 text=Updating"),
    ("names", 4, "name n=4 text=Ready"),
    ("names", 5, "name n=5 text=Empty"),
    ("skips", 0, "st n=4 update=1469292078 state=48608492"),
    ("skips", 1, "name n=5 text=Empty"),
]

# Two derived mutual predictions: one shared `update` id (identity pass-through)
# and five pairwise-distinct `state` ids (no collapsed arm).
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

    expected_rows = {"states": 5, "names": 6, "skips": 2}
    for name, count in expected_rows.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # The wrapper is an identity pass-through: one `update` id on all five rows,
    # and it is the updateConnectionState class id.
    states = cpp_lines.get("states", [])
    if len(states) == 5:
        update_ids = {field(row, "update") for row in states}
        if len(update_ids) != 1:
            print(f"CHECK FAIL update id: rows disagree {sorted(update_ids)}")
            ok = False
        elif next(iter(update_ids)) != "1469292078":
            print(f"CHECK FAIL update id: {states[0]!r} is not updateConnectionState")
            ok = False
        # Five distinct arms: no two states may share an inner class id.
        state_ids = [field(row, "state") for row in states]
        if len(set(state_ids)) != 5:
            print(f"CHECK FAIL state ids: not pairwise distinct {state_ids}")
            ok = False
        for index, row in enumerate(states):
            if field(row, "n") != str(index):
                print(f"CHECK FAIL states[{index}]: n={field(row, 'n')}")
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
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td/telegram/DialogAdministrator.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/dialog_administrator_diff.py
    uv run python tools/dialog_administrator_diff.py --selftest

The oracle is `tools/fixtures/dialog_administrator_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock, no network). The face is the
36-line `DialogAdministrator.cpp`: the
`DialogAdministrator(UserId, const DialogParticipantStatus &)` constructor
(`CHECK(status.is_administrator())` then copy `user_id_`, `rank_`,
`is_creator_`, `can_be_edited_`) and `operator<<`.

Criteria:

  (a) narration line by line: creator x admin statuses over ranks
      {empty, `boss`, non-ASCII} x `<editable>` 0/1 -- twelve rows reading the
      four copied fields back through the getters (`user=`, `rank=` as hex,
      `creator=`, `edited=`) plus the exact `operator<<` text (`print=`), then
      the `UserId` boundary (1 and MAX_USER_ID = 1099511627775);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair: `--check nonadmin` builds a `Member` status, so the
      constructor's `CHECK(status.is_administrator())` fires (both sides must
      exit non-zero after the same flushed `before` line);
  (d) `--selftest`: twelve hand-typed cells pinning the copied fields, the
      rank bytes (empty / ASCII / UTF-8) and the print format verbatim, plus
      eight derived mutual predictions (creator rows ignore `<editable>`;
      admin rows mirror it; `is_owner` in `print=` equals `creator=` on every
      row; the boundary users are exactly 1 and MAX_USER_ID).

UNMEASURED (and why): the pre-registered `--check baduser` arm. The
constructor never touches `user_id_.is_valid()`; `CHECK(user_id_.is_valid())`
lives only in `get_chat_administrator_object`, so no `UserId` value can abort
this constructor. Instead the `bad_user_ids` case narrates `UserId(0)` and
`MAX_USER_ID + 1` through the constructor (both exit 0, both print verbatim) --
that is the measured evidence for dropping the arm, not a faked abort.

BLOCKED: `DialogAdministrator::get_chat_administrator_object(const UserManager *)`
needs a live `UserManager` (`CHECK(user_manager != nullptr)` and
`user_manager->get_user_id_object(...)`), which no probe here can build; it is
not measured anywhere in this lane.

Not covered otherwise: nothing in the file is clock- or thread-dependent, and
the only unreproducible output is the abort's own stderr text, which the check
case compares by exit status and pre-abort stdout only.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/dialog_administrator_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/dialog_administrator_probe.exe"
WORK = REPO / "work" / "dialog_administrator"

MAX_USER_ID = (1 << 40) - 1

# rank tokens: `-` is the empty string, the other two are hex bytes
# ("boss", "Bosé" in UTF-8).
RANKS = ["-", "626f7373", "426f73c3a9"]

CASES = [
    # creator x {empty, boss, non-ASCII} x editable 0/1. `<editable>` cannot
    # reach a creator status, so both editable rows of a rank must agree.
    ("creator_ranks", [f"adm 42 creator {rank} {editable}" for rank in RANKS for editable in (0, 1)]),
    # admin x the same cross: here `<editable>` is the status's can_be_edited.
    ("admin_ranks", [f"adm 42 admin {rank} {editable}" for rank in RANKS for editable in (0, 1)]),
    # UserId boundary: the smallest valid id and MAX_USER_ID.
    (
        "user_id_bounds",
        [
            "adm 1 admin - 0",
            "adm 1 creator 626f7373 1",
            f"adm {MAX_USER_ID} admin - 0",
            f"adm {MAX_USER_ID} creator 626f7373 1",
        ],
    ),
    # The unmeasured arm's evidence: invalid Users go straight through.
    ("bad_user_ids", ["adm 0 creator - 0", f"adm {MAX_USER_ID + 1} creator - 0"]),
    # Comments and blank/whitespace-only lines must be skipped without
    # disturbing the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "adm 7 admin 626f7373 1", "", "adm 7 creator - 0"]),
]

CHECK_CASES = [
    "nonadmin",
]

# Hand-typed cells: (case, 0-based line index, expected line). Computed from
# the C++ source (the four copies, `UserId`'s "user <id>", StringBuilder's
# true/false bools and the exact `operator<<` separators), not from a run.
SELFTEST_CELLS = [
    (
        "creator_ranks",
        0,
        "adm user=42 rank= creator=1 edited=0 "
        "print=ChatAdministrator[user 42, title = , is_owner = true, can_be_edited = false]",
    ),
    (
        "creator_ranks",
        2,
        "adm user=42 rank=626f7373 creator=1 edited=0 "
        "print=ChatAdministrator[user 42, title = boss, is_owner = true, can_be_edited = false]",
    ),
    # `<editable>` is dead on the creator arm: row 3 asked for 1 and got 0.
    (
        "creator_ranks",
        3,
        "adm user=42 rank=626f7373 creator=1 edited=0 "
        "print=ChatAdministrator[user 42, title = boss, is_owner = true, can_be_edited = false]",
    ),
    (
        "creator_ranks",
        4,
        "adm user=42 rank=426f73c3a9 creator=1 edited=0 "
        "print=ChatAdministrator[user 42, title = Bosé, is_owner = true, can_be_edited = false]",
    ),
    (
        "admin_ranks",
        0,
        "adm user=42 rank= creator=0 edited=0 "
        "print=ChatAdministrator[user 42, title = , is_owner = false, can_be_edited = false]",
    ),
    (
        "admin_ranks",
        2,
        "adm user=42 rank=626f7373 creator=0 edited=0 "
        "print=ChatAdministrator[user 42, title = boss, is_owner = false, can_be_edited = false]",
    ),
    (
        "admin_ranks",
        3,
        "adm user=42 rank=626f7373 creator=0 edited=1 "
        "print=ChatAdministrator[user 42, title = boss, is_owner = false, can_be_edited = true]",
    ),
    (
        "admin_ranks",
        5,
        "adm user=42 rank=426f73c3a9 creator=0 edited=1 "
        "print=ChatAdministrator[user 42, title = Bosé, is_owner = false, can_be_edited = true]",
    ),
    (
        "user_id_bounds",
        0,
        "adm user=1 rank= creator=0 edited=0 "
        "print=ChatAdministrator[user 1, title = , is_owner = false, can_be_edited = false]",
    ),
    (
        "user_id_bounds",
        3,
        "adm user=1099511627775 rank=626f7373 creator=1 edited=0 "
        "print=ChatAdministrator[user 1099511627775, title = boss, is_owner = true, can_be_edited = false]",
    ),
    (
        "bad_user_ids",
        0,
        "adm user=0 rank= creator=1 edited=0 "
        "print=ChatAdministrator[user 0, title = , is_owner = true, can_be_edited = false]",
    ),
    (
        "skips",
        1,
        "adm user=7 rank= creator=1 edited=0 "
        "print=ChatAdministrator[user 7, title = , is_owner = true, can_be_edited = false]",
    ),
]

DERIVED_CELLS = 8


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
    """The whitespace-delimited `<key>=<value>` token of a narration line."""
    token = " " + key + "="
    start = line.index(token) + len(token)
    end = start
    while end < len(line) and line[end] != " ":
        end += 1
    return line[start:end]


def print_text(line: str) -> str:
    """Everything after `print=`, spaces included."""
    return line.split(" print=", 1)[1]


def rank_text(line: str) -> str:
    """The `title = <rank>` payload inside the operator<< text."""
    text = print_text(line)
    prefix = "ChatAdministrator[user "
    inner = text[len(prefix) : -1]
    return inner.split(", title = ", 1)[1].split(", is_owner = ", 1)[0]


def rank_text_of(rank_hex: str) -> str:
    return "" if rank_hex == "-" else bytes.fromhex(rank_hex).decode()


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

    expected_rows = {"creator_ranks": 6, "admin_ranks": 6, "user_id_bounds": 4, "bad_user_ids": 2, "skips": 2}
    for name, count in expected_rows.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # Derived 1..3: on the creator arm the `<editable>` token changes nothing,
    # so the 0/1 rows of one rank are field-for-field and text-for-text equal.
    creators = cpp_lines.get("creator_ranks", [])
    if len(creators) == 6:
        for index, rank in enumerate(RANKS):
            low, high = creators[2 * index], creators[2 * index + 1]
            if low != high:
                print(f"CHECK FAIL creator editable-invariance {rank}: {low!r} vs {high!r}")
                ok = False

    # Derived 4..6: on the admin arm it is exactly the can_be_edited copy.
    admins = cpp_lines.get("admin_ranks", [])
    if len(admins) == 6:
        for index, rank in enumerate(RANKS):
            low, high = admins[2 * index], admins[2 * index + 1]
            if (field(low, "edited"), field(high, "edited")) != ("0", "1"):
                print(f"CHECK FAIL admin editable-copy {rank}: {low!r} vs {high!r}")
                ok = False
            for line in (low, high):
                if rank_text(line) != rank_text_of(rank) or field(line, "rank") != (
                    "" if rank == "-" else rank
                ):
                    print(f"CHECK FAIL admin rank copy {rank}: {line!r}")
                    ok = False

    # Derived 7: `print=`'s is_owner always restates `creator=` of the same row.
    for name in ("creator_ranks", "admin_ranks", "user_id_bounds", "bad_user_ids"):
        for line in cpp_lines.get(name, []):
            creator_field = field(line, "creator") == "1"
            if creator_field:
                if ", is_owner = true, " not in print_text(line):
                    print(f"CHECK FAIL is_owner flag on {name}: {line!r}")
                    ok = False
            elif ", is_owner = false, " not in print_text(line):
                print(f"CHECK FAIL is_owner flag on {name}: {line!r}")
                ok = False

    # Derived 8: the boundary case really sits at 1 and MAX_USER_ID, and the
    # invalid ids are the two neighbours.
    bounds = cpp_lines.get("user_id_bounds", [])
    bad = cpp_lines.get("bad_user_ids", [])
    if len(bounds) == 4 and len(bad) == 2:
        if (field(bounds[0], "user"), field(bounds[2], "user")) != ("1", str(MAX_USER_ID)):
            print(f"CHECK FAIL user boundary: {bounds[0]!r} {bounds[2]!r}")
            ok = False
        if (field(bad[0], "user"), field(bad[1], "user")) != ("0", str(MAX_USER_ID + 1)):
            print(f"CHECK FAIL bad user ids: {bad[0]!r} {bad[1]!r}")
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

    print(
        "unmeasured check baduser: the constructor never calls user_id_.is_valid() "
        f"(UserId(0) and MAX_USER_ID+1 both narrate, exit 0: case bad_user_ids)"
    )
    print("blocked get_chat_administrator_object: needs a live UserManager (see module docstring)")

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td/telegram/ToDoCompletion.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/todo_completion_diff.py
    uv run python tools/todo_completion_diff.py --selftest

The oracle is `tools/fixtures/todo_completion_probe.cpp` over `libtdcore.a`
(no `Td`, no actor, no clock, no network). The face is the 32-line
`ToDoCompletion.cpp`:

  * the constructor `CHECK(completion != nullptr)` then copies `id_`,
    `completed_by_dialog_id_ = DialogId(completion->completed_by_)` and `date_`;
  * `is_valid()` is `completed_by_dialog_id_.is_valid() && date_ > 0` -- BOTH
    halves, so `date = 0` and `date = -1` are invalid;
  * `operator==` compares the three fields and `operator!=` is exactly its
    negation;
  * `add_dependencies` -> `Dependencies::add_message_sender_dependencies`:
    a User dialog inserts a `UserId` into the private `user_ids` set, anything
    else goes through `add_dialog_and_dependencies` into `dialog_ids`, the one
    set with a public getter (`get_dialog_ids()`).

Criteria (F365/F366):

  (a) narration line by line: `tdc` over the three peer kinds x `date` in
      {-1, 0, 1} (nine rows; `valid=` follows `date > 0` strictly), `cmp` over
      four pairs separating each field (equal only in id, only in date,
      identical, same id+date with a different dialog), and `deps` for all
      three kinds printing `get_dialog_ids()` SORTED (`-` when empty), so the
      `FlatHashSet` iteration order never leaks into the corpus;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair: `--check null` passes a null
      `object_ptr<todoCompletion>`, so the constructor's
      `CHECK(completion != nullptr)` fires (both sides must exit non-zero after
      the same flushed `before` line);
  (d) `--selftest`: hand-typed cells pinning every narration row -- the
      `date = -1` / `date = 0` invalid rows, the `user id`, `-chat_id` and
      `-1000000000000 - channel_id` dialog ids, the four `cmp` outcomes and the
      three `deps` shapes -- plus three derived predictions (`valid` ==
      `date > 0` with a fixed dialog per kind, `!=` the negation of `==` with
      exactly one equal pair, and `deps n`/`ids` agreement with ascending
      order).

UNMEASURED (and why), printed by this instrument on every run including
`--selftest`:

    unmeasured deps user: user ids land in the private user_ids set, no public getter

The User arm of `add_message_sender_dependencies` inserts a `UserId` into
`Dependencies::user_ids`, which has no getter at all; the measured half of that
row is `dialog_ids` staying empty (`deps n=0 ids=-`). The hidden `UserId` is
never faked into a dialog id.

Not covered otherwise: `DialogId`'s peer->dialog mapping and `Dependencies`'
own bookkeeping are inputs to this lane, not judged by it (`deps` reads only the
public `get_dialog_ids()`); nothing in the face is clock- or thread-dependent,
and the only unreproducible output is the abort's own stderr text, which the
check case compares by exit status and pre-abort stdout only.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/todo_completion_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/todo_completion_probe.exe"
WORK = REPO / "work" / "todo_completion"

USER_ID = 42
CHAT_ID = 7
CHANNEL_ID = 5
USER_DIALOG = USER_ID
CHAT_DIALOG = -CHAT_ID
CHANNEL_DIALOG = -1000000000000 - CHANNEL_ID

DATES = [-1, 0, 1]

CASES = [
    # `date` strictness on each peer kind: -1 and 0 are invalid, 1 is valid.
    ("dates_user", [f"tdc 100 user {USER_ID} {date}" for date in DATES]),
    # A chat dialog id is `-chat_id`.
    ("dates_chat", [f"tdc 200 chat {CHAT_ID} {date}" for date in DATES]),
    # A channel dialog id is `ZERO_CHANNEL_ID - channel_id`.
    ("dates_channel", [f"tdc 300 channel {CHANNEL_ID} {date}" for date in DATES]),
    # `==` separable per field; the third pair is identical.
    (
        "cmp_pairs",
        [
            f"cmp 5 user {USER_ID} 100 5 chat {CHAT_ID} 200",  # equal only in id
            f"cmp 5 user {USER_ID} 100 9 user 43 100",  # equal only in date
            f"cmp 5 user {USER_ID} 100 5 user {USER_ID} 100",  # identical
            f"cmp 5 user {USER_ID} 100 5 chat {CHAT_ID} 100",  # same id+date, other dialog
        ],
    ),
    # The three dependency faces: User leaves `dialog_ids` empty, chat/channel
    # add their dialog id.
    ("deps_kinds", [f"deps user {USER_ID}", f"deps chat {CHAT_ID}", f"deps channel {CHANNEL_ID}"]),
    # Comments and blank/whitespace-only lines are skipped without disturbing
    # the command around them.
    ("skips", ["# comment", "", "   # indented comment", "tdc 7 chat 9 1", "", "   "]),
]

CHECK_CASES = ["null"]

# Hand-typed cells: (case, 0-based line index, expected line). Computed from the
# C++ source (`DialogId::get_peer_id`'s three Peer arms, `date_ > 0`, the
# three-field `==`, and `add_message_sender_dependencies`' User split), not from
# a run.
SELFTEST_CELLS = [
    ("dates_user", 0, f"tdc id=100 dialog={USER_DIALOG} valid=0 date=-1"),
    ("dates_user", 1, f"tdc id=100 dialog={USER_DIALOG} valid=0 date=0"),
    ("dates_user", 2, f"tdc id=100 dialog={USER_DIALOG} valid=1 date=1"),
    ("dates_chat", 0, f"tdc id=200 dialog={CHAT_DIALOG} valid=0 date=-1"),
    ("dates_chat", 1, f"tdc id=200 dialog={CHAT_DIALOG} valid=0 date=0"),
    ("dates_chat", 2, f"tdc id=200 dialog={CHAT_DIALOG} valid=1 date=1"),
    ("dates_channel", 0, f"tdc id=300 dialog={CHANNEL_DIALOG} valid=0 date=-1"),
    ("dates_channel", 1, f"tdc id=300 dialog={CHANNEL_DIALOG} valid=0 date=0"),
    ("dates_channel", 2, f"tdc id=300 dialog={CHANNEL_DIALOG} valid=1 date=1"),
    ("cmp_pairs", 0, "cmp eq=0 ne=1"),
    ("cmp_pairs", 1, "cmp eq=0 ne=1"),
    ("cmp_pairs", 2, "cmp eq=1 ne=0"),
    ("cmp_pairs", 3, "cmp eq=0 ne=1"),
    ("deps_kinds", 0, "deps n=0 ids=-"),
    ("deps_kinds", 1, f"deps n=1 ids={CHAT_DIALOG}"),
    ("deps_kinds", 2, f"deps n=1 ids={CHANNEL_DIALOG}"),
    ("skips", 0, "tdc id=7 dialog=-9 valid=1 date=1"),
]

# Derived mutual predictions over whole cases, not single cells:
#   * on every `tdc` row `valid` is `date > 0`, and the dialog id does not move
#     with `date` (one dialog per kind);
#   * on every `cmp` row `ne` is the negation of `eq`, and the identical pair is
#     the only equal one;
#   * on every `deps` row `n` matches the printed list and the list is strictly
#     ascending.
DERIVED_CELLS = 3

EXPECTED_ROWS = {
    "dates_user": 3,
    "dates_chat": 3,
    "dates_channel": 3,
    "cmp_pairs": 4,
    "deps_kinds": 3,
    "skips": 1,
}

DIALOGS_BY_KIND = {"dates_user": USER_DIALOG, "dates_chat": CHAT_DIALOG, "dates_channel": CHANNEL_DIALOG}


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
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def derived_valid_follows_date(cpp_lines: dict[str, list[str]]) -> bool:
    ok = True
    for name, dialog in DIALOGS_BY_KIND.items():
        for index, row in enumerate(cpp_lines.get(name, [])):
            date = int(field(row, "date"))
            expected_valid = "1" if date > 0 else "0"
            if field(row, "valid") != expected_valid:
                print(f"CHECK FAIL {name}[{index}]: valid does not follow date > 0: {row!r}")
                ok = False
            if field(row, "dialog") != str(dialog):
                print(f"CHECK FAIL {name}[{index}]: the dialog id moved with date: {row!r}")
                ok = False
    return ok


def derived_eq_is_three_fields(cpp_lines: dict[str, list[str]]) -> bool:
    ok = True
    rows = cpp_lines.get("cmp_pairs", [])
    equal_rows = []
    for index, row in enumerate(rows):
        eq = field(row, "eq")
        ne = field(row, "ne")
        if ne != str(1 - int(eq)):
            print(f"CHECK FAIL cmp_pairs[{index}]: ne is not the negation of eq: {row!r}")
            ok = False
        if eq == "1":
            equal_rows.append(index)
    if equal_rows != [2]:
        print(f"CHECK FAIL cmp_pairs: the identical pair is not the only equal one: {equal_rows}")
        ok = False
    return ok


def derived_deps_shape(cpp_lines: dict[str, list[str]]) -> bool:
    ok = True
    rows = cpp_lines.get("deps_kinds", [])
    for index, row in enumerate(rows):
        ids_text = field(row, "ids")
        ids = [] if ids_text == "-" else [int(part) for part in ids_text.split(",")]
        if field(row, "n") != str(len(ids)):
            print(f"CHECK FAIL deps_kinds[{index}]: n disagrees with ids: {row!r}")
            ok = False
        if ids != sorted(ids) or len(set(ids)) != len(ids):
            print(f"CHECK FAIL deps_kinds[{index}]: ids are not strictly ascending: {row!r}")
            ok = False
    if rows and rows[0] != "deps n=0 ids=-":
        print(f"CHECK FAIL deps_kinds[0]: the user row is not empty: {rows[0]!r}")
        ok = False
    return ok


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

    ok = derived_valid_follows_date(cpp_lines) and ok
    ok = derived_eq_is_three_fields(cpp_lines) and ok
    ok = derived_deps_shape(cpp_lines) and ok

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

    print("unmeasured deps user: user ids land in the private user_ids set, no public getter")

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
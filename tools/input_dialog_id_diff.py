"""Judge `td/telegram/InputDialogId.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/input_dialog_id_diff.py
    uv run python tools/input_dialog_id_diff.py --selftest

The oracle is `tools/fixtures/input_dialog_id_probe.cpp` over `libtdcore.a`
(no `Td`, no actor, no clock; the wire `InputPeer` objects are built by the
probe from a compact spec). The whole .cpp is judged:

  * the constructor accepts `inputPeerUser` / `inputPeerChat` /
    `inputPeerChannel` with a valid id (user `(0, 2^40-1]`, chat
    `(0, 999999999999]`, channel `(0, 997852516351]` or
    `[1002147483649, 3000000000000)`), storing the access hash for user and
    channel but not for chat; empty, self and invalid ids leave the default
    invalid value;
  * `get_input_peer()` returns the three wire classes back and `nullptr` for a
    secret chat or an invalid dialog;
  * `get_input_dialog_ids` skips invalid peers, keeps the FIRST peer per dialog
    id (hash included), honours a pre-filled `added` set, keeps input order;
  * `get_input_peers` aborts on a null peer; `get_input_dialog_peers` skips
    nulls and wraps the rest in `inputDialogPeer` (class id -55902537);
  * `are_equivalent` skips secret chats on BOTH sides at each step, compares
    the remaining dialog ids pairwise and requires both sides to end together,
    so secret chats anywhere (including trailing) are ignored and the access
    hash never matters;
  * `contains` is any-member equality;
  * `remove` drops EVERY match via `td::remove_if`, keeps the order of the rest
    and returns whether anything was removed.

Criteria:

  (a) narration line by line over nine fixed cases (id boundaries for all three
      dialog types, the secret/None arms, dedup/first-wins/added-set in `list`,
      the two peer projections, eleven `are_equivalent` shapes and the
      contains/remove predicates);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) four abort pairs (`--check`): a null peer in the constructor, a null peer
      in `get_input_dialog_ids`, and `get_input_peers` over a secret-chat or a
      default invalid element;
  (d) `--selftest`: hand-computed cells, plus three derived mutual predictions
      over every row -- `valid` equals `type != None`; `contains` equals "some
      member's dialog raw id equals the target's"; `remove` leaves exactly the
      non-matching entries in order and its flag is "something was dropped".

Unmeasured (printed below): the `LOG(ERROR)` stderr text for rejected peers and
the `store`/`parse` TL round trips.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/input_dialog_id_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/input_dialog_id_probe.exe"
WORK = REPO / "work" / "input_dialog_id"

MAX_USER_ID = (1 << 40) - 1
MAX_CHAT_ID = 999999999999
MAX_CHANNEL_ID = 1000000000000 - (1 << 31)
MIN_MONOFORUM_CHANNEL_ID = 1000000000000 + (1 << 31) + 1
MAX_MONOFORUM_CHANNEL_ID = 3000000000000

CASES = [
    (
        "mk",
        [
            # The three valid wire classes, then the secret-dialog-only arm.
            "mk u1:7",
            "mk c5",
            "mk h3:9",
            "mk s4",
            # Empty, self and a default value: no wire peer to store.
            "mk e",
            "mk f",
            "mk -",
            # User id boundary: 0 and 2^40 are invalid, 2^40-1 is valid.
            "mk u0:0",
            f"mk u{MAX_USER_ID}:5",
            f"mk u{MAX_USER_ID + 1}:5",
            # Chat id boundary: 999999999999 valid, 10^12 invalid.
            f"mk c{MAX_CHAT_ID}",
            f"mk c{MAX_CHAT_ID + 1}",
            # Channel id: the regular range ends at MAX_CHANNEL_ID-1.
            f"mk h{MAX_CHANNEL_ID - 1}:2",
            f"mk h{MAX_CHANNEL_ID}:2",
            # The gap up to the monoforum range is invalid.
            "mk h1000000000000:1",
            f"mk h{MIN_MONOFORUM_CHANNEL_ID - 1}:1",
            # The monoforum range is [MIN, MAX); both ends and the last valid.
            f"mk h{MIN_MONOFORUM_CHANNEL_ID}:3",
            f"mk h{MAX_MONOFORUM_CHANNEL_ID - 1}:3",
            f"mk h{MAX_MONOFORUM_CHANNEL_ID}:3",
            # Zero and negative channel ids are invalid.
            "mk h0:1",
            "mk h-5:1",
            # The access hash is stored as given, zero included.
            "mk u1:0",
        ],
    ),
    (
        "peer",
        ["peer u1:7", "peer c5", "peer h3:9", "peer s4", "peer -"],
    ),
    (
        "list",
        [
            # Duplicate user: the first (hash 7) wins; empty/self are skipped.
            "list u1:7,u1:9,c5,e,f",
            # The same with an explicit empty added set.
            "list u1:7,u1:9,c5 none",
            # A pre-filled added set blocks the user, leaving the chat.
            "list u1:7,c5 u1:0",
            # Duplicate chats collapse to one.
            "list c5,c5",
            # Only invalid peers: empty list.
            "list e,f,u0:0,c0",
            # Both boundary-valid ids survive.
            f"list u{MAX_USER_ID}:4,c{MAX_CHAT_ID}",
            "list none",
            # An added set with both ids blocks everything.
            "list u1:7 u1:0,c5",
        ],
    ),
    (
        "peers",
        ["peers u1:7,c5,h3:9", "peers none"],
    ),
    (
        "dpeers",
        [
            # Secret and invalid elements are silently skipped.
            "dpeers u1:7,s4,c5,-",
            "dpeers s4,-",
            "dpeers none",
        ],
    ),
    (
        "equiv",
        [
            # The access hash never matters.
            "equiv u1:7,c5 ;; u1:9,c5",
            # Order matters.
            "equiv u1:7,c5 ;; c5,u1:7",
            # A leading secret chat is skipped on the left.
            "equiv s1,u1:7 ;; u1:7",
            # A trailing secret chat is skipped on the right.
            "equiv u1:7 ;; u1:7,s3",
            # Different secret-chat ids are still equivalent.
            "equiv s1,u1:7 ;; s2,u1:7",
            # A secret chat in the middle of one side is skipped.
            "equiv u1:7,s1,c5 ;; u1:7,c5",
            # A missing element after skipping is not equivalent.
            "equiv u1:7,c5 ;; u1:7",
            # Two empty vectors are equivalent; all-secret is equivalent to empty.
            "equiv none ;; none",
            "equiv none ;; s1",
            # Different users are not equivalent.
            "equiv u1:7 ;; u2:7",
            # Invalid default values compare by their raw id (both 0).
            "equiv - ;; -",
            "equiv - ;; u1:7",
        ],
    ),
    (
        "contains",
        [
            "contains u1:7,c5 c5",
            "contains u1:7,c5 u1:0",
            "contains u1:7,c5 h3:0",
            "contains none -",
            "contains s1,s2 s2",
        ],
    ),
    (
        "remove",
        [
            # Every user match goes, the chat stays; hash is not compared.
            "remove u1:7,c5,u1:8,u1:9 u1:0",
            # Every chat match goes, leaving nothing.
            "remove c5,c5 c5",
            # No match: nothing removed and the vector is untouched.
            "remove u1:7,c5 h3:0",
            "remove none c5",
            # A secret-chat match is a plain DialogId match.
            "remove s1,u1:7 s1",
        ],
    ),
    (
        "skips",
        ["# comment", "", "   # indented", "mk u1:7", "", "contains u1:7,c5 c5"],
    ),
]

CHECK_CASES = ["null_peer", "null_in_list", "secret_peers", "invalid_peers"]

# Hand-computed cells. The raw ids are the packing rules: user positive, chat
# `-id`, channel `-10^12 - id`, secret `-2*10^12 + id`; invalidity is 0.
SELFTEST_CELLS = [
    ("mk", 0, "mk t=User valid=1 raw=1 print=chat 1 peer=id=-571955892 u=1 h=7"),
    ("mk", 2, "mk t=Channel valid=1 raw=-1000000000003 print=chat -1000000000003 peer=id=666680316 h=3 a=9"),
    ("mk", 3, "mk t=SecretChat valid=1 raw=-1999999999996 print=chat -1999999999996 peer=null"),
    ("mk", 4, "mk t=None valid=0 raw=0 print=chat 0 peer=null"),
    ("mk", 8, f"mk t=User valid=1 raw={MAX_USER_ID} print=chat {MAX_USER_ID} peer=id=-571955892 u={MAX_USER_ID} h=5"),
    ("mk", 9, "mk t=None valid=0 raw=0 print=chat 0 peer=null"),
    ("mk", 10, f"mk t=Chat valid=1 raw=-{MAX_CHAT_ID} print=chat -{MAX_CHAT_ID} peer=id=900291769 c={MAX_CHAT_ID}"),
    ("mk", 11, "mk t=None valid=0 raw=0 print=chat 0 peer=null"),
    (
        "mk",
        12,
        f"mk t=Channel valid=1 raw=-{1000000000000 + MAX_CHANNEL_ID - 1} "
        f"print=chat -{1000000000000 + MAX_CHANNEL_ID - 1} "
        f"peer=id=666680316 h={MAX_CHANNEL_ID - 1} a=2",
    ),
    ("mk", 13, "mk t=None valid=0 raw=0 print=chat 0 peer=null"),
    (
        "mk",
        16,
        f"mk t=Channel valid=1 raw=-{1000000000000 + MIN_MONOFORUM_CHANNEL_ID} "
        f"print=chat -{1000000000000 + MIN_MONOFORUM_CHANNEL_ID} "
        f"peer=id=666680316 h={MIN_MONOFORUM_CHANNEL_ID} a=3",
    ),
    (
        "mk",
        17,
        f"mk t=Channel valid=1 raw=-{1000000000000 + MAX_MONOFORUM_CHANNEL_ID - 1} "
        f"print=chat -{1000000000000 + MAX_MONOFORUM_CHANNEL_ID - 1} "
        f"peer=id=666680316 h={MAX_MONOFORUM_CHANNEL_ID - 1} a=3",
    ),
    ("mk", 18, "mk t=None valid=0 raw=0 print=chat 0 peer=null"),
    ("mk", 21, "mk t=User valid=1 raw=1 print=chat 1 peer=id=-571955892 u=1 h=0"),
    ("peer", 0, "peer peer=id=-571955892 u=1 h=7"),
    ("peer", 3, "peer peer=null"),
    ("list", 0, "list n=2"),
    ("list", 1, " item t=User valid=1 raw=1 print=chat 1 peer=id=-571955892 u=1 h=7"),
    ("list", 2, " item t=Chat valid=1 raw=-5 print=chat -5 peer=id=900291769 c=5"),
    ("list", 6, "list n=1"),
    ("list", 7, " item t=Chat valid=1 raw=-5 print=chat -5 peer=id=900291769 c=5"),
    ("list", 10, "list n=0"),
    ("list", 11, "list n=2"),
    ("list", 14, "list n=0"),
    ("list", 15, "list n=0"),
    ("peers", 0, "peers n=3"),
    ("dpeers", 0, "dpeers n=2"),
    ("dpeers", 1, " item id=-55902537 peer=id=-571955892 u=1 h=7"),
    ("dpeers", 3, "dpeers n=0"),
    ("equiv", 0, "equiv eq=1"),
    ("equiv", 1, "equiv eq=0"),
    ("equiv", 2, "equiv eq=1"),
    ("equiv", 5, "equiv eq=1"),
    ("equiv", 6, "equiv eq=0"),
    ("equiv", 7, "equiv eq=1"),
    ("equiv", 8, "equiv eq=1"),
    ("equiv", 10, "equiv eq=1"),
    ("contains", 0, "contains e=1"),
    ("contains", 2, "contains e=0"),
    ("contains", 3, "contains e=0"),
    ("remove", 0, "remove removed=1 n=1"),
    ("remove", 1, " item t=Chat valid=1 raw=-5 print=chat -5 peer=id=900291769 c=5"),
    ("remove", 2, "remove removed=1 n=0"),
    ("remove", 3, "remove removed=0 n=2"),
    ("remove", 7, "remove removed=1 n=1"),
    ("skips", 0, "mk t=User valid=1 raw=1 print=chat 1 peer=id=-571955892 u=1 h=7"),
    ("skips", 1, "contains e=1"),
]

EXPECTED_ROWS = {
    "mk": 22,
    "peer": 5,
    "list": 16,
    "peers": 5,
    "dpeers": 5,
    "equiv": 12,
    "contains": 5,
    "remove": 9,
    "skips": 2,
}

# Three derived predictions over every row, not single cells:
#   * `valid` is exactly `type != None`;
#   * `contains` is "some member's dialog raw id equals the target's";
#   * `remove` leaves exactly the non-matching entries, in order, and reports
#     whether anything was dropped.
DERIVED_CELLS = 3

UNMEASURED = [
    "stderr: the LOG(ERROR) text for rejected peers is not judged",
    "store_parse: the TL storer/parser templates are off-lane and carry only "
    "the two fields",
]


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


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def spec_raw(spec: str) -> int:
    """The DialogId raw value the probe's `make_dialog` would build."""
    kind = spec[0]
    rest = spec[1:]
    if kind == "-":
        return 0
    if kind == "s":
        value = int(rest)
        value = ((value + (1 << 31)) % (1 << 32)) - (1 << 31)
        return -2000000000000 + value if value != 0 else 0
    if kind == "u":
        value = int(rest.split(":")[0])
        return value if 0 < value <= MAX_USER_ID else 0
    if kind == "c":
        value = int(rest)
        return -value if 0 < value <= MAX_CHAT_ID else 0
    if kind == "h":
        value = int(rest.split(":")[0])
        valid = (0 < value < MAX_CHANNEL_ID) or (
            MIN_MONOFORUM_CHANNEL_ID <= value < MAX_MONOFORUM_CHANNEL_ID
        )
        return -1000000000000 - value if valid else 0
    raise ValueError(spec)


def item_raw(row: str) -> int:
    return int(row.split(" raw=")[1].split(" ")[0])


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

    # Prediction 1: valid is exactly "the dialog type is not None".
    for index, row in enumerate(cpp_lines.get("mk", [])):
        if field(row, "valid") != ("0" if field(row, "t") == "None" else "1"):
            print(f"CHECK FAIL mk[{index}]: valid disagrees with the type {row!r}")
            ok = False

    # Prediction 2: contains is any-member equality on the raw dialog id. The
    # checked row is the only command in its case, so the row index matches the
    # command index.
    commands = dict(CASES)["contains"]
    for index, row in enumerate(cpp_lines.get("contains", [])):
        tokens = commands[index].split()
        members = [] if tokens[1] == "none" else [spec_raw(spec) for spec in tokens[1].split(",")]
        expected = "1" if spec_raw(tokens[2]) in members else "0"
        if field(row, "e") != expected:
            print(f"CHECK FAIL contains[{index}]: not any-member equality {row!r}")
            ok = False

    # Prediction 3: remove leaves exactly the non-matching entries in order.
    commands = dict(CASES)["remove"]
    rows = cpp_lines.get("remove", [])
    index = 0
    for command in commands:
        if index >= len(rows) or not rows[index].startswith("remove "):
            print(f"CHECK FAIL remove: missing header for {command!r}")
            ok = False
            break
        tokens = command.split()
        members = [] if tokens[1] == "none" else [spec_raw(spec) for spec in tokens[1].split(",")]
        target = spec_raw(tokens[2])
        expected_remaining = [raw for raw in members if raw != target]
        header = rows[index]
        index += 1
        if int(field(header, "n")) != len(expected_remaining):
            print(f"CHECK FAIL remove: n disagrees with the drop-all rule {header!r}")
            ok = False
        if field(header, "removed") != ("1" if len(expected_remaining) != len(members) else "0"):
            print(f"CHECK FAIL remove: removed flag disagrees {header!r}")
            ok = False
        actual = []
        while index < len(rows) and rows[index].startswith(" item"):
            actual.append(item_raw(rows[index]))
            index += 1
        if actual != expected_remaining:
            print(f"CHECK FAIL remove: remaining is not the filtered order {actual} != {expected_remaining}")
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

    if not check_abort_pair(args, env):
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(
        f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} "
        f"elapsed={elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
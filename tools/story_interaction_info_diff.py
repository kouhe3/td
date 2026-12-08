"""Judge `td::StoryInteractionInfo`: C++ oracle vs Rust.

    uv run python tools/story_interaction_info_diff.py
    uv run python tools/story_interaction_info_diff.py --selftest
    uv run python tools/story_interaction_info_diff.py --dump

The oracle is `tools/fixtures/story_interaction_info_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/StoryInteractionInfo.hpp:17-80`):

  * a `uint32` flag word with six bits in this order: the user-id vector is
    non-empty, `reaction_count > 0`, `know_has_viewers` (**constant true**),
    `has_viewers` (real), `forward_count > 0`, the reaction-count vector is
    non-empty;
  * `view_count` (int32) is always written, then the conditional payload in the
    field order: the user-id vector (int32 count then 8 bytes each, 4 bytes
    below `Version::Support64BitIds`), `reaction_count`, `forward_count` and the
    reaction-count vector (int32 count then a TL string plus an int32 per pair);
    the default object is `04 00 00 00 ff ff ff ff`;
  * `parse` recomputes `has_viewers` **only when the constant bit is clear**:
    `(view_count > 0 && !has_recent_viewer_user_ids) || reaction_count > 0`;
  * `ReactionType::store` aborts on an empty string (`CHECK(!is_empty())`), the
    only abort path.

Criteria:

  (a) narration line by line over one fixed case: ten `st` shapes (the default
      state, the all-zero view, everything set, one field each, the int32
      extremes, negative ids, a zero-count pair) and eighteen `p`/`pv` shapes
      (the default object, each recompute branch, the real `has_viewers` bit,
      flag flips, an unknown bit above the sixth, a short vector, the weak
      count guard, trailing bytes, an empty wire and the 32-bit `UserId`
      branch at version 31);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) two abort pairs: `store_empty_reaction` and `parse_empty_reaction`, each
      dying on both sides with the same stdout;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      state is `04000000ffffffff`, `ok` iff `errpos == -1` with nothing left
      over, every restore equals the store model of its printed fields, and
      every `viewers` value equals the recompute model of the input flags.

Unmeasured (printed below): the object face (`set_counts`,
`set_recent_viewer_user_ids`, `definitely_has_no_user`,
`get_story_interaction_info_object`, `add_dependencies`, the telegram_api
constructor and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/story_interaction_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/story_interaction_info_probe.exe"
WORK = REPO / "work" / "story_interaction_info"

INT32_MAX = (1 << 31) - 1
INT32_MIN = -(1 << 31)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        head = bytes([size])
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
    else:
        head = bytes([255, size & 255, (size >> 8) & 255, (size >> 16) & 255, (size >> 24) & 255, 0, 0, 0])
    body = head + data
    return body + b"\x00" * (-len(body) % 4)


def info_wire(view: int, ids, reaction: int, viewers: bool, forward: int, pairs) -> bytes:
    flags = 0
    if ids:
        flags |= 1
    if reaction > 0:
        flags |= 2
    flags |= 4  # know_has_viewers is a constant
    if viewers:
        flags |= 8
    if forward > 0:
        flags |= 16
    if pairs:
        flags |= 32
    data = le32(flags) + le32(view)
    if ids:
        data += le32(len(ids)) + b"".join(le64(user_id) for user_id in ids)
    if reaction > 0:
        data += le32(reaction)
    if forward > 0:
        data += le32(forward)
    if pairs:
        data += le32(len(pairs)) + b"".join(tl_string(emoji) + le32(count) for emoji, count in pairs)
    return data


def viewers_model(flags: int, view: int, reaction: int) -> bool:
    if flags & 4:
        return bool(flags & 8)
    return (view > 0 and flags & 1 == 0) or reaction > 0


# st constructions, written as script lines.
ST_SPECS = [
    "st -1 - 0 0 0 -",  # the default state: 04 00 00 00 ff ff ff ff
    "st 0 - 0 0 0 -",  # an all-zero view, has_viewers stays clear
    "st 42 1,2,3 7 1 3 2705:2,2b50:1",  # everything set
    "st 100 - 5 0 0 -",  # reaction_count alone
    "st 5 - 0 0 9 -",  # forward_count alone
    "st 0 - 0 0 0 2705:1",  # one reaction pair alone
    "st 2147483647 - 2147483647 1 2147483647 -",  # int32 extremes
    "st -2147483648 - 0 0 0 -",  # negative view count
    "st 7 -1,-2 0 1 0 -",  # negative user ids
    "st 0 - 0 0 0 2705:0",  # a pair whose count is zero still counts as a pair
]

# (explicit version or None for the oracle's Next - 1, wire)
P_ROWS = [
    (None, le32(0) + le32(0)),  # bit2 clear: the recompute sets nothing, restore adds the constant bit
    (None, le32(0xc) + le32(-1)),  # the constant plus the real bit: viewers kept
    (None, le32(0) + le32(1)),  # view 1, no ids -> recomputed to true
    (None, le32(1) + le32(1) + le32(1) + le64(7)),  # ids present -> the view no longer implies viewers
    (None, le32(2) + le32(0) + le32(3)),  # reaction_count 3 -> recomputed to true
    (None, le32(0xc) + le32(5)),  # bit2 plus bit3: no recompute, the real bit wins
    (None, le32(8) + le32(0)),  # bit3 set but bit2 clear: the recompute overrides it to false
    (
        None,
        le32(0x3f) + le32(9) + le32(2) + le64(1) + le64(2) + le32(3) + le32(4) + le32(2)
        + tl_string(b"\x27\x05") + le32(2) + tl_string(b"\xe2\xad\x90") + le32(1),
    ),  # every bit and every payload
    (None, le32(0x40) + le32(0)),  # an unknown bit above the sixth -> errpos 4
    (None, le32(1) + le32(0) + le32(2)),  # a count with no bytes behind it -> errpos 12
    (None, le32(1) + le32(0) + le32(5) + le64(7)),  # the weak guard lets a count of 5 through
    (None, le32(0) + le32(0) + le32(0)),  # trailing bytes -> errpos 8
    (None, b""),  # empty wire -> errpos 0
    (31, le32(1) + le32(0) + le32(1) + le32(1)),  # version 31 reads a 4-byte user id
    (31, le32(1) + le32(0) + le32(2) + le32(1) + le32(2)),  # two 4-byte ids
    (None, le32(2) + le32(0) + le32(-5)),  # a negative reaction count flips bit1 off on restore
    (
        None,
        le32(0x30) + le32(0) + le32(4) + le32(1) + tl_string(b"\x27\x05") + le32(2),
    ),  # forward plus one reaction pair
    (None, le32(0x30) + le32(0) + le32(4) + le32(9) + le32(0)),  # the pair count guard -> errpos 16
]

WIRE = (
    ["# st"]
    + ST_SPECS
    + ["# p"]
    + [f"p {hexs(data)}" if version is None else f"pv {version} {hexs(data)}" for version, data in P_ROWS]
)

CASES = [("wire", WIRE)]

CHECK_CASES = ["store_empty_reaction", "parse_empty_reaction"]

SELFTEST_CELLS = [
    ("wire", 0, "st len=8 bytes=04000000ffffffff"),
    ("wire", 1, "st len=8 bytes=0400000000000000"),
    (
        "wire",
        2,
        "st len=64 bytes=3f0000002a000000030000000100000000000000020000000000000003000000000000000700000003000000"
        "020000000227050002000000022b500001000000",
    ),
    ("wire", 3, "st len=12 bytes=060000006400000005000000"),
    ("wire", 5, "st len=20 bytes=2400000000000000010000000227050001000000"),
    ("wire", 6, "st len=16 bytes=1e000000ffffff7fffffff7fffffff7f"),
    ("wire", 7, "st len=8 bytes=0400000000000080"),
    ("wire", 8, "st len=28 bytes=0d0000000700000002000000fffffffffffffffffeffffffffffffff"),
    ("wire", 9, "st len=20 bytes=2400000000000000010000000227050000000000"),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 view=0 ids=- reaction=0 viewers=0 forward=0 pairs=- restore=0400000000000000",
    ),
    (
        "wire",
        12,
        "p ok=1 errpos=-1 left=0 view=1 ids=- reaction=0 viewers=1 forward=0 pairs=- restore=0c00000001000000",
    ),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 view=1 ids=7 reaction=0 viewers=0 forward=0 pairs=- "
        "restore=0500000001000000010000000700000000000000",
    ),
    (
        "wire",
        14,
        "p ok=1 errpos=-1 left=0 view=0 ids=- reaction=3 viewers=1 forward=0 pairs=- restore=0e0000000000000003000000",
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 view=0 ids=- reaction=0 viewers=0 forward=0 pairs=- restore=0400000000000000",
    ),
    (
        "wire",
        18,
        "p ok=0 errpos=4 left=0 view=0 ids=- reaction=0 viewers=0 forward=0 pairs=- restore=0400000000000000",
    ),
    (
        "wire",
        20,
        "p ok=0 errpos=20 left=0 view=0 ids=7,0,0,0,0 reaction=0 viewers=0 forward=0 pairs=- "
        "restore=05000000000000000500000007000000000000000000000000000000000000000000000000000000000000000000000000000000",
    ),
    (
        "wire",
        23,
        "p ok=1 errpos=-1 left=0 view=0 ids=1 reaction=0 viewers=0 forward=0 pairs=- "
        "restore=0500000000000000010000000100000000000000",
    ),
    (
        "wire",
        25,
        "p ok=1 errpos=-1 left=0 view=0 ids=- reaction=-5 viewers=0 forward=0 pairs=- restore=0400000000000000",
    ),
    (
        "wire",
        27,
        "p ok=0 errpos=16 left=0 view=0 ids=- reaction=0 viewers=0 forward=4 pairs=- "
        "restore=140000000000000004000000",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: set_counts, set_recent_viewer_user_ids, definitely_has_no_user, "
    "get_story_interaction_info_object, add_dependencies, the telegram_api constructor and the "
    "printers need a live Td",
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
        timeout=120,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def run_check(exe: Path, case: str, env: dict):
    proc = subprocess.run([str(exe), "--check", case], capture_output=True, text=True, env=env, timeout=120)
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


def hex_or_empty(text: str) -> bytes:
    return b"" if text == "-" else bytes.fromhex(text)


def parse_pairs(text: str):
    if text == "-":
        return []
    pairs = []
    for item in text.split(","):
        emoji, count = item.rsplit(":", 1)
        pairs.append((hex_or_empty(emoji), int(count)))
    return pairs


def parse_ids(text: str):
    if text == "-":
        return []
    return [int(item) for item in text.split(",")]


def check_abort_pairs(args, env) -> bool:
    for case in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {case}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {case} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {case}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc} {cpp_err[:40]!r})")
    return True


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

    # Prediction 1: each st byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        tokens = spec.split(" ")
        pairs = []
        if tokens[6] != "-":
            for item in tokens[6].split(","):
                emoji, count = item.rsplit(":", 1)
                pairs.append((bytes.fromhex(emoji), int(count)))
        expected = hexs(
            info_wire(
                int(tokens[1]),
                [] if tokens[2] == "-" else [int(item) for item in tokens[2].split(",")],
                int(tokens[3]),
                tokens[4] == "1",
                int(tokens[5]),
                pairs,
            )
        )
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default state is the constant bit plus view_count -1.
    if rows[0] != "st len=8 bytes=04000000ffffffff":
        print(f"CHECK FAIL wire[0]: the default state is not 04000000ffffffff {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` leaves nothing.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 4: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = info_wire(
            int(field(row, "view")),
            parse_ids(field(row, "ids")),
            int(field(row, "reaction")),
            field(row, "viewers") == "1",
            int(field(row, "forward")),
            parse_pairs(field(row, "pairs")),
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
            ok = False

    # Prediction 5: `viewers` follows the constant bit, otherwise the recompute.
    for offset, (_, data) in enumerate(P_ROWS):
        row = rows[len(ST_SPECS) + offset]
        flags = int.from_bytes(data[:4], "little") if len(data) >= 4 else 0
        expected = viewers_model(flags, int(field(row, "view")), int(field(row, "reaction")))
        if (field(row, "viewers") == "1") != expected:
            print(f"CHECK FAIL wire[{len(ST_SPECS) + offset}]: viewers disagrees with the recompute model {row!r}")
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

    if not Path(args.cpp).exists():
        print(f"MISSING {args.cpp}")
        return 2
    if not args.dump and not Path(args.rs).exists():
        print(f"MISSING {args.rs}")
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

    disable_error_dialogs()

    started = time.time()
    total_lines = 0
    cpp_lines: dict[str, list[str]] = {}

    for name, body in CASES:
        script = scripts_dir / f"{name}.txt"
        script.write_text(script_text(body))
        cpp_rc, cpp_out, cpp_err = run(Path(args.cpp), script, env)
        if cpp_rc != 0:
            print(f"FAIL {name}: the oracle exited {cpp_rc}: {cpp_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        if args.dump:
            dump(cpp_lines)
            return 0
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if rs_rc != 0:
            print(f"FAIL {name}: both sides exited {rs_rc}: {rs_err!r}")
            return 1
        total_lines += len(cpp_out) + len(rs_out)
        if not compare_lines(f"{name} narration", cpp_out, rs_out):
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print(f"FLOOR FAIL: the oracle is not deterministic on {name}")
            return 1

    if not check_abort_pairs(args, env):
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
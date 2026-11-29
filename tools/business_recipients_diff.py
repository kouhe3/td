"""Judge `td/telegram/BusinessRecipients.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/business_recipients_diff.py
    uv run python tools/business_recipients_diff.py --selftest
    uv run python tools/business_recipients_diff.py --fuzz --seeds 7,99,2026 --rows 2000

The oracle is `tools/fixtures/business_recipients_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no network). The 127-line face is three
constructors, `operator<<` and `operator==`; the three `Td *` getters and
`add_dependencies` are BLOCKED (no public accessor without a live `Td`), see
the module docstring of the probe.

What this lane pins, section by section:

  * `wire_ids` / `bot_ids`: `UserId::get_user_ids(..., true)` keeps only
    `0 < id <= 2^40 - 1`, in the input order, duplicates included -- `0`, `-1`,
    `2^40`, INT64_MIN and INT64_MAX are dropped, `2^31` and `2^40 - 1` are
    kept, `5,5,5` stays three users and `9,1,5` stays `9, 1, 5`;
  * `td_types`: the `td_api` constructor reads dialog ids, so only
    `DialogType::User` survives -- a chat id (`-1`, `-999999999999`), a
    channel id (`-1000000000123`, the monoforum `-3000000000123`), the two
    zero ids (`0`, `-1000000000000`) and `2^40` are all dropped, and the
    surviving users are not deduped either (`5,5,5`);
  * `allow_excluded`: the excluded list is read **only** when
    `allow_excluded`, and is then appended to the tail of `user_ids_` when
    `exclude_selected_` is set (so the print order is `1, 2, 3, 4`), else it
    stays in `excluded_user_ids_`, which `operator<<` never prints -- the
    four `(allow_excluded, exclude_selected_)` combinations separate;
  * `flags`: the four switch clauses in the fixed order contacts,
    non-contacts, existing chats, new chats, each `", <name> "` with both
    spaces, so two adjacent clauses read `, contacts , non-contacts `;
  * `equalities`: `operator==` compares all seven members -- user order,
    duplicate count, `excluded_user_ids_` (invisible in the print) and
    `exclude_selected_` each break equality on their own; `eqwb` compares a
    `wire` build against a `bot` build, equal only while the bot's excluded
    list is empty.

Criteria:

  (a) narration line by line: 50 commands, one line each, over six sections;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: 23 hand-computed cells (text derived from the C++ source,
      then hexed -- never copied from a run) plus 3 derived mutual predictions
      (`allow_excluded=1` without `exclude_selected_` prints like
      `allow_excluded=0`; an empty list and a monoforum channel print alike;
      a `bot` build prints like the `wire` build with the same users and
      flags, its excluded list invisible);
  (d) `--fuzz [--seeds a,b,...] [--rows N]`: the deterministic random corpus in
      place of the fixed sections, seed-by-seed through the shared
      `fuzz_corpus.run_differential` (oracle A/A included);
  (e) no abort pair: no `CHECK`/`UNREACHABLE` path is reachable -- the print of
      `{}` users, empty excluded lists and every dialog type all narrate.

Not covered (return condition: a `Td` harness): `get_business_recipients_object`,
`get_input_business_recipients`, `get_input_business_bot_recipients`,
`add_dependencies`, `store`/`parse`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import random
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/tmp/td-probe/business_recipients_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_recipients_probe.exe"
WORK = REPO / "work" / "business_recipients"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fuzz_corpus

MAX_USER_ID = (1 << 40) - 1          # 1099511627775
ZERO_CHANNEL_ID = -1000000000000
MAX_CHAT_ID = 999999999999
MAX_CHANNEL_ID = 1000000000000 - (1 << 31)   # 997852516352
MAX_MONOFORUM_CHANNEL_ID = 3000000000000

CASES = [
    # `wire` user lists: the validity window `0 < id <= 2^40 - 1`, the two int64
    # extremes, duplicates and input order.
    (
        "wire_ids",
        [
            "wire 0 0 0 0 0 0",
            "wire -1 0 0 0 0 0",
            "wire 2147483648 0 0 0 0 0",
            f"wire {MAX_USER_ID} 0 0 0 0 0",
            f"wire {MAX_USER_ID + 1} 0 0 0 0 0",
            "wire -9223372036854775808 0 0 0 0 0",
            "wire 5,5,5 0 0 0 0 0",
            "wire 9,1,5 0 0 0 0 0",
            f"wire 1,0,-1,{MAX_USER_ID + 1},2 1 0 0 1 0",
            "wire - 0 0 0 0 0",
        ],
    ),
    # `bot` user lists plus its own excluded list, filtered the same way.
    (
        "bot_ids",
        [
            "bot 0,-1,5 0,-5 0 0 0 0 0",
            "bot 5,5 5 0 0 0 0 0",
            f"bot {MAX_USER_ID + 1},1 -1 0 0 0 0 0",
            "bot 1,2 3,4 1 1 1 1 1",
            "bot - - 1 0 0 0 1",
            "bot 2,1 7,8 0 0 0 0 0",
        ],
    ),
    # The `td_api` constructor: dialog ids, only `DialogType::User` survives.
    (
        "td_types",
        [
            f"td 1,-1,{ZERO_CHANNEL_ID - 123},-2000000000005,0,{MAX_USER_ID + 1} - 0 0 0 0 0 0",
            "td - - 0 0 0 0 0 0",
            "td 5,5,5 - 0 0 0 0 0 0",
            f"td {ZERO_CHANNEL_ID} - 0 0 0 0 0 0",
            f"td {-ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID - 123} - 0 0 0 0 0 0",
            f"td 2147483648,{MAX_USER_ID} - 0 0 0 0 0 0",
            f"td 1,-{MAX_CHAT_ID} - 0 0 0 0 0 0",
        ],
    ),
    # `allow_excluded` x `exclude_selected_`: the four combinations.
    (
        "allow_excluded",
        [
            "td 1,2 3,4 0 0 0 0 0 0",
            "td 1,2 3,4 0 0 0 0 0 1",
            "td 1,2 3,4 1 0 0 0 0 0",
            "td 1,2 3,4 1 0 0 0 0 1",
            "td 1 -1,3 1 0 0 0 0 1",
            f"td 1 -1,{ZERO_CHANNEL_ID - 123} 1 0 0 0 0 1",
        ],
    ),
    # The four switch clauses: all off, all on, each one alone.
    (
        "flags",
        [
            "wire 1 1 1 1 1 0",
            "wire 1 0 0 1 0 0",
            "wire 1 0 0 0 1 0",
            "wire 1 1 0 0 0 0",
            "wire 1 0 1 0 0 0",
            "wire 1 0 0 1 1 1",
            "wire 1,2 1 1 1 1 1",
        ],
    ),
    # `operator==`: user order, duplicate count, excluded list, one switch,
    # and the cross-kind `wire`/`bot` comparison.
    (
        "equalities",
        [
            "eqw 1,2 1 0 0 0 0 1,2 1 0 0 0 0",
            "eqw 1,2 0 0 0 0 0 2,1 0 0 0 0 0",
            "eqw 1 0 0 0 0 0 1 0 0 0 0 1",
            "eqb 1,2 3,4 0 0 0 0 0 1,2 3,4 0 0 0 0 0",
            "eqb 1,2 3 0 0 0 0 0 1,2 4 0 0 0 0 0",
            "eqb 1,2 - 0 0 0 0 0 2,1 - 0 0 0 0 0",
            "eqw 5,5,5 0 0 0 0 0 5,5 0 0 0 0 0",
            "eqt 1 -1 1 0 0 0 0 1 1 -1 1 0 0 0 0 1",
            "eqt 1 3 1 0 0 0 0 1 1 3 0 0 0 0 0 1",
            "eqt 1 3 1 0 0 0 0 0 1 3 1 0 0 0 0 0",
            "eqt 1 3 0 0 0 0 0 1 1 4 0 0 0 0 0 1",
            "eqt 1 3 1 0 0 0 0 1 1 3 1 0 0 0 0 0",
            "eqwb 1,2 0 0 0 0 0 1,2 - 0 0 0 0 0",
            "eqwb 1,2 0 0 0 0 0 1,2 3 0 0 0 0 0",
        ],
    ),
]

# Hand-computed cells: (section, 0-based line index, `src`, print text). The
# text comes from `BusinessRecipients.cpp` -- `operator<<`'s own literals, the
# `UserId` filter and the excluded-list merge -- and is hexed here, so a run
# is never the source of the expectation.
SELFTEST_CELLS = [
    ("wire_ids", 0, "wire", "received by {}"),
    ("wire_ids", 2, "wire", "received by {user 2147483648}"),
    ("wire_ids", 3, "wire", f"received by {{user {MAX_USER_ID}}}"),
    ("wire_ids", 4, "wire", "received by {}"),
    ("wire_ids", 6, "wire", "received by {user 5, user 5, user 5}"),
    ("wire_ids", 7, "wire", "received by {user 9, user 1, user 5}"),
    ("wire_ids", 8, "wire", "received by {user 1, user 2}, non-contacts , existing chats "),
    ("bot_ids", 3, "bot",
     "received by all private chats except {user 1, user 2}, contacts , non-contacts , existing chats , new chats "),
    ("td_types", 0, "td", "received by {user 1}"),
    ("td_types", 2, "td", "received by {user 5, user 5, user 5}"),
    ("td_types", 3, "td", "received by {}"),
    ("allow_excluded", 1, "td", "received by all private chats except {user 1, user 2}"),
    ("allow_excluded", 2, "td", "received by {user 1, user 2}"),
    ("allow_excluded", 3, "td",
     "received by all private chats except {user 1, user 2, user 3, user 4}"),
    ("allow_excluded", 4, "td", "received by all private chats except {user 1, user 3}"),
    ("allow_excluded", 5, "td", "received by all private chats except {user 1}"),
    ("flags", 5, "wire", "received by all private chats except {user 1}, contacts , non-contacts "),
    ("equalities", 0, None, "eq=1 ne=0"),
    ("equalities", 2, None, "eq=0 ne=1"),
    ("equalities", 4, None, "eq=0 ne=1"),
    ("equalities", 6, None, "eq=0 ne=1"),
    ("equalities", 12, None, "eq=1 ne=0"),
    ("equalities", 13, None, "eq=0 ne=1"),
]

# Derived mutual predictions between rows: (section_a, index_a, section_b,
# index_b, why).
DERIVED_CELLS = [
    # `allow_excluded=1` without `exclude_selected_` reads the excluded list and
    # then drops it, so the print equals the `allow_excluded=0` row. A
    # constructor that wrote it into `user_ids_` outside the merge would differ.
    ("allow_excluded", 2, "allow_excluded", 0,
     "allow_excluded without exclude_selected prints like allow_excluded=0"),
    # An empty list and a monoforum channel id both print `{}`: the second one
    # is a dialog id the `User` test rejects, not a malformed input.
    ("td_types", 1, "td_types", 4, "empty list and monoforum channel both print {}"),
    # The `bot` constructor filters `exclude_users_` into a member that
    # `operator<<` never prints, so its text equals the `wire` build's with the
    # same users and flags.
    ("bot_ids", 3, "flags", 6, "bot excluded list is invisible in the print"),
]


def hex_bytes(text: str) -> str:
    return text.encode().hex()


def expected_line(src, text: str) -> str:
    if src is None:
        return text
    return f"br src={src} print={hex_bytes(text)}"


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def run(exe: Path, script: Path, env: dict):
    proc = subprocess.run(
        [str(exe), str(script)],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def compare_lines(name: str, owners, cpp, rs) -> bool:
    if len(cpp) != len(rs):
        print(f"DIFF {name}: oracle lines={len(cpp)} rust lines={len(rs)}")
        return False
    for index, (a, b) in enumerate(zip(cpp, rs)):
        if a != b:
            owner = owners[index] if index < len(owners) else ("?", index)
            print(f"DIFF {name} line {index + 1} {owner[0]}[{owner[1]}]: oracle={a!r} rust={b!r}")
            return False
    return True


def selftest(cpp_lines: dict[str, list[str]]) -> bool:
    ok = True
    for section, index, src, text in SELFTEST_CELLS:
        lines = cpp_lines.get(section)
        if lines is None or index >= len(lines):
            print(f"CHECK FAIL {section}[{index}]: missing line")
            ok = False
            continue
        expected = expected_line(src, text)
        if lines[index] != expected:
            print(f"CHECK FAIL {section}[{index}]: oracle={lines[index]!r} expected={expected!r}")
            ok = False
    for section_a, index_a, section_b, index_b, why in DERIVED_CELLS:
        line_a = cpp_lines.get(section_a, [None])[index_a]
        line_b = cpp_lines.get(section_b, [None])[index_b]
        payload_a = line_a.split("print=")[-1] if line_a else None
        payload_b = line_b.split("print=")[-1] if line_b else None
        if payload_a is None or payload_a != payload_b:
            print(f"DERIVED FAIL {why}: {section_a}[{index_a}]={line_a!r} {section_b}[{index_b}]={line_b!r}")
            ok = False
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + len(DERIVED_CELLS)} cells OK")
    return ok


def flat_corpus():
    lines = []
    owners = []
    for name, body in CASES:
        lines.append(f"# {name}")
        for index, line in enumerate(body):
            lines.append(line)
            owners.append((name, index))
    return lines, owners


FUZZ_USER_IDS = (
    "1",
    "5",
    "42",
    "0",
    "-1",
    "2147483648",
    str(MAX_USER_ID),
    str(MAX_USER_ID + 1),
    "9223372036854775807",
    "-9223372036854775808",
    "5",
    "2",
)
FUZZ_CHAT_IDS = (
    "1",
    "5",
    "42",
    "0",
    "-1",
    str(-MAX_CHAT_ID),
    str(ZERO_CHANNEL_ID),
    str(ZERO_CHANNEL_ID - 123),
    str(ZERO_CHANNEL_ID - MAX_CHANNEL_ID),
    "-2000000000000",
    "-2000000000005",
    str(-ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID - 123),
    str(MAX_USER_ID + 1),
    str(MAX_USER_ID),
)

_pick = fuzz_corpus.pick
_between = fuzz_corpus.between


def _fuzz_ids(rng, pool) -> str:
    count = _between(rng, 0, 5)
    if count == 0:
        return "-"
    return ",".join(_pick(rng, pool) for _ in range(count))


def _fuzz_flags(rng) -> list[str]:
    return ["1" if rng.random() < 0.4 else "0" for _ in range(5)]


def _mutate(rng, spec, flag_offset: int, excluded_offset, excluded_pool):
    """One random edit of a spec (list of tokens) for the `eq*` pairs."""
    out = list(spec)
    which = _between(rng, 0, 3)
    if which == 0 and "," in out[0]:
        parts = out[0].split(",")
        order = sorted(range(len(parts)), key=lambda _i: rng.random())
        out[0] = ",".join(parts[i] for i in order)
    elif which == 1:
        out[0] = _fuzz_ids(rng, excluded_pool if excluded_offset == 0 else FUZZ_USER_IDS)
    elif which == 2:
        index = flag_offset + _between(rng, 0, 4)
        out[index] = "1" if out[index] == "0" else "0"
    elif which == 3 and excluded_offset is not None:
        out[excluded_offset] = _fuzz_ids(rng, excluded_pool)
    return out


def _wire_spec(rng) -> list[str]:
    return [_fuzz_ids(rng, FUZZ_USER_IDS)] + _fuzz_flags(rng)


def _bot_spec(rng) -> list[str]:
    return [_fuzz_ids(rng, FUZZ_USER_IDS), _fuzz_ids(rng, FUZZ_USER_IDS)] + _fuzz_flags(rng)


def _td_spec(rng) -> list[str]:
    return ([_fuzz_ids(rng, FUZZ_CHAT_IDS), _fuzz_ids(rng, FUZZ_CHAT_IDS)] + [_pick(rng, ("0", "1"))]
            + _fuzz_flags(rng))


def _eq_line(rng) -> str:
    kind = _between(rng, 0, 3)
    if kind == 0:
        left = _wire_spec(rng)
        right = _mutate(rng, left, 1, None, FUZZ_USER_IDS) if rng.random() < 0.75 else list(left)
        return "eqw " + " ".join(left) + " " + " ".join(right)
    if kind == 1:
        left = _bot_spec(rng)
        right = _mutate(rng, left, 2, 1, FUZZ_USER_IDS) if rng.random() < 0.75 else list(left)
        return "eqb " + " ".join(left) + " " + " ".join(right)
    if kind == 2:
        left = _td_spec(rng)
        right = _mutate(rng, left, 3, 1, FUZZ_CHAT_IDS) if rng.random() < 0.75 else list(left)
        return "eqt " + " ".join(left) + " " + " ".join(right)
    wire = _wire_spec(rng)
    bot = [wire[0], _fuzz_ids(rng, FUZZ_USER_IDS)] + wire[1:]
    if rng.random() < 0.3:
        bot[1] = "-"
    return "eqwb " + " ".join(wire) + " " + " ".join(bot)


def _fuzz_line(rng) -> str:
    kind = rng.random()
    if kind < 0.22:
        return "wire " + " ".join(_wire_spec(rng))
    if kind < 0.44:
        return "bot " + " ".join(_bot_spec(rng))
    if kind < 0.70:
        return "td " + " ".join(_td_spec(rng))
    return _eq_line(rng)


def run_fuzz(cpp: Path, rs: Path, seeds, rows: int) -> int:
    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    scripts_dir = WORK / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for stale in scripts_dir.glob("fuzz_*.txt"):
        stale.unlink()

    for seed in seeds:
        rng = random.Random(seed)
        lines = [_fuzz_line(rng) for _ in range(rows)]
        text = script_text([f"# fuzz seed={seed} rows={rows} from random.Random({seed})"] + lines)
        script = scripts_dir / f"fuzz_{seed}.txt"
        script.write_text(text, newline="\n")
        digest = fuzz_corpus.corpus_md5([text.encode()])

        expected, floor_index, mismatch = fuzz_corpus.run_differential(
            lambda item: run(cpp, item, env),
            lambda item: run(rs, item, env),
            [script],
            key=lambda answer: answer[:2],
        )
        if floor_index is not None:
            print(f"FLOOR FAIL fuzz seed={seed}: the oracle is not deterministic")
            return 1
        cpp_rc, cpp_out, cpp_err = expected[0]
        if mismatch is not None:
            _, _, (rs_rc, rs_out, rs_err) = mismatch
            if cpp_rc != 0 or rs_rc != 0:
                print(f"FAIL fuzz seed={seed}: oracle exit={cpp_rc} rust exit={rs_rc} {cpp_err!r} {rs_err!r}")
                return 1
            if len(cpp_out) != len(rs_out):
                print(f"DIFF fuzz seed={seed}: oracle lines={len(cpp_out)} rust lines={len(rs_out)}")
                return 1
            for index, (a, b) in enumerate(zip(cpp_out, rs_out)):
                if a != b:
                    print(f"DIFF fuzz seed={seed} line {index + 1}: oracle={a!r} rust={b!r}")
                    return 1
            print(f"DIFF fuzz seed={seed}: the answers differ but no line does")
            return 1
        print(f"FUZZ seed={seed} rows={rows} md5={digest} lines={len(cpp_out)}")

    print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={rows} mismatches=0")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--fuzz", action="store_true",
                        help="run the deterministic random corpus instead of the fixed sections")
    parser.add_argument("--seeds", default="7,99,2026", help="comma-separated fuzz seeds")
    parser.add_argument("--rows", type=int, default=2000, help="generated script lines per fuzz seed")
    args = parser.parse_args()

    for path in (args.cpp, args.rs):
        if not Path(path).exists():
            print(f"MISSING {path}")
            return 2

    if args.fuzz:
        try:
            seeds = [int(seed) for seed in args.seeds.split(",") if seed.strip()]
        except ValueError:
            print(f"FAIL --seeds must be comma-separated integers, got {args.seeds!r}")
            return 2
        if not seeds or args.rows <= 0:
            print("FAIL --fuzz needs at least one seed in --seeds and --rows > 0")
            return 2
        return run_fuzz(Path(args.cpp), Path(args.rs), seeds, args.rows)

    lines, owners = flat_corpus()
    text = script_text(lines)
    digest = md5_of(text)
    print(f"corpus md5={digest} lines={len(text.splitlines())} commands={len(owners)}")

    scripts_dir = WORK / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    script = scripts_dir / f"corpus_{os.getpid()}.txt"
    script.write_text(text, newline="\n")

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    started = time.time()
    try:
        cpp_rc, cpp_out, cpp_err = run(Path(args.cpp), script, env)
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if cpp_rc != 0:
            print(f"FAIL both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
            return 1
        if not compare_lines("narration", owners, cpp_out, rs_out):
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print("FLOOR FAIL: the oracle is not deterministic on the fixed corpus")
            return 1

        cpp_lines: dict[str, list[str]] = {}
        offset = 0
        for name, body in CASES:
            cpp_lines[name] = cpp_out[offset:offset + len(body)]
            offset += len(body)
        if offset != len(cpp_out):
            print(f"DIFF slicing: {offset} commands but {len(cpp_out)} lines")
            return 1

        if args.selftest and not selftest(cpp_lines):
            return 1
    finally:
        script.unlink(missing_ok=True)

    elapsed = time.time() - started
    checks = len(SELFTEST_CELLS) + len(DERIVED_CELLS) if args.selftest else 0
    print(f"PASS cases={len(CASES)} checks={checks} lines={2 * len(cpp_out)} elapsed={elapsed:.2f}s")
    return 0


def md5_of(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


if __name__ == "__main__":
    sys.exit(main())
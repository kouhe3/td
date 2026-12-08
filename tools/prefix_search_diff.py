"""Judge `td/telegram/misc.cpp::search_strings_by_prefix`: C++ oracle vs Rust.

    uv run python tools/prefix_search_diff.py
    uv run python tools/prefix_search_diff.py --selftest

The oracle is `tools/fixtures/prefix_search_probe.cpp` over `libtdcore.a`
(`misc.cpp` itself), the Rust side reuses the shared `Hints` transcription in
`rust/src/telegram_hints.rs`. The face is the 11-line wrapper: entry `i` is
registered as `str.empty() ? Slice(" ") : Slice(str)` with rating `i`, then
`Hints::search(query, limit, return_all_for_empty_query)` is narrowed into
`total_count` and a `vector<int32>` of keys.

Criteria (docs/facts.md F316/F317):

  (a) narration line by line: `str` / `clear` bookkeeping plus one
      `search q=… limit=… all=… total=… n=… keys=…` row per call. `total` is
      the pre-limit match count, so it can exceed `n`;
  (b) FLOOR: a second oracle run per case prints the same lines;
  (c) no abort pairs: `narrow_cast<int32>` is a `static_cast` and the wrapper
      reaches no CHECK/UNREACHABLE, so `CHECK_CASES` is empty;
  (d) `--selftest`: hand-computed cells pinning the wrapper's whole surface —
      the pre-limit `total` under `limit 1`, `limit -1` (registered-entry count
      with an empty list), the two empty-query shapes, an empty-string entry
      never matching a non-empty query, prefix/multi-word intersection,
      ascending index order (rating == index), and Cyrillic/CJK reachability.

Read `tdutils/td/utils/Hints.cpp::search` for the mechanism: `limit < 0` returns
`{key_to_name_.size(), {}}`, an empty query with `all` copies every key of the
(ordered) `key_to_name_` map, every other query intersects the per-word key
lists, `total` is taken before the sort/resize, and `CompareByRating` orders by
`(rating, key)` — with `rating == index` that is plain ascending index order,
whatever order the `unordered_map` hands out.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/prefix_search_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/prefix_search_probe.exe"
WORK = REPO / "work" / "prefix_search"


def hx(text: str) -> str:
    """Script payload: `hex-<bytes>`, or `-` for the empty string."""
    return "-" if not text else "hex-" + text.encode().hex()


def q(text: str) -> str:
    """What the probe echoes as `q=`: bare hex (no `hex-` prefix), `-` if empty."""
    return "-" if not text else text.encode().hex()


def S(text: str) -> str:
    return f"str {hx(text)}"


def Q(text: str, limit: int, all_flag: int) -> str:
    return f"search {hx(text)} {limit} {all_flag}"


CASES = [
    (
        "prefix",
        [
            S("alice"),
            S("alice smith"),
            S("bob"),
            S("bob smith"),
            S("alice bob"),
            Q("alice", 10, 1),
            Q("ali", 10, 1),
            Q("a", 10, 1),
            Q("alice s", 10, 1),
            Q("smith", 10, 1),
            Q("xyz", 10, 1),
            Q("ALICE", 10, 1),
            Q(" alice", 10, 1),
            Q("alice ", 10, 1),
            Q("", 10, 1),
            Q("", 10, 0),
        ],
    ),
    (
        "intersect",
        [
            S("alice smith"),
            S("alice bob"),
            S("bob smith"),
            S("alice smith bob"),
            S("bob"),
            Q("alice smith", 10, 1),
            Q("alice bob", 10, 1),
            Q("smith bob", 10, 1),
            Q("alice bob smith", 10, 1),
            Q("alice zzz", 10, 1),
            Q("ali smi", 10, 1),
            Q("bob b", 10, 1),
            Q("bob", 10, 0),
        ],
    ),
    (
        "limits",
        [
            S("a"),
            S("ab"),
            S("abc"),
            S("b"),
            Q("a", 0, 1),
            Q("a", 1, 1),
            Q("a", 2, 1),
            Q("a", 3, 1),
            Q("a", 4, 1),
            Q("a", 100, 1),
            Q("a", -1, 1),
            Q("a", -2, 1),
            Q("abc", 1, 1),
            Q("b", 0, 1),
            Q("a", 100, 0),
        ],
    ),
    (
        "empty_query",
        [
            S("alice"),
            S(""),
            S("bob"),
            S(""),
            S("bob smith"),
            Q("", 10, 1),
            Q("", 10, 0),
            Q("", 0, 1),
            Q("", -1, 1),
            Q("", 1, 1),
            Q("", 3, 1),
            Q("", -1, 0),
            Q("bob", 10, 1),
            Q("a", 10, 1),
        ],
    ),
    (
        "empty_entries",
        [
            S(""),
            S(""),
            S(""),
            Q("", 10, 1),
            Q("", 10, 0),
            Q("a", 10, 1),
            Q("", -1, 1),
        ],
    ),
    (
        "duplicates",
        [
            S("alice"),
            S("alice"),
            S("alice bob"),
            S("bob"),
            S("alice alice"),
            Q("alice", 10, 1),
            Q("bob", 10, 1),
            Q("alice", 2, 1),
            Q("", 10, 1),
        ],
    ),
    (
        "order",
        [S(f"item{index}") for index in range(30)]
        + [
            Q("item", 100, 1),
            Q("item1", 100, 1),
            Q("item2", 100, 1),
            Q("", 100, 1),
            Q("item", 7, 1),
            Q("zzz", 100, 1),
        ],
    ),
    (
        "translit",
        [
            S("привет"),
            S("privet"),
            S("привет мир"),
            S("мир"),
            S("Иван"),
            S("ivan"),
            S("世界"),
            S("世界 和平"),
            S("和平"),
            S("Ёлка"),
            Q("привет", 10, 1),
            Q("privet", 10, 1),
            Q("priv", 10, 1),
            Q("ПРИВЕТ", 10, 1),
            Q("привет", 1, 1),
            Q("иван", 10, 1),
            Q("ivan", 10, 1),
            Q("мир", 10, 1),
            Q("mir", 10, 1),
            Q("世界", 10, 1),
            Q("世", 10, 1),
            Q("和平", 10, 1),
            Q("和", 10, 1),
            Q("елка", 10, 1),
            Q("Ёлка", 10, 1),
            Q("shc", 10, 1),
        ],
    ),
    (
        "clear",
        [
            S("alice"),
            S("bob"),
            Q("a", 10, 1),
            Q("", 10, 1),
            "clear",
            Q("a", 10, 1),
            Q("", 10, 1),
            Q("", -1, 1),
            S("bob"),
            Q("bob", 10, 1),
        ],
    ),
]

# The wrapper has no reachable CHECK/UNREACHABLE: `narrow_cast<int32>` truncates.
CHECK_CASES: list[str] = []

# Hand-computed cells: (case, 0-based line index, expected line). `str`/`clear`
# rows count as lines, so the indexes below are the positions in the `str` and
# `search` interleaving written in CASES.
SELFTEST_CELLS = [
    # `total` is taken before the limit: `limit 1` keeps total=3 but returns one key.
    ("limits", 5, "search q=61 limit=1 all=1 total=3 n=1 keys=0"),
    ("limits", 6, "search q=61 limit=2 all=1 total=3 n=2 keys=0,1"),
    # total == n once the limit reaches the match count.
    ("limits", 7, "search q=61 limit=3 all=1 total=3 n=3 keys=0,1,2"),
    # limit 0 keeps the total and drops the list.
    ("limits", 4, "search q=61 limit=0 all=1 total=3 n=0 keys=-"),
    # a negative limit returns the registered-entry count and no keys.
    ("limits", 10, "search q=61 limit=-1 all=1 total=4 n=0 keys=-"),
    ("limits", 11, "search q=61 limit=-2 all=1 total=4 n=0 keys=-"),
    ("limits", 12, "search q=616263 limit=1 all=1 total=1 n=1 keys=2"),
    # `all` only applies to the empty query: a non-empty one ignores it.
    ("limits", 14, "search q=61 limit=100 all=0 total=3 n=3 keys=0,1,2"),
    # prefix match: `alice` reaches the names it starts the first word of.
    ("prefix", 5, "search q=616c696365 limit=10 all=1 total=3 n=3 keys=0,1,4"),
    ("prefix", 8, "search q=616c6963652073 limit=10 all=1 total=1 n=1 keys=1"),
    ("prefix", 10, "search q=78797a limit=10 all=1 total=0 n=0 keys=-"),
    ("prefix", 14, "search q=- limit=10 all=1 total=5 n=5 keys=0,1,2,3,4"),
    ("prefix", 15, "search q=- limit=10 all=0 total=0 n=0 keys=-"),
    # multi-word intersection.
    ("intersect", 5, "search q=616c69636520736d697468 limit=10 all=1 total=2 n=2 keys=0,3"),
    ("intersect", 7, "search q=736d69746820626f62 limit=10 all=1 total=2 n=2 keys=2,3"),
    ("intersect", 10, "search q=616c6920736d69 limit=10 all=1 total=2 n=2 keys=0,3"),
    # empty names are registered, come back for the empty query, and match nothing.
    ("empty_query", 5, "search q=- limit=10 all=1 total=5 n=5 keys=0,1,2,3,4"),
    ("empty_query", 6, "search q=- limit=10 all=0 total=0 n=0 keys=-"),
    ("empty_query", 8, "search q=- limit=-1 all=1 total=5 n=0 keys=-"),
    ("empty_query", 12, "search q=626f62 limit=10 all=1 total=2 n=2 keys=2,4"),
    ("empty_entries", 3, "search q=- limit=10 all=1 total=3 n=3 keys=0,1,2"),
    ("empty_entries", 5, "search q=61 limit=10 all=1 total=0 n=0 keys=-"),
    # duplicate words across entries stay per-key and keep ascending index order.
    ("duplicates", 5, "search q=616c696365 limit=10 all=1 total=4 n=4 keys=0,1,2,4"),
    ("duplicates", 7, "search q=616c696365 limit=2 all=1 total=4 n=2 keys=0,1"),
    # rating == insertion index, so the 30-entry vector always comes out 0..29.
    ("order", 30, "search q=6974656d limit=100 all=1 total=30 n=30 "
                  "keys=0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29"),
    ("order", 31, "search q=6974656d31 limit=100 all=1 total=11 n=11 keys=1,10,11,12,13,14,15,16,17,18,19"),
    ("order", 34, "search q=6974656d limit=7 all=1 total=30 n=7 keys=0,1,2,3,4,5,6"),
    # Cyrillic reaches the Latin twin and back; CJK is matched on its UTF-8 bytes.
    # `привет мир` matches on its first word too, so the Cyrillic query has three hits.
    ("translit", 10, "search q=d0bfd180d0b8d0b2d0b5d182 limit=10 all=1 total=3 n=3 keys=0,1,2"),
    ("translit", 11, "search q=707269766574 limit=10 all=1 total=3 n=3 keys=0,1,2"),
    ("translit", 19, "search q=e4b896e7958c limit=10 all=1 total=2 n=2 keys=6,7"),
    ("translit", 20, "search q=e4b896 limit=10 all=1 total=2 n=2 keys=6,7"),
    # `clear` drops the vector and the indexes restart.
    ("clear", 4, "clear n=0"),
    ("clear", 5, "search q=61 limit=10 all=1 total=0 n=0 keys=-"),
    ("clear", 6, "search q=- limit=10 all=1 total=0 n=0 keys=-"),
    ("clear", 9, "search q=626f62 limit=10 all=1 total=1 n=1 keys=0"),
]

DERIVED_CELLS = 1


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def run(exe: Path, script: Path, env: dict):
    proc = subprocess.run([str(exe), str(script)], capture_output=True, text=True, errors="replace", env=env)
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

    # The wrapper-wide invariant behind F316(1): total never drops below the
    # returned count, whatever the limit, on every search row of the corpus.
    for name, lines in cpp_lines.items():
        for index, line in enumerate(lines):
            if not line.startswith("search "):
                continue
            total = int(field(line, "total"))
            count = int(field(line, "n"))
            if field(line, "limit").startswith("-"):
                if count != 0:
                    print(f"CHECK FAIL {name}[{index}]: negative limit returned keys: {line!r}")
                    ok = False
            elif total < count:
                print(f"CHECK FAIL {name}[{index}]: total={total} < n={count}: {line!r}")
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
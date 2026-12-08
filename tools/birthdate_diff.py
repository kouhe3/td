"""Judge `td/telegram/Birthdate.cpp`: C++ oracle vs Rust.

    uv run python tools/birthdate_diff.py
    uv run python tools/birthdate_diff.py --selftest
    uv run python tools/birthdate_diff.py --fuzz --seeds 7,99,2026 --rows 2000

The oracle is `tools/fixtures/birthdate_probe.cpp` over `libtdcore.a` (no `Td`,
no actor). One 69-line class whose nine definitions are all pure:

  * `init` zeroes a year outside `[1800, 3000]` **before** validating the day, so
    a rejected year is still checked against `days_in_month(0, month)` — and
    year 0 is a leap year, so `(29, 2, 1500)` is accepted as `29.2.0` while
    `(31, 2, 1500)` is rejected;
  * the month is rejected before `days_in_month` is consulted, so month 0 never
    indexes the table at `-1`;
  * the value is packed as `day | (month << 5) | (year << 9)` and read back with
    `& 31`, `>> 5 & 15`, `>> 9`;
  * the `telegram_api::birthday` constructor ignores its `flags_`, while
    `get_input_birthday` sets `YEAR_MASK` from the *stored* year;
  * every rejection lands on the empty object (`birthdate_ == 0`), which prints
    as `unknown birthdate` and reads back as a null `td_api::birthdate`.

Criteria:

  (a) narration line by line: 58 lines over six cases (leap boundaries, the year
      clamp, the day/month rectangle, `flags` invariance, the three empty forms,
      equality pairs) — byte-exact;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells pinning the year-0 fallback, the 1900
      century rule, the clamp boundaries, the two rejection arms, the
      YEAR_MASK bit and the empty forms;
  (d) no abort pairs: no `CHECK`/`UNREACHABLE` path is reachable;
  (e) `--fuzz [--seeds a,b,...] [--rows N]`: the deterministic random corpus in
      place of the fixed cases; each seed builds one `--rows`-line script and
      `tools/fuzz_corpus.run_differential` runs the oracle twice (A/A floor).

Not covered (return conditions in F411): `store`/`parse` (templates reached only
through `Td`).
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fuzz_corpus

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/birthdate_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/birthdate_probe.exe"
WORK = REPO / "work" / "birthdate"

# Every command prints exactly one line, so a case's slice is its body length.
CASES = [
    # the leap matrix and the year-0 fallback: a rejected year is validated
    # against days_in_month(0, month), and year 0 is a leap year.
    ("leap", [
        "td 29 2 2000",  # 400-rule leap, accepted
        "td 29 2 1900",  # century non-leap, rejected
        "td 29 2 2100",  # century non-leap, rejected
        "td 29 2 2400",  # 400-rule leap, accepted
        "td 29 2 2996",  # plain leap inside the clamp, accepted
        "td 29 2 2999",  # plain non-leap inside the clamp, rejected
        "td 28 2 1900",  # non-leap February still allows the 28th
        "td 29 2 0",     # year 0 is a leap year, accepted
        "td 29 2 1500",  # clamped to 0, then 0 is leap: accepted as 29.2.0
        "td 31 2 1500",  # clamped to 0, February has 29 days: rejected
        "td 31 2 2000",  # leap February is still 29 days, rejected
        "td 29 2 2001",  # 28 days, rejected
    ]),
    # the [1800, 3000] clamp
    ("years", [
        "td 1 1 1799",
        "td 1 1 1800",
        "td 1 1 1801",
        "td 1 1 2999",
        "td 1 1 3000",
        "td 1 1 3001",
        "td 1 1 -1",
        "td 1 1 4000",
        "td 1 1 1048576",
        "td 1 1 0",
    ]),
    # the day/month rectangle: the two rejection arms and the 30/31-day months
    ("daymonth", [
        "td -1 1 2000",
        "td 0 1 2000",
        "td 1 1 2000",
        "td 31 1 2000",
        "td 32 1 2000",
        "td 33 1 2000",
        "td 30 4 2020",
        "td 31 4 2020",
        "td 31 12 2020",
        "td 1 -1 2000",
        "td 1 0 2000",
        "td 1 13 2000",
        "td 1 15 2000",
        "td 32 2 2000",
        "td 31 6 2020",
        "td 30 6 2020",
        "td 31 2 2020",
    ]),
    # the telegram_api constructor must ignore flags_ entirely
    ("flags", [
        "api 0 1 1 2000",
        "api 1 1 1 2000",
        "api 255 1 1 2000",
        "api 3 29 2 2000",
        "api 1 1 1 1500",  # the stored year is 0, so YEAR_MASK must be off
        "api 255 0 0 0",
    ]),
    # the empty object in its five spellings
    ("empty", [
        "empty",
        "nulltd",
        "nullapi",
        "td 0 0 0",
        "api 0 0 0 0",
    ]),
    # == compares the packed value, so rejections are the empty state
    ("equalities", [
        "eqtd 1 1 2000 1 1 2000",
        "eqtd 1 1 2000 1 1 2001",
        "eqtd 1 1 0 1 1 2000",
        "eqtd 0 0 0 0 0 0",
        "eqtd 29 2 1900 0 0 0",
        "eqta 0 1 1 2000 1 1 1 2000",
        "eqta 0 1 1 2000 0 1 1 2001",
        "eqta 255 0 0 0 1 0 0 0",
    ]),
]

TOTAL_LINES = sum(len(body) for _, body in CASES)


def expect(src, empty, obj, flags, day, month, year, print_text) -> str:
    """One narration line, hand-written field by field; only the hex is derived."""
    return (f"bd src={src} empty={empty} obj={obj} in=flags:{flags}:{day}.{month}.{year} "
            f"print={print_text.encode().hex()}")


# Hand-computed cells: (case, 0-based line index, expected text). Derived from
# `Birthdate.cpp` / `HttpDate.h` by hand, never from an oracle run.
SELFTEST_CELLS = [
    ("leap", 0, expect("td", 0, "29.2.2000", 1, 29, 2, 2000, "birthdate 29.2.2000")),
    ("leap", 1, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("leap", 2, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("leap", 3, expect("td", 0, "29.2.2400", 1, 29, 2, 2400, "birthdate 29.2.2400")),
    ("leap", 4, expect("td", 0, "29.2.2996", 1, 29, 2, 2996, "birthdate 29.2.2996")),
    ("leap", 5, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("leap", 6, expect("td", 0, "28.2.1900", 1, 28, 2, 1900, "birthdate 28.2.1900")),
    ("leap", 7, expect("td", 0, "29.2.0", 0, 29, 2, 0, "birthdate 29.2")),
    ("leap", 8, expect("td", 0, "29.2.0", 0, 29, 2, 0, "birthdate 29.2")),
    ("leap", 9, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("leap", 10, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("leap", 11, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("years", 0, expect("td", 0, "1.1.0", 0, 1, 1, 0, "birthdate 1.1")),
    ("years", 1, expect("td", 0, "1.1.1800", 1, 1, 1, 1800, "birthdate 1.1.1800")),
    ("years", 4, expect("td", 0, "1.1.3000", 1, 1, 1, 3000, "birthdate 1.1.3000")),
    ("years", 5, expect("td", 0, "1.1.0", 0, 1, 1, 0, "birthdate 1.1")),
    ("years", 6, expect("td", 0, "1.1.0", 0, 1, 1, 0, "birthdate 1.1")),
    ("years", 7, expect("td", 0, "1.1.0", 0, 1, 1, 0, "birthdate 1.1")),
    ("years", 8, expect("td", 0, "1.1.0", 0, 1, 1, 0, "birthdate 1.1")),
    ("daymonth", 4, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("daymonth", 7, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("daymonth", 11, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("daymonth", 12, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("daymonth", 15, expect("td", 0, "30.6.2020", 1, 30, 6, 2020, "birthdate 30.6.2020")),
    ("daymonth", 16, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("flags", 4, expect("api", 0, "1.1.0", 0, 1, 1, 0, "birthdate 1.1")),
    ("empty", 0, expect("empty", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("empty", 1, expect("nulltd", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("empty", 2, expect("nullapi", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("empty", 3, expect("td", 1, "null", 0, 0, 0, 0, "unknown birthdate")),
    ("equalities", 0, "eqtd eq=1 ne=0"),
    ("equalities", 2, "eqtd eq=0 ne=1"),
    ("equalities", 3, "eqtd eq=1 ne=0"),
    ("equalities", 4, "eqtd eq=1 ne=0"),
    ("equalities", 5, "eqta eq=1 ne=0"),
    ("equalities", 6, "eqta eq=0 ne=1"),
    ("equalities", 7, "eqta eq=1 ne=0"),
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


def slice_cases(lines) -> dict[str, list[str]]:
    sliced: dict[str, list[str]] = {}
    offset = 0
    for name, body in CASES:
        sliced[name] = lines[offset:offset + len(body)]
        offset += len(body)
    return sliced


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

    # `flags` is not echoed in the narration, so "the constructor ignores it" is
    # only visible as three byte-identical lines.
    flags_lines = cpp_lines.get("flags", [])[:3]
    if len(flags_lines) != 3 or len(set(flags_lines)) != 1:
        print(f"CHECK FAIL flags: the three flag patterns diverge: {flags_lines!r}")
        ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK (+flags invariance)")
    return ok


# The fuzz pools: a value that packs cleanly, one that only the day/month check
# rejects, and the clamp neighbourhoods.
FUZZ_DAYS = (-1, 0, 1, 2, 27, 28, 29, 30, 31, 32, 33, 40, -5, 63, 64)
FUZZ_MONTHS = (-1, 0, 1, 2, 3, 4, 6, 9, 11, 12, 13, 15, 16, -3)
FUZZ_YEARS = (-1, 0, 1, 1799, 1800, 1801, 1899, 1900, 1901, 1999, 2000, 2001, 2003, 2004, 2099, 2100,
              2101, 2399, 2400, 2401, 2995, 2996, 2999, 3000, 3001, 3100, 4000, 1048576, 2020)
FUZZ_WIDE_YEARS = (-2147483648, 2147483647, -3000, -1800, 5000, 65536, 1 << 20, 3000, 1800)
FUZZ_FLAGS = (0, 1, 2, 3, 255, -1, 1024)

_pick = fuzz_corpus.pick
_between = fuzz_corpus.between


def _fuzz_year(rng) -> int:
    if rng.random() < 0.15:
        return _pick(rng, FUZZ_WIDE_YEARS)
    return _pick(rng, FUZZ_YEARS)


def _fuzz_line(rng) -> str:
    kind = rng.random()
    if kind < 0.5:
        return f"td {_pick(rng, FUZZ_DAYS)} {_pick(rng, FUZZ_MONTHS)} {_fuzz_year(rng)}"
    if kind < 0.75:
        return f"api {_pick(rng, FUZZ_FLAGS)} {_pick(rng, FUZZ_DAYS)} {_pick(rng, FUZZ_MONTHS)} " \
               f"{_fuzz_year(rng)}"
    if kind < 0.88:
        return (f"eqtd {_between(rng, -1, 32)} {_between(rng, 0, 13)} {_fuzz_year(rng)} "
                f"{_between(rng, -1, 32)} {_between(rng, 0, 13)} {_fuzz_year(rng)}")
    return (f"eqta {_pick(rng, FUZZ_FLAGS)} {_between(rng, -1, 32)} {_between(rng, 0, 13)} "
            f"{_fuzz_year(rng)} {_pick(rng, FUZZ_FLAGS)} {_between(rng, -1, 32)} {_between(rng, 0, 13)} "
            f"{_fuzz_year(rng)}")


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
            print(f"DIFF fuzz seed={seed}: the oracle and Rust answers differ but no line does")
            return 1
        print(f"FUZZ seed={seed} rows={rows} md5={digest}")

    print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={rows} mismatches=0")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--fuzz", action="store_true",
                        help="run the deterministic random corpus instead of the fixed cases")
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

    # One script for the whole corpus: three process starts, not one per case.
    script_lines = []
    for name, body in CASES:
        script_lines.append(f"# {name}")
        script_lines.extend(body)
    text = script_text(script_lines)
    digest = hashlib.md5(text.encode()).hexdigest()
    print(f"corpus md5={digest} lines={len(text.splitlines())}")

    scripts_dir = WORK / "scripts"
    if scripts_dir.exists():
        for child in scripts_dir.iterdir():
            child.unlink()
    scripts_dir.mkdir(parents=True, exist_ok=True)
    script = scripts_dir / "corpus.txt"
    script.write_text(text, newline="\n")

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    started = time.time()
    cpp_rc, cpp_out, cpp_err = run(Path(args.cpp), script, env)
    rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
    if cpp_rc != rs_rc:
        print(f"DIFF exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
        return 1
    if cpp_rc != 0:
        print(f"FAIL both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
        return 1
    if len(cpp_out) != TOTAL_LINES:
        print(f"FAIL oracle lines={len(cpp_out)} expected={TOTAL_LINES} (a command must print exactly one line)")
        return 1
    if not compare_lines("corpus narration", cpp_out, rs_out):
        return 1

    floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
    if floor_rc != cpp_rc or floor_out != cpp_out:
        print("FLOOR FAIL: the oracle is not deterministic")
        return 1

    cpp_lines = slice_cases(cpp_out)
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(SELFTEST_CELLS)} lines={len(cpp_out) + len(rs_out)} "
          f"elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td/telegram/TermsOfService.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/terms_of_service_diff.py
    uv run python tools/terms_of_service_diff.py --selftest

The oracle is `tools/fixtures/terms_of_service_probe.cpp` over `libtdcore.a`
(no `Td`, no actor, no clock). The face is the struct `td::TermsOfService`:

  1. the constructor takes `id_ = terms->id_->data_` -- the raw `dataJSON`
     bytes, not a parsed JSON value -- and runs the text through
     `get_formatted_text(nullptr, text, entities, skip_media_timestamps = true,
     skip_trim = false, "TermsOfService")`;
  2. when the resulting text is empty (`FormattedText::is_empty()` is only
     `text.empty()`; entities never enter it) the constructor clears the id, so
     a non-empty id with empty text loses its id;
  3. `min_user_age_ = terms->min_age_confirm_` with no `MIN_AGE_CONFIRM_MASK`
     check and `show_popup_ = terms->popup_` (header default `true`, overwritten
     by the constructor);
  4. `get_terms_of_service_object()` returns nullptr iff `id_` is empty,
     otherwise `termsOfService(formattedText(text, entities), min_age, popup)`.

Criteria:

  (a) narration line by line: `tos <hex id> <hex text> <minage> <popup>` and
      `tosnull` print either
      `tos id=<hex> minage=<v> popup=<0|1> empty=<0|1> obj=null` or
      `tos obj=<int32 class id> id=<hex> text=<hex> entities=<n>
      minage=<v> popup=<0|1>`. The corpus covers an id with empty text (plain,
      spaces, newlines, U+2000, U+200B, U+00A0), an empty id with non-empty
      text, both non-empty (ASCII, non-ASCII, a raw NUL byte, invalid UTF-8,
      padded text, two lines, a `\\r`, U+2028), `minage` with the TL mask bit
      set and clear (the probe derives `flags_` from `min_age > 0`, so `-42` is
      a non-zero value with the mask clear), `popup` both ways, `tosnull`, and
      comment/blank lines;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: 20 hand-computed cells pinning every quirk row, plus four
      derived predictions -- the present object's class id is always
      `739422597`, the printed id on present rows is the input hex verbatim,
      `minage`/`popup` are copied verbatim on every row, and every null row has
      an empty id with the predicted `empty` flag.

`--check` cases: **none**. The face has no CHECK/UNREACHABLE on any reachable
path -- the invalid-UTF-8 fallback LOGs and clears the text, the clamp-free
min age copy cannot fail and there is no abort pair to compare. `LOG(ERROR)`'s
stderr text is not part of the criteria.

Measurement notes: `minage`/`popup`/`empty` on the nullptr line are read back
through the public `store` template (`TermsOfService.hpp`) with the byte-exact
`TlParser`; without that read-back the null rows would hide rules 2 and 3.
Entities are always zero on this grammar (server entities are empty and
`fix_formatted_text` runs with `skip_new_entities = true`), so the entity
channel is printed but cannot vary -- the Rust side emits the same fixed
`entities=0`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/terms_of_service_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/terms_of_service_probe.exe"
WORK = REPO / "work" / "terms_of_service"

OBJECT_CLASS_ID = 739422597  # td_api::termsOfService::ID


def tos(id_hex: str, text_hex: str, min_age: int, popup: int) -> str:
    return f"tos {id_hex} {text_hex} {min_age} {popup}"


# Rows fed to each case. For `tosnull` the row is None.
CASES: list[tuple[str, list[str], list]] = []

# id non-empty + text empty: every route to `text_.is_empty()` -- empty input,
# ASCII spaces, newlines and spaces, the Unicode space U+2000, the zero-width
# U+200B and the no-break space U+00A0 -- must clear the id and return nullptr.
CLEARS = [
    (tos("696431", "-", 0, 0), ("696431", "-", 0, 0)),
    (tos("696432", "2020", 0, 0), ("696432", "2020", 0, 0)),
    (tos("696433", "0a20200a", 0, 0), ("696433", "0a20200a", 0, 0)),
    (tos("696434", "e28080", 0, 0), ("696434", "e28080", 0, 0)),
    (tos("696435", "e2808b", 0, 1), ("696435", "e2808b", 0, 1)),
    (tos("696436", "c2a0", 0, 1), ("696436", "c2a0", 0, 1)),
]
CASES.append(("clears", [row[0] for row in CLEARS], [row[1] for row in CLEARS]))

# id empty + text non-empty: the object still cannot exist, and `empty=0` is
# what separates this row from the cleared-id rows above.
ID_EMPTY = [
    (tos("-", "68656c6c6f", 0, 1), ("-", "68656c6c6f", 0, 1)),
    (tos("-", "68656c6c6f", 18, 0), ("-", "68656c6c6f", 18, 0)),
    (tos("-", "-", 0, 0), ("-", "-", 0, 0)),
]
CASES.append(("id_empty", [row[0] for row in ID_EMPTY], [row[1] for row in ID_EMPTY]))

# both non-empty: the text pipeline's observable end state, byte for byte.
TEXTS = [
    (tos("696431", "68656c6c6f", 0, 1), ("696431", "68656c6c6f", 0, 1)),
    (tos("696432", "68c3a96c6c6f", 0, 0), ("696432", "68c3a96c6c6f", 0, 0)),
    (tos("696433", "610062", 0, 0), ("696433", "610062", 0, 0)),  # NUL -> ' '
    (tos("696434", "626164ff", 0, 1), ("696434", "626164ff", 0, 1)),  # invalid UTF-8
    (tos("696435", "202068692020", 0, 0), ("696435", "202068692020", 0, 0)),
    (tos("696436", "6c696e65310a6c696e6532", 0, 1), ("696436", "6c696e65310a6c696e6532", 0, 1)),
    (tos("696437", "6261640d6374726c", 0, 0), ("696437", "6261640d6374726c", 0, 0)),
    (tos("696438", "61e280a862", 0, 0), ("696438", "61e280a862", 0, 0)),
]
CASES.append(("texts", [row[0] for row in TEXTS], [row[1] for row in TEXTS]))

# min age: the mask bit is set for a positive value (what the server sends) and
# clear for zero/negative, so `-42` proves the constructor copies the field even
# when `flags_ & MIN_AGE_CONFIRM_MASK` is 0.
MINAGES = [
    (tos("696431", "61", 18, 1), ("696431", "61", 18, 1)),
    (tos("696432", "61", -42, 0), ("696432", "61", -42, 0)),
    (tos("696433", "61", 0, 0), ("696433", "61", 0, 0)),
    (tos("696434", "61", 2147483647, 1), ("696434", "61", 2147483647, 1)),
    (tos("696435", "61", -2147483648, 0), ("696435", "61", -2147483648, 0)),
]
CASES.append(("minage", [row[0] for row in MINAGES], [row[1] for row in MINAGES]))

POPUPS = [
    (tos("696431", "61", 0, 1), ("696431", "61", 0, 1)),
    (tos("696432", "61", 0, 0), ("696432", "61", 0, 0)),
]
CASES.append(("popup", [row[0] for row in POPUPS], [row[1] for row in POPUPS]))

# The default constructor: id and text empty, min age 0 and `show_popup_` at its
# header default `true`, so the object is absent.
CASES.append(("null", ["tosnull"], [None]))

# Comments and blank/whitespace-only lines are skipped without disturbing the
# commands around them.
CASES.append(("skips", ["# comment", "", "   # indented comment", tos("696431", "6869", 0, 1), "", "tosnull"],
              [("696431", "6869", 0, 1), None]))

# The face has no CHECK/UNREACHABLE: an invalid UTF-8 text is logged, cleared
# and then becomes an empty text, so there is no abort pair to compare.
CHECK_CASES: list[tuple[str, str]] = []

# Hand-computed cells: (case, 0-based line index, expected text). They pin the
# two null routes separately (`empty=1` for a cleared id versus `empty=0` for an
# id that was never there), the byte-level text pipeline, and the min age copy
# with and without the TL mask bit.
SELFTEST_CELLS = [
    ("clears", 0, "tos id= minage=0 popup=0 empty=1 obj=null"),
    ("clears", 2, "tos id= minage=0 popup=0 empty=1 obj=null"),
    ("clears", 4, "tos id= minage=0 popup=1 empty=1 obj=null"),
    ("clears", 5, "tos id= minage=0 popup=1 empty=1 obj=null"),
    ("id_empty", 0, "tos id= minage=0 popup=1 empty=0 obj=null"),
    ("id_empty", 1, "tos id= minage=18 popup=0 empty=0 obj=null"),
    ("id_empty", 2, "tos id= minage=0 popup=0 empty=1 obj=null"),
    ("texts", 0, "tos obj=739422597 id=696431 text=68656c6c6f entities=0 minage=0 popup=1"),
    ("texts", 1, "tos obj=739422597 id=696432 text=68c3a96c6c6f entities=0 minage=0 popup=0"),
    ("texts", 2, "tos obj=739422597 id=696433 text=612062 entities=0 minage=0 popup=0"),
    ("texts", 3, "tos id= minage=0 popup=1 empty=1 obj=null"),
    ("texts", 4, "tos obj=739422597 id=696435 text=6869 entities=0 minage=0 popup=0"),
    ("texts", 5, "tos obj=739422597 id=696436 text=6c696e65310a6c696e6532 entities=0 minage=0 popup=1"),
    ("texts", 6, "tos obj=739422597 id=696437 text=6261646374726c entities=0 minage=0 popup=0"),
    ("texts", 7, "tos obj=739422597 id=696438 text=6162 entities=0 minage=0 popup=0"),
    ("minage", 1, "tos obj=739422597 id=696432 text=61 entities=0 minage=-42 popup=0"),
    ("minage", 3, "tos obj=739422597 id=696434 text=61 entities=0 minage=2147483647 popup=1"),
    ("minage", 4, "tos obj=739422597 id=696435 text=61 entities=0 minage=-2147483648 popup=0"),
    ("null", 0, "tos id= minage=0 popup=1 empty=1 obj=null"),
    ("skips", 0, "tos obj=739422597 id=696431 text=6869 entities=0 minage=0 popup=1"),
    ("skips", 1, "tos id= minage=0 popup=1 empty=1 obj=null"),
]

# Hand-computed null rows: case -> {row index: expected empty flag}. Everything
# else in the corpus is a present object.
NULL_ROWS = {
    "clears": {0: 1, 1: 1, 2: 1, 3: 1, 4: 1, 5: 1},
    "id_empty": {0: 0, 1: 0, 2: 1},
    "texts": {3: 1},
    "null": {0: 1},
    "skips": {1: 1},
}

# Four derived predictions: constant class id, verbatim id on present rows,
# verbatim min age / popup on every row, and the null-row shape.
DERIVED_CELLS = 4

EXPECTED_ROWS = {name: len(rows) for name, _, rows in CASES}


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

    # Derived predictions over the whole corpus.
    for name, _, rows in CASES:
        lines = cpp_lines.get(name, [])
        null_rows = NULL_ROWS.get(name, {})
        for index, row in enumerate(rows):
            if index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            line = lines[index]
            if row is None:
                # tosnull: the constructor defaults
                expected_min_age, expected_popup = 0, 1
                expected_id = ""
            else:
                id_hex, _, expected_min_age, expected_popup = row
                expected_id = "" if id_hex == "-" else id_hex
            if field(line, "minage") != str(expected_min_age):
                print(f"CHECK FAIL {name}[{index}]: min age changed in {line!r}")
                ok = False
            if field(line, "popup") != str(expected_popup):
                print(f"CHECK FAIL {name}[{index}]: popup changed in {line!r}")
                ok = False
            if index in null_rows:
                if field(line, "obj") != "null":
                    print(f"CHECK FAIL {name}[{index}]: expected no object, got {line!r}")
                    ok = False
                if field(line, "id") != "":
                    print(f"CHECK FAIL {name}[{index}]: null row kept an id in {line!r}")
                    ok = False
                if field(line, "empty") != str(null_rows[index]):
                    print(f"CHECK FAIL {name}[{index}]: wrong empty flag in {line!r}")
                    ok = False
            else:
                if field(line, "obj") != str(OBJECT_CLASS_ID):
                    print(f"CHECK FAIL {name}[{index}]: wrong object {line!r}")
                    ok = False
                if field(line, "id") != expected_id:
                    print(f"CHECK FAIL {name}[{index}]: id changed in {line!r}")
                    ok = False
                if field(line, "entities") != "0":
                    print(f"CHECK FAIL {name}[{index}]: unexpected entities in {line!r}")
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

    text = script_text([f"# {name}" for name, _, _ in CASES] + [line for _, body, _ in CASES for line in body])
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

    for name, body, _rows in CASES:
        script = scripts_dir / f"{name}.txt"
        script.write_text(script_text(body), newline="\n")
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
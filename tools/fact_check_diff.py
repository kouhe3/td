"""Judge `td/telegram/FactCheck.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/fact_check_diff.py
    uv run python tools/fact_check_diff.py --selftest

The oracle is `tools/fixtures/fact_check_probe.cpp` over `libtdcore.a` (no
`Td` for the judged half; `add_dependencies` only touches a private
`Dependencies` set and `store`/`parse` are never instantiated). The face is the
static factory `get_fact_check`, the `update_from` state transition,
`is_empty`, `get_fact_check_object` and `operator==`:

  * the factory returns nullptr on `is_bot || fact_check == nullptr ||
    hash_ == 0`; otherwise it copies `country_` (the `flags_` bit plays no
    part), runs the shared `get_formatted_text` pipeline over the text and
    copies `hash_`/`need_check_`;
  * `update_from` copies `country_code_`/`text_` and clears `need_check_` only
    when `need_check_ && !old.need_check_ && hash_ == old.hash_`;
  * `is_empty()` is `hash_ == 0`;
  * the object getter is nullptr when `is_empty() || need_check_`;
  * `operator==` conjoins country, text, hash and need_check, and the text
    comparison includes the entity vector.

Criteria:

  (a) narration line by line over six fixed cases: factory guards and text
      cleaning (empty, whitespace-only, trailing space, an entity past the
      text, nested entities), direct construction with every hash/need
      combination, the four `update_from` guard combinations, and six `==`
      shapes including the entity-only difference;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: no judged path has a `CHECK`/`UNREACHABLE`;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- `is_empty` is `hash == 0`, the object getter is null iff
      `empty || need_check`, and `update_from` copies country/need only on the
      one guard-passing combination.

Unmeasured (printed below): `add_dependencies`, `store`/`parse`, entity kinds
outside the six the shared grammar builds, and the `hash == 0 && need_check`
state (the factory rejects it and there is no other constructor).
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
DEFAULT_CPP = "C:/tmp/td-probe/fact_check_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/fact_check_probe.exe"
WORK = REPO / "work" / "fact_check"

FACTORY_SPECS = [
    # (is_bot, hash, need_check, country, text, entities)
    ("0", "1", "0", "5553", "68656c6c6f", "-"),
    ("1", "1", "0", "5553", "68656c6c6f", "-"),
    ("0", "0", "0", "5553", "68656c6c6f", "-"),
    ("0", "-5", "0", "5553", "68656c6c6f", "-"),
    ("0", "9223372036854775807", "1", "5553", "68656c6c6f", "-"),
    ("0", "1", "0", "-", "-", "-"),
    ("0", "1", "0", "5553", "-", "bold:0:3"),
    ("0", "1", "0", "5553", "202020", "-"),
    ("0", "1", "0", "5553", "686920", "-"),
    ("0", "1", "0", "5553", "616263", "bold:0:1,italic:1:2"),
]

MK_SPECS = [
    # (hash, need_check, country, text, entities)
    ("0", "0", "-", "-", "-"),
    ("0", "1", "-", "-", "-"),
    ("7", "1", "4141", "6161", "-"),
    ("7", "0", "4141", "6161", "bold:0:2"),
]

UPD_SPECS = [
    # (lhs five tokens, rhs five tokens)
    (("7", "1", "4141", "6161", "bold:0:2"), ("7", "0", "4242", "6262", "italic:0:2")),
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4242", "6262", "-")),
    (("7", "1", "4141", "6161", "-"), ("7", "1", "4242", "6262", "-")),
    (("7", "1", "4141", "6161", "-"), ("8", "0", "4242", "6262", "-")),
    (("7", "1", "4141", "686920", "-"), ("7", "0", "4242", "686920", "-")),
    (("0", "0", "-", "-", "-"), ("7", "0", "4242", "6262", "-")),
]

EQ_SPECS = [
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4141", "6161", "-")),
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4242", "6161", "-")),
    (("7", "0", "4141", "6161", "-"), ("7", "0", "4141", "6262", "-")),
    (("7", "0", "4141", "6161", "bold:0:2"), ("7", "0", "4141", "6161", "italic:0:2")),
    (("7", "0", "4141", "6161", "-"), ("8", "0", "4141", "6161", "-")),
    (("7", "0", "4141", "6161", "-"), ("7", "1", "4141", "6161", "-")),
]

CASES = [
    ("factory", ["get " + " ".join(spec) for spec in FACTORY_SPECS]),
    ("getnull", ["getnull 0", "getnull 1"]),
    ("mk", ["mk " + " ".join(spec) for spec in MK_SPECS]),
    ("upd", ["upd " + " ".join(lhs) + " ;; " + " ".join(rhs) for lhs, rhs in UPD_SPECS]),
    ("eq", ["eq " + " ".join(lhs) + " ;; " + " ".join(rhs) for lhs, rhs in EQ_SPECS]),
    ("skips", ["# comment", "", "   # indented", "get 0 1 0 5553 61 -", "", "getnull 0"]),
]

EXPECTED_ROWS = {"factory": 10, "getnull": 2, "mk": 4, "upd": 6, "eq": 6, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

SELFTEST_CELLS = [
    (
        "factory",
        3,
        "get null=0 empty=0 need=0 hash=-5 country=5553 text=68656c6c6f ents=- "
        "obj=-1048184552 ocountry=5553 otext=68656c6c6f oent=0",
    ),
    (
        "factory",
        7,
        "get null=0 empty=0 need=0 hash=1 country=5553 text=- ents=- obj=-1048184552 "
        "ocountry=5553 otext=- oent=0",
    ),
    ("mk", 1, "mk null=0 empty=1 need=1 hash=0 country=- text=- ents=- obj=null"),
    ("upd", 0, "upd need=0 hash=7 country=4242 text=6262 ents=6:0:2"),
]

UNMEASURED = [
    "add_dependencies: only the private user set of Dependencies changes",
    "store_parse: the storer/parser templates are never instantiated here",
    "entity_kinds: only the six the shared grammar builds (bold/italic/underline/"
    "strikethrough/spoiler/code)",
    "hash_zero_need_true: the factory rejects hash == 0 and there is no other constructor",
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


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def decode_hex(value: str) -> bytes:
    return b"" if value == "-" else bytes.fromhex(value)


def copies(lhs, rhs) -> bool:
    # `need_check_ && !old.need_check_ && hash_ == old.hash_`
    return lhs[1] == "1" and rhs[1] == "0" and lhs[0] == rhs[0]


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

    # Prediction 1: `is_empty` is exactly `hash == 0` (the factory refuses a
    # zero hash, so every non-null factory row is non-empty).
    for index, (row, spec) in enumerate(zip(cpp_lines.get("mk", []), MK_SPECS)):
        if field(row, "empty") != ("1" if spec[0] == "0" else "0"):
            print(f"CHECK FAIL mk[{index}]: empty is not hash == 0 {row!r}")
            ok = False
    for index, row in enumerate(cpp_lines.get("factory", [])):
        if field(row, "null") == "1":
            continue
        if field(row, "empty") != "0":
            print(f"CHECK FAIL factory[{index}]: non-null factory row is empty {row!r}")
            ok = False

    # Prediction 2: the object getter is null iff `empty || need_check`.
    for name in ("factory", "mk"):
        for index, row in enumerate(cpp_lines.get(name, [])):
            if field(row, "null") == "1":
                continue
            should_be_null = field(row, "empty") == "1" or field(row, "need") == "1"
            if (field(row, "obj") == "null") != should_be_null:
                print(f"CHECK FAIL {name}[{index}]: object getter disagrees with empty/need {row!r}")
                ok = False
            if not should_be_null:
                if field(row, "ocountry") != field(row, "country") or field(row, "otext") != field(row, "text"):
                    print(f"CHECK FAIL {name}[{index}]: object fields differ from the model {row!r}")
                    ok = False

    # Prediction 3: `update_from` copies country/need only on the one
    # guard-passing combination.
    for index, (row, (lhs, rhs)) in enumerate(zip(cpp_lines.get("upd", []), UPD_SPECS)):
        copied = copies(lhs, rhs)
        expected_need = "0" if copied else lhs[1]
        expected_country = rhs[2] if copied else lhs[2]
        if field(row, "need") != expected_need:
            print(f"CHECK FAIL upd[{index}]: need is not {expected_need} {row!r}")
            ok = False
        if field(row, "country") != expected_country:
            print(f"CHECK FAIL upd[{index}]: country is not {expected_country} {row!r}")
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

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
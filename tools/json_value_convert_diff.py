"""Judge `td/telegram/JsonValue.cpp`'s two JSON converters.

    uv run python tools/json_value_convert_diff.py
    uv run python tools/json_value_convert_diff.py --selftest
    uv run python tools/json_value_convert_diff.py --fuzz --seeds 7,99,2026 --rows 2000

The face (`td/telegram/JsonValue.cpp:58-138`):

    convert_json_value_object(const tl_object_ptr<telegram_api::JSONValue> &)   wire -> td_api
    convert_json_value(td_api::object_ptr<td_api::JsonValue> &&)                td_api -> wire
    static convert_json_value_member(td_api::object_ptr<td_api::jsonObjectMember> &&)

`convert_json_value_object` `CHECK`s a non-null argument and copies every leaf:
a `jsonString` keeps its bytes verbatim (no UTF-8 check, no `clean_input_string`),
a `jsonNumber` keeps the same IEEE754 bit pattern, arrays/objects keep order and
duplicates. `convert_json_value` maps a null pointer to `jsonNull` and runs
`clean_input_string` (`td/telegram/misc.cpp:76-160`) on every string value and —
through `convert_json_value_member` — on every object key, clearing the string
when it fails (invalid UTF-8).

The oracle is `tools/fixtures/json_value_convert_probe.cpp` over the real
functions from libtdcore.a (no `Td`, no actor); it and the Rust probe
`rust/src/bin/json_value_convert_probe.rs` speak one script language:

    wire <spec>   build telegram_api::JSONValue, convert_json_value_object:
                  w2t json=<hex of get_json_string> dump=<dump of td_api value>
    tdo <spec>    build td_api::JsonValue, convert_json_value:
                  t2w dump=<dump of wire value>
    rt <spec>     td_api -> wire -> td_api:
                  rt before=<hex> after=<hex>        (get_json_string on both)
    tnull         convert_json_value(nullptr):        tnull dump=<dump>
    tnullelem     td_api jsonValueArray with one null element -> convert:
                  tnullelem dump=<dump>

Spec grammar (no whitespace inside a spec; HEX is lowercase hex bytes, HEX16 is
exactly 16 hex digits feeding a double's IEEE754 bit pattern):

    value := null | true | false | d:HEX16 | s:HEX | a[ list ] | o{ mlist }
    member := k:HEX ':' value

Dump grammar (identical on both sides, byte-exact, no JSON escaping):

    N | B0 | B1 | D<16 hex bits> | S<hex> | A[<dump>,...] | O{k<hex key>=<dump>,...}

Every row's numbers are compared as bit patterns in the dump and through the
`FixedDouble(value, 6)` spelling in `json=`/`before=`/`after=`, never as decimal
literals in the spec.

Criteria:

  (a) narration line by line over one concatenated corpus script (both
      directions, keys and values, controls, invalid UTF-8, the 35000-byte
      length boundary, nesting, duplicates, null);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) four abort pairs, one process each (`null_object`, `null_member`,
      `null_array_element`, `null_td_member`): the object `CHECK` is compared by
      "did the process die" plus the pre-abort stdout only, because the CHECK /
      panic text is stderr;
  (d) `--selftest`: 45 cells computed from the C++ source before the oracle was
      run (control -> space, `\\r` removed, `\\n` kept, DEL kept, U+2028
      removed, U+200E rewritten in a run, U+200D kept, invalid UTF-8 clearing
      the *whole* string,
      the same rule on keys, the 35000-byte truncation points, the wire
      direction not cleaning, duplicate/invalid keys through `get_json_string`,
      `tnull`/`tnullelem`);
  (e) `--fuzz [--seeds a,b,...] [--rows N]`: a deterministic random corpus
      driven through `fuzz_corpus.run_differential` (the oracle twice, the Rust
      side once).

Measured quirks (docs/facts.md), each predicted from the source and then
confirmed against the oracle: a control character becomes a space (`\\r` is
deleted and `\\n` is the one kept control); U+2028..U+202E and U+0333/U+033F/
U+034A are deleted, while U+200E/U+200F are outside that third-byte range and
survive the loop only to be rewritten by `replace_offending_characters`, which
turns all but the last member of a contiguous U+200E/U+200F run into U+200C;
DEL, BOM, U+00A0 and U+200D survive; an invalid UTF-8 string is cleared as a
whole (not byte by byte) and an invalid key becomes the empty key, the member
staying in the object; truncation stops at the first character end at or past
`35000 - 3`, so 35000/35001/35002 ASCII bytes give 34996, a multi-byte
character never gets split (it is dropped whole when it starts at 34996 and
kept whole when it starts at 34995), and the output can reach 34999; the wire
direction copies everything, so `get_json_string` is the first place invalid
UTF-8 shows up as `""` (and as a dropped member for keys); a number is printed
by `get_json_string` as the bare `FixedDouble(value, 6)` literal, without
quotes (`0.500000`, `inf`), unlike a string; `convert_json_value(nullptr)` is
`jsonNull` and an array element that is a null pointer becomes `jsonNull` in
place.

Five cells of the first pre-registration disagreed with the oracle and are
recorded here instead of being quietly rewritten.  Three were wrong semantic
predictions: a number's `json=` is unquoted (two cells expected `22...22`) and
U+200E alone survives (one cell expected it deleted).  Two were arithmetic
slips on my side: a 15-digit "0.5" bit pattern where the dump has 16 digits,
and a `rt` cell that forgot `get_json_string` escapes non-ASCII as `\\uXXXX`.
The cells below are the corrected, source-derived values, and each disputed
fact now has its own row.

UNMEASURED (printed on every run):

    unmeasured clean_input_string itself: another lane's subject (misc/text); here
    it is a fixture dependency, so a divergence would show up in every tdo row
    unmeasured get_json_string beyond JsonableJsonValue: the pretty/JsonRaw/
    VirtualJsonable paths and the LOG(ERROR) text for bad UTF-8 are not compared
    unmeasured json_decode side: get_json_value/get_input_json_value parse JSON
    text first and are not part of the two converters
    unmeasured jsonString bytes above U+10FFFF or overlong: check_utf8 rejects
    them before the string reaches clean_input_string, so only valid UTF-8 and
    invalid UTF-8 are distinguishable, not the invalid flavours
    unmeasured JsonableJsonValue's null-pointer arms: a td_api array element that
    is a nullptr would print `null` and a nullptr member would be skipped, but
    neither converter creates one; the hand-built null_member/null_td_member
    cases die on the converters' CHECK before get_json_string runs
"""

from __future__ import annotations

import argparse
import hashlib
import os
import random
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fuzz_corpus

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/json_value_convert_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/json_value_convert_probe.exe"
WORK = REPO / "work" / "json_value_convert"


def _run(hex_byte: str, count: int) -> str:
    return hex_byte * count


ASCII_35000 = _run("61", 35000)
ASCII_35001 = _run("61", 35001)
ASCII_35002 = _run("61", 35002)
ASCII_34997 = _run("61", 34997)
ASCII_34996 = _run("61", 34996)
ASCII_34995 = _run("61", 34995)
KEY_35000 = _run("62", 35000)
VALUE_35000 = _run("63", 35000)

# One command per line; every command prints exactly one output line.
CASES = [
    (
        "wire_scalars",
        [
            "wire null",
            "wire true",
            "wire false",
            "wire d:0000000000000000",
            "wire d:8000000000000000",
            "wire d:3fe0000000000000",
            "wire d:4004000000000000",
            "wire d:bffe666666666666",
            "wire d:7ff0000000000000",
            "wire d:fff0000000000000",
            "wire d:7ff8000000000000",
            "wire d:3e7ad7f29abcaf48",
            "wire d:7e37e43c8800759c",
        ],
    ),
    (
        "wire_strings",
        [
            "wire s:610162",
            "wire s:610d62",
            "wire s:610062",
            "wire s:61ff62",
            "wire s:",
            "wire s:225c0a0d09",
            "wire s:d0bf",
            "wire s:f09f9880",
            "wire s:617f62",
            "wire s:61e280a862",
        ],
    ),
    (
        "wire_struct",
        [
            "wire a[]",
            "wire o{}",
            "wire a[null,true,d:3ff0000000000000,s:61]",
            "wire o{k:61:s:31,k:61:s:32}",
            "wire o{k:61ff:s:78}",
            "wire o{k::a[s:62]}",
        ],
    ),
    (
        "tdo_clean_values",
        [
            "tdo s:610162",
            "tdo s:610d62",
            "tdo s:610a62",
            "tdo s:610962",
            "tdo s:610062",
            "tdo s:61e280a862",
            "tdo s:61ff62",
            "tdo s:617f62",
            "tdo s:e2808d",
            "tdo s:e2808e",
            "tdo s:ccb3",
            "tdo s:efbbbf",
            "tdo s:c2a0",
            "tdo s:610162e280a80d00",
            "tdo s:f09f9880",
            "tdo s:e2808ee2808e",
            "tdo s:e2808fe2808fe2808f",
            "tdo s:e2808ee2808de2808f",
        ],
    ),
    (
        "tdo_clean_keys",
        [
            "tdo o{k:610162:s:78}",
            "tdo o{k:61ff:s:78}",
            "tdo o{k:610d62:s:78}",
            "tdo o{k::s:78}",
        ],
    ),
    (
        "tdo_lengths",
        [
            "tdo s:" + ASCII_35000,
            "tdo s:" + ASCII_34997,
            "tdo s:" + ASCII_34996,
            "tdo s:" + ASCII_35001,
            "tdo s:" + ASCII_35002,
            "tdo o{k:" + KEY_35000 + ":s:78}",
            "tdo o{k:61:s:" + VALUE_35000 + "}",
            "tdo s:" + ASCII_34996 + "d0bf",
            "tdo s:" + ASCII_34995 + "d0bf",
            "tdo s:" + ASCII_34995 + "f09f9880",
        ],
    ),
    (
        "tdo_struct",
        [
            "tdo a[null,true,false,d:7ff8000000000000,s:610d62]",
            "tdo o{k:61:s:31,k:62:s:32}",
            "tdo a[]",
            "tdo o{}",
            "tdo o{k:61:a[o{k:62:s:630d}]}",
            "tdo o{k:610162:s:610d62}",
        ],
    ),
    (
        "rt_rows",
        [
            "rt s:610d62",
            "rt s:610162",
            "rt s:61ff62",
            "rt s:" + ASCII_35000,
            "rt o{k:610162:s:610d62}",
            "rt a[s:61,d:3ff0000000000000,true,null]",
            "rt s:61e280a862",
            "rt d:bff8000000000000",
            "rt s:e2808ee2808e",
            "rt s:6162",
        ],
    ),
    (
        "wire_lengths",
        [
            "wire s:" + ASCII_35000,
            "wire o{k:" + KEY_35000 + ":s:78}",
            "wire s:610d62",
        ],
    ),
    (
        "null_cases",
        [
            "tnull",
            "tnullelem",
        ],
    ),
]

CHECK_CASES = ["null_object", "null_member", "null_array_element", "null_td_member"]

# Hand-computed from JsonValue.cpp:58-138, misc.cpp:76-160, JsonBuilder.cpp:60-131
# and JsonBuilder.h:97-131 before the oracle ran: (case, line index inside the
# case, expected narration).
SELFTEST_CELLS = [
    ("wire_scalars", 0, "w2t json=6e756c6c dump=N"),
    ("wire_scalars", 1, "w2t json=74727565 dump=B1"),
    ("wire_scalars", 5, "w2t json=302e353030303030 dump=D3fe0000000000000"),
    ("wire_scalars", 8, "w2t json=696e66 dump=D7ff0000000000000"),
    ("wire_strings", 0, "w2t json=22615c75303030316222 dump=S610162"),
    ("wire_strings", 3, "w2t json=2222 dump=S61ff62"),
    ("wire_strings", 8, "w2t json=22617f6222 dump=S617f62"),
    ("wire_struct", 3, "w2t json=7b2261223a2231222c2261223a2232227d dump=O{k61=S31,k61=S32}"),
    ("wire_struct", 4, "w2t json=7b7d dump=O{k61ff=S78}"),
    ("tdo_clean_values", 0, "t2w dump=S612062"),
    ("tdo_clean_values", 1, "t2w dump=S6162"),
    ("tdo_clean_values", 2, "t2w dump=S610a62"),
    ("tdo_clean_values", 4, "t2w dump=S612062"),
    ("tdo_clean_values", 5, "t2w dump=S6162"),
    ("tdo_clean_values", 6, "t2w dump=S"),
    ("tdo_clean_values", 7, "t2w dump=S617f62"),
    ("tdo_clean_values", 8, "t2w dump=Se2808d"),
    ("tdo_clean_values", 9, "t2w dump=Se2808e"),
    ("tdo_clean_values", 3, "t2w dump=S612062"),
    ("tdo_clean_values", 10, "t2w dump=S"),
    ("tdo_clean_values", 11, "t2w dump=Sefbbbf"),
    ("tdo_clean_values", 12, "t2w dump=Sc2a0"),
    ("tdo_clean_values", 13, "t2w dump=S61206220"),
    ("tdo_clean_values", 15, "t2w dump=Se2808ce2808e"),
    ("tdo_clean_values", 16, "t2w dump=Se2808ce2808ce2808f"),
    ("tdo_clean_values", 17, "t2w dump=Se2808ee2808de2808f"),
    ("tdo_clean_keys", 0, "t2w dump=O{k612062=S78}"),
    ("tdo_clean_keys", 1, "t2w dump=O{k=S78}"),
    ("tdo_lengths", 0, "t2w dump=S" + _run("61", 34996)),
    ("tdo_lengths", 2, "t2w dump=S" + _run("61", 34996)),
    ("tdo_lengths", 3, "t2w dump=S" + _run("61", 34996)),
    ("tdo_lengths", 4, "t2w dump=S" + _run("61", 34996)),
    ("tdo_lengths", 5, "t2w dump=O{k" + _run("62", 34996) + "=S78}"),
    ("tdo_lengths", 6, "t2w dump=O{k61=S" + _run("63", 34996) + "}"),
    ("tdo_lengths", 7, "t2w dump=S" + _run("61", 34996)),
    ("tdo_lengths", 8, "t2w dump=S" + _run("61", 34995) + "d0bf"),
    ("tdo_lengths", 9, "t2w dump=S" + _run("61", 34995) + "f09f9880"),
    ("rt_rows", 0, "rt before=22615c726222 after=22616222"),
    ("rt_rows", 2, "rt before=2222 after=2222"),
    ("rt_rows", 8, "rt before=225c75323030655c753230306522 after=225c75323030635c753230306522"),
    ("rt_rows", 9, "rt before=22616222 after=22616222"),
    ("null_cases", 0, "tnull dump=N"),
    ("null_cases", 1, "tnullelem dump=A[N]"),
    ("wire_lengths", 2, "w2t json=22615c726222 dump=S610d62"),
    ("wire_lengths", 0, "w2t json=22" + _run("61", 35000) + "22 dump=S" + _run("61", 35000)),
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)


def run(exe: Path, script: Path, env: dict):
    proc = subprocess.run([str(exe), str(script)], capture_output=True, env=env)
    return proc.returncode, _lines(proc.stdout), proc.stderr


def run_check(exe: Path, case: str, env: dict):
    proc = subprocess.run([str(exe), "--check", case], capture_output=True, env=env)
    return proc.returncode, _lines(proc.stdout), proc.stderr


def _lines(stdout: bytes) -> list[bytes]:
    """One entry per output line, byte for byte (both probes end every line
    with a bare '\\n'; a trailing empty piece is not a line)."""
    if not stdout:
        return []
    lines = stdout.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    return lines


def _show(line: bytes) -> str:
    text = line[:120].decode("utf-8", "replace")
    return repr(text) + (f" ... ({len(line)} bytes)" if len(line) > 120 else "")


def compare_lines(name: str, cpp, rs) -> bool:
    for index, (a, b) in enumerate(zip(cpp, rs)):
        if a != b:
            print(f"DIFF {name} line {index + 1}: oracle={_show(a)} rust={_show(b)}")
            return False
    if len(cpp) != len(rs):
        print(f"DIFF {name}: oracle lines={len(cpp)} rust lines={len(rs)}")
        return False
    return True


def check_abort_pair(args, env) -> bool:
    for case in CHECK_CASES:
        cpp_rc, cpp_out, _ = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, _ = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {case}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            return False
        if cpp_out != rs_out:
            print(f"DIFF check {case} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            return False
        print(f"  check {case}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc})")
    return True


def selftest(cpp_lines: list[bytes], offsets: dict[str, int]) -> bool:
    ok = True
    for name, index, expected in SELFTEST_CELLS:
        position = offsets[name] + index
        if position >= len(cpp_lines):
            print(f"CHECK FAIL {name}[{index}]: missing line")
            ok = False
            continue
        if cpp_lines[position] != expected.encode():
            print(f"CHECK FAIL {name}[{index}]: oracle={_show(cpp_lines[position])} expected={_show(expected.encode())}")
            ok = False
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK")
    return ok


# --- `--fuzz`: the deterministic random corpus -----------------------------


def _fuzz_bytes(rng: random.Random) -> bytes:
    """Control bytes, both UTF-8 specials, invalid bytes, and — rarely — a
    length at the 35000-byte truncation boundary."""
    if rng.random() < 0.03:
        length = fuzz_corpus.between(rng, 34990, 35010)
        byte = int(rng.random() * 3) + 0x61
        return bytes([byte]) * length
    alphabet = b"ab\x00\x01\x07\x09\x0a\x0d\x1f\x7f\xc2\xa0\xcc\xb3\xe2\x80\xa8\x8e\xf0\x9f\x98\x80\xff\xfe"
    length = fuzz_corpus.between(rng, 0, 12)
    return bytes(alphabet[int(rng.random() * len(alphabet))] for _ in range(length))


def _fuzz_number(rng: random.Random, json_safe: bool) -> int:
    """A 64-bit pattern; `json_safe` keeps it finite because `get_json_string`
    prints NaN/inf through the stream's own spelling, which this lane only
    records on the fixed `wire_scalars` rows."""
    if rng.random() < 0.4:
        value = fuzz_corpus.pick(rng, [0.0, -0.0, 0.5, -1.9, 1e300, 1e-7])
        return struct.unpack(">Q", struct.pack(">d", value))[0]
    bits = int(rng.random() * 2**64)
    if json_safe:
        value = struct.unpack(">d", bits.to_bytes(8, "big"))[0]
        if value != value or value in (float("inf"), float("-inf")):
            return struct.unpack(">Q", struct.pack(">d", 1.0))[0]
    return bits


def _fuzz_value(rng: random.Random, depth: int, json_safe: bool) -> str:
    if depth > 0:
        roll = rng.random()
        if roll < 0.2:
            children = [_fuzz_value(rng, depth - 1, json_safe) for _ in range(fuzz_corpus.between(rng, 0, 3))]
            return "a[" + ",".join(children) + "]"
        if roll < 0.4:
            members = []
            for _ in range(fuzz_corpus.between(rng, 0, 3)):
                key = _fuzz_bytes(rng).hex()
                members.append(f"k:{key}:{_fuzz_value(rng, depth - 1, json_safe)}")
            return "o{" + ",".join(members) + "}"
    roll = rng.random()
    if roll < 0.25:
        return "null"
    if roll < 0.4:
        return "true" if rng.random() < 0.5 else "false"
    if roll < 0.65:
        return f"d:{_fuzz_number(rng, json_safe):016x}"
    return "s:" + _fuzz_bytes(rng).hex()


def _fuzz_line(rng: random.Random) -> str:
    command = fuzz_corpus.pick(rng, ["wire", "wire", "tdo", "tdo", "rt"])
    if command == "tdo":
        return "tdo " + _fuzz_value(rng, 3, False)
    return command + " " + _fuzz_value(rng, 3, True)


def run_fuzz(cpp: Path, rs: Path, seeds, rows: int) -> int:
    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")
    print_unmeasured()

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
        if cpp_rc != 0:
            print(f"FAIL fuzz seed={seed}: the oracle exited {cpp_rc}: {cpp_err[:200]!r}")
            return 1
        if len(cpp_out) != rows:
            print(f"FAIL fuzz seed={seed}: {rows} commands produced {len(cpp_out)} oracle lines")
            return 1
        if mismatch is not None:
            _, _, (rs_rc, rs_out, rs_err) = mismatch
            if cpp_rc != 0 or rs_rc != 0:
                print(f"FAIL fuzz seed={seed}: oracle exit={cpp_rc} rust exit={rs_rc} "
                      f"{cpp_err[:200]!r} {rs_err[:200]!r}")
                return 1
            for index, (a, b) in enumerate(zip(cpp_out, rs_out)):
                if a != b:
                    print(f"DIFF fuzz seed={seed} line {index + 1}: oracle={_show(a)} rust={_show(b)}")
                    return 1
            if len(cpp_out) != len(rs_out):
                print(f"DIFF fuzz seed={seed}: oracle lines={len(cpp_out)} rust lines={len(rs_out)}")
                return 1
            print(f"DIFF fuzz seed={seed}: the oracle and Rust answers differ but no line does")
            return 1
        print(f"FUZZ seed={seed} rows={rows} md5={digest}")

    print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={rows} mismatches=0")
    return 0


def print_unmeasured() -> None:
    print(
        "unmeasured clean_input_string itself: another lane's subject (misc/text); here it is a fixture "
        "dependency, so a divergence would show up in every tdo row"
    )
    print(
        "unmeasured get_json_string beyond JsonableJsonValue: the pretty/JsonRaw/VirtualJsonable paths and the "
        "LOG(ERROR) text for bad UTF-8 are not compared"
    )
    print(
        "unmeasured json_decode side: get_json_value/get_input_json_value parse JSON text first and are not part "
        "of the two converters"
    )
    print(
        "unmeasured jsonString bytes above U+10FFFF or overlong: check_utf8 rejects them before the string reaches "
        "clean_input_string, so only valid UTF-8 and invalid UTF-8 are distinguishable, not the invalid flavours"
    )
    print(
        "unmeasured JsonableJsonValue's null-pointer arms: a td_api array element that is a nullptr would print "
        "`null` and a nullptr member would be skipped, but neither converter creates one; the hand-built "
        "null_member/null_td_member cases die on the converters' CHECK before get_json_string runs"
    )


def main() -> int:
    disable_error_dialogs()
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--fuzz", action="store_true", help="run the deterministic random corpus instead")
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

    print_unmeasured()

    script_lines = []
    offsets = {}
    produced = 0
    for name, body in CASES:
        offsets[name] = produced
        script_lines.append(f"# {name}")
        script_lines.extend(body)
        produced += len(body)
    text = script_text(script_lines)

    digest = hashlib.md5(text.encode()).hexdigest()
    print(f"corpus md5={digest} lines={len(text.splitlines())}")

    scripts_dir = WORK / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for child in scripts_dir.iterdir():
        if child.is_file() and child.suffix == ".txt":
            child.unlink()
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
            print(f"FAIL: both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
            return 1
        if len(cpp_out) != produced:
            print(f"FAIL: {produced} commands produced {len(cpp_out)} oracle lines")
            return 1
        if not compare_lines("narration", cpp_out, rs_out):
            return 1
        print(f"  narration {produced} lines match")

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print("FLOOR FAIL: the oracle is not deterministic")
            return 1
        print("  floor: the oracle repeats itself")

        if not check_abort_pair(args, env):
            return 1

        if args.selftest and not selftest(cpp_out, offsets):
            return 1
    finally:
        if script.exists():
            script.unlink()

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={produced} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
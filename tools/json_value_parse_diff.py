"""Judge the parse/encode face of td/telegram/JsonValue.cpp.

    uv run python tools/json_value_parse_diff.py
    uv run python tools/json_value_parse_diff.py --selftest
    uv run python tools/json_value_parse_diff.py --fuzz --seeds 7,99,2026 --rows 2000

The oracle is `tools/fixtures/json_value_parse_probe.cpp` over the real
`td::get_json_value` / `td::get_input_json_value` / `td::get_json_string` from
`libtdcore.a` (no `Td`, no actor), which carry `td::json_decode`
(`tdutils/td/utils/JsonBuilder.cpp:296-440` + `JsonBuilder.h:585-596`),
`json_string_decode` (`JsonBuilder.cpp:138-227`), the encoder primitives
(`JsonBuilder.cpp:60-131`), `td::to_double` (`td/utils/misc.cpp:101-113`) and
`StringBuilder::operator<<(FixedDouble)` (`td/utils/StringBuilder.cpp:194-221`).

Commands (one per line, every command prints exactly one line):

    parse <hex|->   get_json_value(raw)          -> err | ok cls=<8 hex> json=<hex>
    input <hex|->   get_input_json_value(raw)    -> err | ok dump=<wire dump>
    str <spec>      build td_api::JsonValue, get_json_string
    strnull         get_json_string(nullptr)
    round <hex>     parse -> encode -> parse -> encode, print whether the two
                    encodings are byte-identical

`-` is the empty byte string. `err` is `code=<n> msg=<hex>`, so the error text
is compared byte for byte (`err code=0 msg=...` for every parse failure, because
`Status::Error(message)` defaults to code 0).

Criteria:

  (a) one concatenated corpus script, compared line by line against the Rust
      side: the number re-encoding table (`0`, `-0`, `0.1`, `1e5`, `1e-7`,
      `1e20`, a 30-digit integer, `1e400`, `1e-400`), the number *token* quirks
      the decoder accepts without being valid JSON (`1e`, `1e+`, `1.2.3`,
      `1-2`, `1e5e5`, `.5`, `-`, `.`), the string escape table (`\\" \\\\ \\/
      \\b \\f \\n \\r \\t`, `\\u00XX`, a surrogate pair, a lone surrogate, a bad
      `\\u12`, an unknown escape, a raw control byte, a raw 0xFF byte), the
      structural rows (empty array/object, three levels, duplicate keys, key
      order, an empty key, a trailing comma, an unquoted key, trailing garbage,
      empty input, whitespace only), the depth boundary (100/101/102), the error
      texts, the `str` specs (IEEE754 bit patterns for +-0, inf, -inf, nan, a
      denormal, 1e308; invalid-UTF-8 strings; object members with an invalid
      key; `strnull`) and the `input` cleaning rows;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells (the fixed 6-decimal re-encoding of
      `0.1`/`1e5`/`1e-7`/`1e20`, the `to_double` failbit and clamp rows, the
      depth boundary, duplicate keys and key order, the error texts, `strnull`,
      a bad-UTF-8 string, a bad-UTF-8 object key, an invalid key in `input`),
      each compared against the oracle's own narration;
  (d) `--fuzz [--seeds a,b,...] [--rows N]`: a deterministic random corpus
      (random JSON text - valid, truncated and byte-corrupted - plus random
      specs) driven through `fuzz_corpus.run_differential`, which runs the
      oracle twice (A/A floor) and the Rust side once.

What the corpus pins down (docs/facts.md):

  * a number is not a string: the decoder keeps the literal, `get_json_value`
    turns it into a double, and `get_json_string` prints
    `FixedDouble(value, 6)` = `std::fixed` with 6 decimals, so `1e5` comes back
    as `100000.000000`, `1e-7` as `0.000000` (sign kept: `-0.000000`),
    `3.14159265358979` as `3.141593`;
  * `to_double` is a `stringstream >>`: an `e` without digits fails the whole
    extraction, so `1e` is `0.0`, not `1.0`, while trailing garbage that cannot
    continue the number is left in the stream, so `1.2.3` is `1.2` and `1-2` is
    `1.0`; overflow is clamped by libstdc++ to `+-DBL_MAX` (not an infinity),
    which makes `1e400` print 309 digits, and underflow is the plain rounded
    value (`1e-320` keeps its denormal bits);
  * `DEFAULT_MAX_DEPTH = 100` counts the *decoded* value, so 101 nested arrays
    pass and 102 fail with `Too big object depth`;
  * `JsonObject` is a `vector<pair<Slice, JsonValue>>`, so duplicate keys and
    the key order survive both directions;
  * `get_json_string` encodes a non-UTF-8 string as `""` and drops an object
    member whose key is not UTF-8, while `get_input_json_value` runs
    `clean_input_string` instead (control bytes become spaces, `\\r` is removed,
    U+2028..U+202E are removed, invalid UTF-8 clears the string);
  * `\\u` decoding has no surrogate validation: a lone `\\uD800` becomes the
    three bytes `ed a0 80`, which is invalid UTF-8 and therefore prints as `""`;
  * the error texts are the decoder's own (`Unexpected symbol 'x'`,
    `Unexpected string end`, `Unexpected symbol while parsing JSON Array`,
    `Opening '"' expected`, `':' expected`, `\\u has less than 4 symbols`,
    `Invalid \\u -- not hex digit`, `Too big object depth`,
    `Expected string end`).

UNMEASURED (printed on every run):

    unmeasured LOG(ERROR): the invalid-UTF-8 diagnostics of `get_json_string`
    and `clean_input_string` go to stderr and are not compared, so their text
    is out of scope
    unmeasured clean_input_string length limit: the 35000-byte truncation
    branch is not in the corpus (it needs a >35 KB string and one row)
    unmeasured wire -> td_api direction: `convert_json_value_object` is the
    other entry point of this file and belongs to the json_value_convert lane
    unmeasured `round` second parse failure: it needs an encoding that is not
    JSON, and `to_double` clamps its overflow to DBL_MAX, so no text input can
    reach `inf`/`nan`; the branch is a guard, not a measured path
"""

from __future__ import annotations

import argparse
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
DEFAULT_CPP = "C:/projects/td/.td-probe/json_value_parse_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/json_value_parse_probe.exe"
WORK = REPO / "work" / "json_value_parse"

# Printed on every run, so an unmeasured corner can never pass for a measured one.
UNMEASURED = [
    "unmeasured LOG(ERROR): the invalid-UTF-8 diagnostics of `get_json_string` and "
    "`clean_input_string` go to stderr and are not compared, so their text is out of scope",
    "unmeasured clean_input_string length limit: the 35000-byte truncation branch is not in "
    "the corpus (it needs a >35 KB string and one row)",
    "unmeasured wire -> td_api direction: `convert_json_value_object` is the other entry point "
    "of this file and belongs to the json_value_convert lane",
    "unmeasured `round` second parse failure: it needs an encoding that is not JSON, and "
    "`to_double` clamps its overflow to DBL_MAX, so no text input can reach `inf`/`nan`; the "
    "branch is a guard, not a measured path",
]


def print_unmeasured() -> None:
    for line in UNMEASURED:
        print(line)


def nest(depth: int) -> bytes:
    """`depth` nested arrays around nothing."""
    return b"[" * depth + b"]" * depth


# A case is (command, payload). `payload=None` is the argument-less `strnull`;
# otherwise the line is `<command> <payload.hex()>` with `-` for the empty
# payload. Payloads are bytes, so the corpus can hold raw control and 0xFF bytes.
CASES = [
    (
        "numbers",
        [
            ("parse", b"0"),
            ("parse", b"-0"),
            ("parse", b"0.1"),
            ("parse", b"1"),
            ("parse", b"1.5"),
            ("parse", b"1e5"),
            ("parse", b"1E+5"),
            ("parse", b"-1e-7"),
            ("parse", b"1e-7"),
            ("parse", b"1e20"),
            ("parse", b"123456789012345678901234567890"),
            ("parse", b"3.14159265358979"),
            ("parse", b"1e400"),
            ("parse", b"1e-400"),
            ("parse", b"9" * 400),
            ("parse", b"1e-320"),
        ],
    ),
    (
        "number_tokens",
        [
            ("parse", b"1."),
            ("parse", b"01"),
            ("parse", b"1e"),
            ("parse", b"1e+"),
            ("parse", b"1.2.3"),
            ("parse", b"1-2"),
            ("parse", b"1e5e5"),
            ("parse", b".5"),
            ("parse", b"-"),
            ("parse", b"."),
        ],
    ),
    (
        "strings",
        [
            ("parse", b'"a\\"b"'),
            ("parse", b'"\\\\"'),
            ("parse", b'"\\/"'),
            ("parse", b'"\\b\\f\\n\\r\\t"'),
            ("parse", b'"\\u0041"'),
            ("parse", b'"\\uD83D\\uDE00"'),
            ("parse", b'"\\u00e9"'),
            ("parse", b'"\\uD800"'),
            ("parse", b'"\\uDC00"'),
            ("parse", b'"\\u2028"'),
            ("parse", b'"\\u0000"'),
            ("parse", b'"\\u12"'),
            ("parse", b'"\\q"'),
            ("parse", b'"a\x01b"'),
            ("parse", b'"a\xffb"'),
            ("parse", b'""'),
        ],
    ),
    (
        "structure",
        [
            ("parse", b"[]"),
            ("parse", b"{}"),
            ("parse", b"[[[]]]"),
            ("parse", b'{"a":1,"a":2}'),
            ("parse", b'{"b":1,"a":2}'),
            ("parse", b'{"":1}'),
            ("parse", b"[1,2,]"),
            ("parse", b'{"a":1,}'),
            ("parse", b"{a:1}"),
            ("parse", b"1 2"),
            ("parse", b"nulltrue"),
            ("parse", b""),
            ("parse", b"   "),
            ("parse", b'{"\\uD800":1}'),
            ("parse", b'"\\uDE00\\uD83D"'),
        ],
    ),
    (
        "depth",
        [
            ("parse", nest(100)),
            ("parse", nest(101)),
            ("parse", nest(102)),
        ],
    ),
    (
        "errors",
        [
            ("parse", b"[1"),
            ("parse", b'{"a":1'),
            ("parse", b'"abc'),
            ("parse", b"x"),
            ("parse", b"fals"),
            ("parse", b"tru"),
            ("parse", b"[1 2]"),
            ("parse", b'{"a":1 2}'),
            ("parse", b"[1]x"),
        ],
    ),
    (
        "str_specs",
        [
            ("str", b"d:0000000000000000"),
            ("str", b"d:8000000000000000"),
            ("str", b"d:7ff0000000000000"),
            ("str", b"d:fff0000000000000"),
            ("str", b"d:7ff8000000000000"),
            ("str", b"d:0000000000000001"),
            ("str", b"d:7fe1ccf385ebc8a0"),
            ("str", b"s:68656c6c6f"),
            ("str", b"s:"),
            ("str", b"s:ff"),
            ("str", b"s:610062"),
            ("str", b"s:d0bf"),
            ("str", b"s:e4bda0"),
            ("str", b"s:f09f9880"),
            ("str", b"s:e280a8"),
            ("str", b"a[null,true,false,a[s:6869]]"),
            ("str", b"o{k:6b6579:null}"),
            ("str", b"o{k:ff:null}"),
            ("str", b"o{k::s:}"),
            ("strnull", None),
        ],
    ),
    (
        "input",
        [
            ("input", b'"a\\u0001b"'),
            ("input", b'"a\\rb"'),
            ("input", b'"a\\u2028b"'),
            ("input", b'"\\uD800"'),
            ("input", b'{"a":1,"a":2}'),
            ("input", b"1e400"),
            ("input", b"1e-320"),
            ("input", b"-0"),
            ("input", b'{"\\uD800":1}'),
            ("input", b'"\\u2028"'),
        ],
    ),
    (
        "round",
        [
            ("round", b"0.1"),
            ("round", b"1e-7"),
            ("round", b"1e20"),
            ("round", b"1e400"),
            ("round", b"3.14159265358979"),
            ("round", b'{"a":1,"a":2}'),
            ("round", b"[1,[2]]"),
            ("round", b'"\\uD800"'),
        ],
    ),
]


def json_line(text: str) -> str:
    """`ok cls=<jsonValueNumber id> json=<hex>` for a number re-encoding."""
    return "ok cls=c3c0146f json=" + text.encode().hex()


def parsed_line(class_id: str, text: str) -> str:
    """`ok cls=<id> json=<hex>` for a non-number `parse` row."""
    return f"ok cls={class_id} json=" + text.encode().hex()


def str_line(text: str) -> str:
    """`ok json=<hex>` for the `str` / `strnull` commands."""
    return "ok json=" + text.encode().hex()


def err_line(message: str) -> str:
    return "err code=0 msg=" + message.encode().hex()


def dump_line(dump: str) -> str:
    return "ok dump=" + dump


# Hand-computed from the C++ source (JsonBuilder.cpp:60-131 for the encoder,
# 138-440 for the decoder, misc.cpp:101-113 for `to_double`,
# StringBuilder.cpp:194-221 for the fixed format) before the oracle was run:
# (group, line index inside the group, expected narration).
SELFTEST_CELLS = [
    ("numbers", 2, json_line("0.100000")),
    ("numbers", 5, json_line("100000.000000")),
    ("numbers", 6, json_line("100000.000000")),
    ("numbers", 8, json_line("0.000000")),
    ("numbers", 7, json_line("-0.000000")),
    ("numbers", 9, json_line("100000000000000000000.000000")),
    ("numbers", 11, json_line("3.141593")),
    ("numbers", 1, json_line("-0.000000")),
    ("numbers", 15, json_line("0.000000")),
    ("number_tokens", 2, json_line("0.000000")),
    ("number_tokens", 4, json_line("1.200000")),
    ("number_tokens", 5, json_line("1.000000")),
    ("number_tokens", 0, json_line("1.000000")),
    ("number_tokens", 8, json_line("0.000000")),
    ("strings", 7, parsed_line("5f3ebdb1", '""')),
    ("strings", 9, parsed_line("5f3ebdb1", '"\\u2028"')),
    ("strings", 11, err_line("\\u has less than 4 symbols")),
    ("strings", 12, parsed_line("5f3ebdb1", '"q"')),
    ("strings", 13, parsed_line("5f3ebdb1", '"a\\u0001b"')),
    ("strings", 14, parsed_line("5f3ebdb1", '""')),
    ("structure", 3, parsed_line("1f026a7a", '{"a":1.000000,"a":2.000000}')),
    ("structure", 4, parsed_line("1f026a7a", '{"b":1.000000,"a":2.000000}')),
    ("structure", 6, err_line("Unexpected symbol ']'")),
    ("structure", 7, err_line("Opening '\"' expected")),
    ("structure", 9, err_line("Expected string end")),
    ("structure", 11, err_line("Unexpected string end")),
    ("structure", 13, parsed_line("1f026a7a", "{}")),
    ("structure", 14, parsed_line("5f3ebdb1", '"\\uda00\\udc3d"')),
    ("depth", 1, "ok cls=f509b3b6 json=" + nest(101).hex()),
    ("depth", 2, err_line("Too big object depth")),
    ("errors", 3, err_line("Unexpected symbol 'x'")),
    ("errors", 4, err_line("Token starts with 'f' -- false expected")),
    ("errors", 6, err_line("Unexpected symbol while parsing JSON Array")),
    ("errors", 7, err_line("Unexpected symbol while parsing JSON Object")),
    ("errors", 2, err_line("Closing '\"' not found")),
    ("str_specs", 2, str_line("inf")),
    ("str_specs", 3, str_line("-inf")),
    ("str_specs", 4, str_line("nan")),
    ("str_specs", 1, str_line("-0.000000")),
    ("str_specs", 5, str_line("0.000000")),
    ("str_specs", 9, str_line('""')),
    ("str_specs", 10, str_line('"a\\u0000b"')),
    ("str_specs", 12, str_line('"\\u4f60"')),
    ("str_specs", 13, str_line('"\\ud83d\\ude00"')),
    ("str_specs", 17, str_line("{}")),
    ("str_specs", 19, str_line("null")),
    ("str_specs", 15, str_line('[null,true,false,["hi"]]')),
    ("str_specs", 16, str_line('{"key":null}')),
    ("input", 0, dump_line("str:612062")),
    ("input", 1, dump_line("str:6162")),
    ("input", 2, dump_line("str:6162")),
    ("input", 3, dump_line("str:-")),
    ("input", 4, dump_line("obj:{61=num:3ff0000000000000,61=num:4000000000000000}")),
    ("input", 5, dump_line("num:7fefffffffffffff")),
    ("input", 7, dump_line("num:8000000000000000")),
    ("input", 8, dump_line("obj:{-=num:3ff0000000000000}")),
    ("input", 9, dump_line("str:-")),
    (
        "round",
        4,
        "ok same=1 e1=" + "3.141593".encode().hex() + " e2=" + "3.141593".encode().hex(),
    ),
]


def script_line(command: str, payload) -> str:
    if payload is None:
        return command
    if command == "str":
        # a spec is ASCII and goes out verbatim; every other payload is hex
        return f"str {payload.decode('ascii')}"
    return f"{command} {payload.hex() if payload else '-'}"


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


def selftest(cpp_lines: list[str], offsets: dict[str, int]) -> bool:
    ok = True
    for name, index, expected in SELFTEST_CELLS:
        position = offsets[name] + index
        if position >= len(cpp_lines):
            print(f"CHECK FAIL {name}[{index}]: missing line")
            ok = False
            continue
        if cpp_lines[position] != expected:
            print(f"CHECK FAIL {name}[{index}]: oracle={cpp_lines[position]!r} expected={expected!r}")
            ok = False
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK")
    return ok


# --- `--fuzz`: the deterministic random corpus ------------------------------


def _fuzz_number(rng: random.Random) -> bytes:
    """A JSON number literal: plain integers, fractions and exponents, with the
    token shapes the decoder accepts but JSON does not (`1.`, `.5`, `1e`)."""
    roll = rng.random()
    if roll < 0.30:
        length = fuzz_corpus.between(rng, 1, 24)
        return bytes(0x30 + int(rng.random() * 10) for _ in range(length))
    if roll < 0.45:
        return fuzz_corpus.pick(rng, [b"1e", b"1e+", b"1.", b".", b"-", b"+", b"1.2.3", b"1-2", b"1e5e5", b"0.0.0"])
    sign = fuzz_corpus.pick(rng, [b"", b"-", b"+", b"--"])
    digits = bytes(0x30 + int(rng.random() * 10) for _ in range(fuzz_corpus.between(rng, 0, 8)))
    fraction = b"" if rng.random() < 0.5 else b"." + bytes(0x30 + int(rng.random() * 10) for _ in range(fuzz_corpus.between(rng, 0, 6)))
    exponent = b""
    if rng.random() < 0.5:
        exponent = fuzz_corpus.pick(rng, [b"e", b"E"]) + fuzz_corpus.pick(rng, [b"", b"-", b"+", b"00"]) + bytes(
            0x30 + int(rng.random() * 10) for _ in range(fuzz_corpus.between(rng, 0, 3))
        )
    return sign + digits + fraction + exponent


def _fuzz_string(rng: random.Random) -> bytes:
    """A JSON string body: the escape table, raw bytes, invalid UTF-8 and lone
    surrogates, so `check_utf8` and `clean_input_string` both get exercised."""
    pieces = []
    for _ in range(fuzz_corpus.between(rng, 0, 6)):
        roll = rng.random()
        if roll < 0.35:
            pieces.append(
                fuzz_corpus.pick(rng, [b'\\"', b"\\\\", b"\\/", b"\\b", b"\\f", b"\\n", b"\\r", b"\\t", b"\\q"])
            )
        elif roll < 0.55:
            pieces.append(
                fuzz_corpus.pick(
                    rng,
                    [
                        b"\\u0041",
                        b"\\u00e9",
                        b"\\u2028",
                        b"\\u0000",
                        b"\\uD800",
                        b"\\uDC00",
                        b"\\uD83D\\uDE00",
                        b"\\u12",
                        b"\\uZZZZ",
                    ],
                )
            )
        elif roll < 0.75:
            pieces.append(bytes([int(rng.random() * 256)]))
        elif roll < 0.90:
            pieces.append(bytes(0x20 + int(rng.random() * 95) for _ in range(fuzz_corpus.between(rng, 1, 5))))
        else:
            pieces.append(fuzz_corpus.pick(rng, [b"\xd0\xbf", b"\xe4\xbd\xa0", b"\xf0\x9f\x98\x80", b"\xcc\xb3"]))
    return b'"' + b"".join(pieces) + b'"'


def _fuzz_json(rng: random.Random, depth: int) -> bytes:
    roll = rng.random()
    if depth <= 0 or roll < 0.25:
        return fuzz_corpus.pick(rng, [b"null", b"true", b"false", _fuzz_number(rng), _fuzz_string(rng)])
    if roll < 0.65:
        count = fuzz_corpus.between(rng, 0, 4)
        return b"[" + b",".join(_fuzz_json(rng, depth - 1) for _ in range(count)) + b"]"
    count = fuzz_corpus.between(rng, 0, 4)
    members = []
    for _ in range(count):
        key = fuzz_corpus.pick(rng, [b'"a"', b'"b"', b'""', _fuzz_string(rng)])
        members.append(key + b":" + _fuzz_json(rng, depth - 1))
    return b"{" + b",".join(members) + b"}"


def _fuzz_payload(rng: random.Random) -> bytes:
    """A JSON text: valid, then truncated or byte-corrupted, and sometimes a
    deliberately too-deep array."""
    roll = rng.random()
    if roll < 0.08:
        return nest(fuzz_corpus.between(rng, 95, 105))
    text = _fuzz_json(rng, fuzz_corpus.between(rng, 0, 4))
    roll = rng.random()
    if roll < 0.15 and text:
        text = text[: int(rng.random() * len(text))]
    elif roll < 0.30 and text:
        position = min(int(rng.random() * len(text)), len(text) - 1)
        text = text[:position] + bytes([int(rng.random() * 256)]) + text[position + 1 :]
    elif roll < 0.40:
        text = text + bytes([int(rng.random() * 256)])
    return text


def _fuzz_spec(rng: random.Random) -> bytes:
    roll = rng.random()
    if roll < 0.2:
        return b"d:" + f"{int(rng.random() * 2**64):016x}".encode()
    if roll < 0.4:
        return b"d:" + fuzz_corpus.pick(
            rng, [b"7ff0000000000000", b"fff0000000000000", b"7ff8000000000000", b"0000000000000001", b"8000000000000000"]
        )
    if roll < 0.7:
        length = fuzz_corpus.between(rng, 0, 8)
        return b"s:" + bytes(int(rng.random() * 256) for _ in range(length)).hex().encode()
    if roll < 0.9:
        return b"s:" + fuzz_corpus.pick(rng, [b"", b"61", b"ff", b"d0bf", b"e280a8", b"610062", b"f09f9880"])
    return b"o{k:6b6579:a[null," + _fuzz_spec(rng) + b"]}"


def _fuzz_line(rng: random.Random) -> bytes:
    kind = fuzz_corpus.pick(rng, ["parse", "parse", "parse", "input", "input", "str", "strnull", "round"])
    if kind == "strnull":
        return b"strnull"
    if kind == "str":
        return b"str " + _fuzz_spec(rng)
    payload = _fuzz_payload(rng)
    return kind.encode() + b" " + (payload.hex().encode() if payload else b"-")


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
        text = b"\n".join([f"# fuzz seed={seed} rows={rows} from random.Random({seed})".encode()] + lines) + b"\n"
        script = scripts_dir / f"fuzz_{seed}.txt"
        script.write_bytes(text)
        digest = fuzz_corpus.corpus_md5([text])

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
            for index, (a, b) in enumerate(zip(cpp_out, rs_out)):
                if a != b:
                    print(f"DIFF fuzz seed={seed} line {index + 1}: oracle={a!r} rust={b!r}")
                    return 1
            if len(cpp_out) != len(rs_out):
                print(f"DIFF fuzz seed={seed}: oracle lines={len(cpp_out)} rust lines={len(rs_out)}")
                return 1
            print(f"DIFF fuzz seed={seed}: the oracle and Rust answers differ but no line does")
            return 1
        if cpp_rc != 0:
            print(f"FAIL fuzz seed={seed}: the oracle exited {cpp_rc}: {cpp_err!r}")
            return 1
        if len(cpp_out) != rows:
            print(f"FAIL fuzz seed={seed}: {rows} commands produced {len(cpp_out)} oracle lines")
            return 1
        print(f"FUZZ seed={seed} rows={rows} md5={digest}")

    print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={rows} mismatches=0")
    return 0


def main() -> int:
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
        script_lines.extend(script_line(command, payload) for command, payload in body)
        produced += len(body)
    text = "\n".join(script_lines) + "\n"

    import hashlib

    digest = hashlib.md5(text.encode()).hexdigest()
    print(f"corpus md5={digest} lines={produced}")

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

        if args.selftest and not selftest(cpp_out, offsets):
            return 1
    finally:
        if script.exists():
            script.unlink()

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks=0 lines={produced} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
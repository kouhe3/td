"""Judge the five `get_json_value_*` accessors (td/telegram/JsonValue.cpp:199-246).

    uv run python tools/json_value_accessors_diff.py
    uv run python tools/json_value_accessors_diff.py --selftest
    uv run python tools/json_value_accessors_diff.py --fuzz --seeds 7,99,2026 --rows 2000

The oracle is `tools/fixtures/json_value_accessors_probe.cpp` over the real
`td::get_json_value_bool/int/long/double/string` from `libtdcore.a` (no `Td`, no
actor). Each accessor `CHECK`s a non-null `object_ptr` and then dispatches on
`get_id()`; a type miss returns the accessor's default and logs on stderr.

The probe builds one `telegram_api::JSONValue` per command and runs all five
accessors on a fresh copy of it, printing

    bv=<0|1> iv=<int32> lv=<int64> dv=<16 hex digits> sv=<hex|->

`dv` is the returned double's IEEE754 bit pattern, so `-0.0`, `inf`, NaN
payloads and denormals are compared bit for bit rather than through a decimal
round trip; `sv` is the returned string byte for byte, which keeps invalid
UTF-8 and embedded NULs visible. `-` is the empty string.

Criteria:

  (a) narration line by line over one concatenated corpus script: the type
      matrix (bool / number / string / array / object x five accessors), the
      `_int` truncation rows (`1.9`, `-1.9`, `0.5`, `-0.5`, `2.5`, `-2.5`,
      2^31-1, -2^31), the `_long` rows (2^53, 2^62, -2^62), the `_double` rows
      (+-0.0, +-inf, NaN, the smallest denormal), the `_long` string arm through
      `to_integer<int64>`, and `_string`'s raw bytes;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) five abort pairs, one process per case (`null_bool`, `null_int`,
      `null_long`, `null_double`, `null_string`): a null `object_ptr` must die on
      both sides at the accessor's `CHECK`, compared by exit status and
      pre-abort stdout only -- the CHECK/panic text is stderr;
  (d) `--selftest`: 22 cells computed from the C++ source before the oracle was
      run (the `_int` truncations, the type-miss defaults, `to_integer`'s
      handling of `"12abc"`, `" 12"`, `"+12"`, `"0x10"`, `"12.5"`, the empty
      string, an embedded NUL, invalid UTF-8, and the int64 overflow wrap), each
      compared against the oracle's own narrations;
  (e) `--fuzz [--seeds a,b,...] [--rows N]`: a deterministic random corpus
      (random constructor + random bit patterns / random string bytes) driven
      through `fuzz_corpus.run_differential`, which runs the oracle twice (A/A
      floor) and the Rust side once.

What the corpus pins down (docs/facts.md F387):

  * `_int` truncates toward zero (`1.9 -> 1`, `-1.9 -> -1`, `0.5 -> 0`,
    `2.5 -> 2`) and returns the plain `static_cast<int32>`;
  * `_long` first tries the *string* arm: `to_integer<int64>` takes an optional
    `-` and then as many digits as are there, ignoring the rest, so `"12abc"`
    and `"12.5"` are `12`, `"12\\0"` is `12`, `"12\\xff"` is `12`, while `" 12"`,
    `"+12"`, `"0x10"`, `"AB"`, `"\\xff"`, `"a\\0b"` are `0`; the magnitude wraps
    in uint64 and is two's-complement negated above INT64_MAX, which makes
    `"9999999999999999999999"` = `1864712049423024127` (22 nines mod 2^64),
    `"9223372036854775808"` and `"-9223372036854775808"` = INT64_MIN,
    `"-18446744073709551616"` = 0 and both `"18446744073709551617"` and
    `"-18446744073709551615"` = 1;
  * a type miss returns `false` / `0` / `0` / `0.0` / `""` -- the one place
    where a miss and a hit are indistinguishable is `_string` on an empty
    string versus on a non-string (`sv=-` either way) and `_bool` on
    `jsonBool(false)` versus on a non-bool (`bv=0`);
  * `_string` moves the bytes out without any UTF-8 check (`ff`, `610062`,
    `3132ff` come back unchanged);
  * `_double` returns the stored double untouched, so every bit pattern in
    `dv` equals the one the command built.

Measured quirk: `_int` and `_long`'s number arm `static_cast` a double that is
NaN or outside the target range, which is UB; this build compiles it to
`cvttsd2si`, whose result is the INT32_MIN / INT64_MIN sentinel. The corpus
records that sentinel on the `inf`, `-inf`, NaN, 2^53, 2^62 and -2^62 rows, and
the Rust side spells it out because Rust's `as` saturates instead. A double
just past 2^31 is deliberately *not* a row: it reaches the same sentinel and
would only re-measure UB.

UNMEASURED (printed on every run):

    unmeasured _int past int32: `2^31` and neighbours convert out of range (UB);
    the lane records only the compiled `cvttsd2si` sentinel, measured on the
    inf/NaN/2^53/2^62 rows
    unmeasured jsonValueNull as a value: not in the probe's grammar (only the
    null *pointer* is measured); it would take the same type-miss arms as
    `arr`/`obj`
    unmeasured LOG(ERROR): the miss diagnostics go to stderr and are not
    compared, so the message text, name and object dump are out of scope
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
DEFAULT_CPP = "C:/projects/td/.td-probe/json_value_accessors_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/json_value_accessors_probe.exe"
WORK = REPO / "work" / "json_value_accessors"

# One command per line; every command prints exactly one output line.
CASES = [
    (
        "types",
        [
            "bool 1",
            "bool 0",
            "bits 3ff0000000000000",  # 1.0: the number arm of _int/_long
            "str 4142",  # "AB": _long's string arm, to_integer("AB") == 0
            "arr",
            "obj",
        ],
    ),
    (
        "int_trunc",
        [
            "bits 3ffe666666666666",  # 1.9
            "bits bffe666666666666",  # -1.9
            "bits 3fe0000000000000",  # 0.5
            "bits bfe0000000000000",  # -0.5
            "bits 4004000000000000",  # 2.5
            "bits c004000000000000",  # -2.5
        ],
    ),
    (
        "int_edge",
        [
            "bits 41dfffffffc00000",  # 2^31-1
            "bits c1e0000000000000",  # -2^31
            "bits 4340000000000000",  # 2^53
            "bits 43d0000000000000",  # 2^62
            "bits c3d0000000000000",  # -2^62
        ],
    ),
    (
        "double_bits",
        [
            "bits 0000000000000000",  # +0.0
            "bits 8000000000000000",  # -0.0
            "bits 7ff0000000000000",  # +inf
            "bits fff0000000000000",  # -inf
            "bits 7ff8000000000000",  # quiet NaN
            "bits 0000000000000001",  # smallest denormal
        ],
    ),
    (
        "string_numbers",
        [
            "str 30",  # "0"
            "str 2d31",  # "-1"
            "str 3132",  # "12"
            "str 3132616263",  # "12abc"
            "str 203132",  # " 12"
            "str 2b3132",  # "+12"
            "str 30783130",  # "0x10"
            "str 31322e35",  # "12.5"
            "str 39393939393939393939393939393939393939393939",  # 22 nines
            "str -",  # empty
            "str 00",  # "\0"
            "str 313200",  # "12\0"
            "str 32313437343833363438",  # "2147483648": a long, not an int
            "str 39323233333732303336383534373735383038",  # "9223372036854775808"
            "str 2d39323233333732303336383534373735383038",  # "-9223372036854775808"
            "str 2d3138343436373434303733373039353531363136",  # "-18446744073709551616"
            "str 3138343436373434303733373039353531363137",  # "18446744073709551617"
            "str 2d3138343436373434303733373039353531363135",  # "-18446744073709551615"
        ],
    ),
    (
        "string_bytes",
        [
            "str 4142",  # "AB", ASCII
            "str d0bf",  # "п", valid non-ASCII UTF-8
            "str ff",  # invalid UTF-8, moved out verbatim
            "str 610062",  # "a\0b"
            "str 3132ff",  # "12\xff": digits then a non-digit byte
        ],
    ),
]

CHECK_CASES = ["null_bool", "null_int", "null_long", "null_double", "null_string"]

# Hand-computed from JsonValue.cpp:199-246 plus misc.h:157-182 before the
# oracle ran: (case, line index inside the case, expected narration).
SELFTEST_CELLS = [
    ("types", 0, "bv=1 iv=0 lv=0 dv=0000000000000000 sv=-"),
    ("types", 1, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=-"),
    ("types", 2, "bv=0 iv=1 lv=1 dv=3ff0000000000000 sv=-"),
    ("types", 3, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=4142"),
    ("types", 4, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=-"),
    ("types", 5, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=-"),
    ("int_trunc", 0, "bv=0 iv=1 lv=1 dv=3ffe666666666666 sv=-"),
    ("int_trunc", 1, "bv=0 iv=-1 lv=-1 dv=bffe666666666666 sv=-"),
    ("int_trunc", 2, "bv=0 iv=0 lv=0 dv=3fe0000000000000 sv=-"),
    ("int_trunc", 3, "bv=0 iv=0 lv=0 dv=bfe0000000000000 sv=-"),
    ("int_trunc", 4, "bv=0 iv=2 lv=2 dv=4004000000000000 sv=-"),
    ("int_trunc", 5, "bv=0 iv=-2 lv=-2 dv=c004000000000000 sv=-"),
    ("int_edge", 0, "bv=0 iv=2147483647 lv=2147483647 dv=41dfffffffc00000 sv=-"),
    ("int_edge", 1, "bv=0 iv=-2147483648 lv=-2147483648 dv=c1e0000000000000 sv=-"),
    ("int_edge", 2, "bv=0 iv=-2147483648 lv=9007199254740992 dv=4340000000000000 sv=-"),
    ("int_edge", 3, "bv=0 iv=-2147483648 lv=4611686018427387904 dv=43d0000000000000 sv=-"),
    ("int_edge", 4, "bv=0 iv=-2147483648 lv=-4611686018427387904 dv=c3d0000000000000 sv=-"),
    ("double_bits", 1, "bv=0 iv=0 lv=0 dv=8000000000000000 sv=-"),
    ("double_bits", 2, "bv=0 iv=-2147483648 lv=-9223372036854775808 dv=7ff0000000000000 sv=-"),
    ("double_bits", 5, "bv=0 iv=0 lv=0 dv=0000000000000001 sv=-"),
    ("string_numbers", 3, "bv=0 iv=0 lv=12 dv=0000000000000000 sv=3132616263"),
    ("string_numbers", 4, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=203132"),
    ("string_numbers", 8, "bv=0 iv=0 lv=1864712049423024127 dv=0000000000000000 sv=39393939393939393939393939393939393939393939"),
    ("string_numbers", 9, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=-"),
    ("string_numbers", 11, "bv=0 iv=0 lv=12 dv=0000000000000000 sv=313200"),
    ("string_numbers", 12, "bv=0 iv=0 lv=2147483648 dv=0000000000000000 sv=32313437343833363438"),
    ("string_numbers", 13, "bv=0 iv=0 lv=-9223372036854775808 dv=0000000000000000 sv=39323233333732303336383534373735383038"),
    ("string_numbers", 16, "bv=0 iv=0 lv=1 dv=0000000000000000 sv=3138343436373434303733373039353531363137"),
    ("string_bytes", 1, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=d0bf"),
    ("string_bytes", 2, "bv=0 iv=0 lv=0 dv=0000000000000000 sv=ff"),
    ("string_bytes", 4, "bv=0 iv=0 lv=12 dv=0000000000000000 sv=3132ff"),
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


# --- `--fuzz`: the deterministic random corpus -----------------------------


def _fuzz_double(rng: random.Random) -> float:
    """A random bit pattern; a third of the rows keep a small magnitude so the
    int32 boundary and the truncation tail get hit, the rest is anything
    (NaN, infinities, denormals included)."""
    import struct

    roll = rng.random()
    if roll < 0.35:
        magnitude = int(rng.random() * 5) + 1  # 1 .. 5
        fraction = rng.random()
        bits = struct.unpack("<Q", struct.pack("<d", magnitude + fraction))[0]
        if rng.random() < 0.5:
            bits |= 1 << 63
    elif roll < 0.55:
        magnitude = int(rng.random() * 2**31)
        bits = struct.unpack("<Q", struct.pack("<d", float(magnitude)))[0]
        if rng.random() < 0.5:
            bits |= 1 << 63
    else:
        bits = int(rng.random() * 2**64) & ((1 << 64) - 1)
    return bits


def _fuzz_string(rng: random.Random) -> bytes:
    """Digits, a sign, NULs, invalid UTF-8 tails and letters, so `to_integer`
    walks the whole prefix/digit/wrap space (long digit runs included)."""
    roll = rng.random()
    if roll < 0.25:
        length = fuzz_corpus.between(rng, 1, 24)
        return bytes(0x30 + int(rng.random() * 10) for _ in range(length))
    if roll < 0.45:
        length = fuzz_corpus.between(rng, 0, 8)
        body = bytes(int(rng.random() * 256) for _ in range(length))
        return body
    alphabet = b"0123456789-+ \x00.xabc\xff\xd0\xbf\t"
    length = fuzz_corpus.between(rng, 0, 10)
    return bytes(alphabet[int(rng.random() * len(alphabet))] for _ in range(length))


def _fuzz_line(rng: random.Random) -> str:
    kind = fuzz_corpus.pick(rng, ["bool", "bits", "str", "arr", "obj"])
    if kind == "bool":
        return f"bool {int(rng.random() < 0.5)}"
    if kind == "bits":
        return f"bits {_fuzz_double(rng):016x}"
    if kind == "str":
        data = _fuzz_string(rng)
        return "str " + (data.hex() if data else "-")
    return kind


def run_fuzz(cpp: Path, rs: Path, seeds, rows: int) -> int:
    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")
    print(
        "unmeasured _int past int32: `2^31` and neighbours convert out of range (UB); the lane records only "
        "the compiled `cvttsd2si` sentinel, measured on the inf/NaN/2^53/2^62 rows"
    )
    print(
        "unmeasured jsonValueNull as a value: not in the probe's grammar (only the null *pointer* is "
        "measured); it would take the same type-miss arms as `arr`/`obj`"
    )
    print(
        "unmeasured LOG(ERROR): the miss diagnostics go to stderr and are not compared, so the message "
        "text, name and object dump are out of scope"
    )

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
            for index, (a, b) in enumerate(zip(cpp_out, rs_out)):
                if a != b:
                    print(f"DIFF fuzz seed={seed} line {index + 1}: oracle={a!r} rust={b!r}")
                    return 1
            if len(cpp_out) != len(rs_out):
                print(f"DIFF fuzz seed={seed}: oracle lines={len(cpp_out)} rust lines={len(rs_out)}")
                return 1
            print(f"DIFF fuzz seed={seed}: the oracle and Rust answers differ but no line does")
            return 1
        print(f"FUZZ seed={seed} rows={rows} md5={digest}")

    print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={rows} mismatches=0")
    return 0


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

    script_lines = []
    offsets = {}
    produced = 0
    for name, body in CASES:
        offsets[name] = produced
        script_lines.append(f"# {name}")
        script_lines.extend(body)
        produced += len(body)
    text = script_text(script_lines)
    print(f"unmeasured _int past int32: `2^31` and neighbours convert out of range (UB); the lane records only "
          f"the compiled `cvttsd2si` sentinel, measured on the inf/NaN/2^53/2^62 rows")
    print(f"unmeasured jsonValueNull as a value: not in the probe's grammar (only the null *pointer* is "
          f"measured); it would take the same type-miss arms as `arr`/`obj`")
    print(f"unmeasured LOG(ERROR): the miss diagnostics go to stderr and are not compared, so the message "
          f"text, name and object dump are out of scope")
    import hashlib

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
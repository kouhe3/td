"""Judge `td/telegram/GroupCallJoinParameters.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/group_call_join_parameters_diff.py
    uv run python tools/group_call_join_parameters_diff.py --selftest

The oracle is `tools/fixtures/group_call_join_parameters_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is the pure function
`get_group_call_join_parameters(td_api::object_ptr<td_api::groupCallJoinParameters> &&,
bool allow_empty)` and its exact branch order:

  1. null `parameters` -> `400 "Join parameters must be non-empty"` only when
     `!allow_empty`; with `allow_empty` an all-default success;
  2. otherwise `clean_input_string(payload)` mutates the payload IN PLACE and
     returns false for invalid UTF-8 -> `400 "Strings must be encoded in
     UTF-8"`, whatever `allow_empty` is;
  3. THEN `payload.empty() || audio_source_id == 0` -> with `!allow_empty` the
     same `400 "Join parameters must be non-empty"`, with `allow_empty` an
     all-default success (the payload is dropped, not echoed);
  4. otherwise the four fields are copied: the CLEANED payload,
     `audio_source_`, `is_muted_`, `is_my_video_enabled_`.

Criteria:

  (a) narration line by line: `gjp <hex payload> <audio i32> <muted> <video>
      <allow>` prints `gjp ok=1 payload=<hex> audio=<v> muted=<0|1>
      video=<0|1>` or `gjp err code=<c> msg=<text>`; `gjpnull <allow>` drives
      the null path. The corpus covers the copied-field success (`hello`, a
      negative and an INT32_MAX source id, non-ASCII), payloads that cleaning
      rewrites but keeps non-empty (control bytes -> ' ', '\r' dropped,
      U+200E/U+200F folded, U+0333 removed, NUL -> ' ', '\n' kept), the empty
      payload, `audio_source_id == 0` with a non-empty payload, payloads made
      empty BY CLEANING ('\r' only, U+2028/U+202E only, U+0333 only), the null
      pointer, invalid UTF-8 (bare, appended, truncated, a lone continuation
      byte, and mixed with a '\r'), each of the empty-ish paths under
      `allow=1`, and comment/blank lines;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells for every branch -- the two error
      texts on all four error paths, the `allow=1` all-default successes (the
      dropped payload included), and the cleaning-before-emptiness order -- plus
      three derived predictions: every error carries code 400 and the text
      the *payload's* UTF-8 validity dictates (so a '\\r'-only payload is the
      emptiness error, while an invalid payload is the UTF-8 error even with
      `audio_source_id == 0` and `allow=1`); every `allow=1` row with valid
      UTF-8 succeeds; and every success is all-or-nothing (an empty payload
      comes with three zero fields, a non-empty one copies all three).

`--check` cases: **none**. The function only ever returns a `Status`: there is
no CHECK/UNREACHABLE on any reachable path, so there is no abort pair to
compare and the channel is deliberately empty in the instrument.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/group_call_join_parameters_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/group_call_join_parameters_probe.exe"
WORK = REPO / "work" / "group_call_join_parameters"

INT32_MAX = 2147483647
INT32_MIN = -2147483648

EMPTY_ERROR = "Join parameters must be non-empty"
UTF8_ERROR = "Strings must be encoded in UTF-8"

# Groups of `gjp`/`gjpnull` rows. `-` is the empty payload.
CASES = [
    (
        "success_basic",
        [
            # copied fields: payload verbatim, the three flags verbatim
            "gjp 68656c6c6f 7 1 0 0",
            "gjp 68656c6c6f 7 0 1 0",
            f"gjp 6162 {INT32_MAX} 1 1 0",
            f"gjp 6162 {INT32_MIN} 0 0 0",
            # non-ASCII payload of one code point
            "gjp c3a9 5 1 0 0",
        ],
    ),
    (
        "cleaning_keeps",
        [
            # control byte -> ' '
            "gjp 01 7 0 0 0",
            "gjp 0102 7 0 0 0",
            # '\r' is dropped, the neighbours stay
            "gjp 610d62 7 0 0 0",
            # U+200E U+200F -> the first folds into U+200C
            "gjp e2808ee2808f 7 0 0 0",
            # U+0333 removed between two ASCII bytes
            "gjp 61ccb362 7 0 0 0",
            # '\n' is the one control byte that survives as itself
            "gjp 0a 7 0 0 0",
            # NUL -> ' '
            "gjp 61006266 9 1 1 0",
        ],
    ),
    (
        "empty_payload",
        [
            "gjp - 5 0 0 0",
            "gjp - 1 1 1 0",
            "gjp - 0 0 0 0",
        ],
    ),
    (
        "empty_allow",
        [
            "gjp - 5 0 0 1",
            "gjp - 5 1 1 1",
            "gjp - 0 1 1 1",
        ],
    ),
    (
        "audio_zero",
        [
            "gjp 6162 0 1 1 0",
            "gjp 6162 0 0 0 1",
            "gjp 61 0 1 0 0",
        ],
    ),
    (
        "cleaned_empty",
        [
            # '\r' only: non-empty on input, empty after cleaning
            "gjp 0d 7 0 0 0",
            "gjp 0d0d0d 9 1 1 0",
            # U+2028 and U+202E only
            "gjp e280a8 9 0 0 0",
            "gjp e280ae 9 0 0 0",
            # U+0333 only
            "gjp ccb3 9 0 0 0",
            "gjp e280a8e280a9 9 0 0 0",
        ],
    ),
    (
        "cleaned_empty_allow",
        [
            "gjp 0d 7 0 0 1",
            "gjp e280a8 9 1 1 1",
        ],
    ),
    (
        "bad_utf8",
        [
            "gjp ff 7 0 0 0",
            "gjp 61ff 7 0 0 0",
            # truncated two-byte sequence
            "gjp c3 7 0 0 0",
            # a lone continuation byte, with allow=1
            "gjp 80 7 0 0 1",
            # invalid bytes, audio_source_id == 0, allow=1: UTF-8 wins
            "gjp ff 0 0 0 1",
            # a '\r' before the invalid byte: cleaning never runs
            "gjp 0dff 7 0 0 0",
        ],
    ),
    (
        "null",
        [
            "gjpnull 0",
            "gjpnull 1",
        ],
    ),
    (
        "skips",
        [
            "# comment",
            "",
            "   # indented comment",
            "gjp 6162 3 0 0 0",
            "",
            "gjpnull 0",
            "gjp - 3 0 0 0",
        ],
    ),
]

# The function only returns Status: no CHECK/UNREACHABLE, no abort pair.
CHECK_CASES: list[tuple[str, str]] = []

# Hand-computed cells: (case, 0-based output line index, expected text).
SELFTEST_CELLS = [
    # branch 4: the four fields are copied, including int32 extremes
    ("success_basic", 0, "gjp ok=1 payload=68656c6c6f audio=7 muted=1 video=0"),
    ("success_basic", 1, "gjp ok=1 payload=68656c6c6f audio=7 muted=0 video=1"),
    ("success_basic", 3, "gjp ok=1 payload=6162 audio=-2147483648 muted=0 video=0"),
    ("success_basic", 4, "gjp ok=1 payload=c3a9 audio=5 muted=1 video=0"),
    # cleaning mutates the payload BEFORE it is copied out
    ("cleaning_keeps", 0, "gjp ok=1 payload=20 audio=7 muted=0 video=0"),
    ("cleaning_keeps", 2, "gjp ok=1 payload=6162 audio=7 muted=0 video=0"),
    ("cleaning_keeps", 3, "gjp ok=1 payload=e2808ce2808f audio=7 muted=0 video=0"),
    ("cleaning_keeps", 6, "gjp ok=1 payload=61206266 audio=9 muted=1 video=1"),
    # branch 3 without allow_empty: the first error text
    ("empty_payload", 0, f"gjp err code=400 msg={EMPTY_ERROR}"),
    ("audio_zero", 0, f"gjp err code=400 msg={EMPTY_ERROR}"),
    ("audio_zero", 1, "gjp ok=1 payload= audio=0 muted=0 video=0"),
    # branch 1: the null pointer, both states
    ("null", 0, f"gjp err code=400 msg={EMPTY_ERROR}"),
    ("null", 1, "gjp ok=1 payload= audio=0 muted=0 video=0"),
    # branch 3 under allow_empty: all-default, the payload is NOT echoed
    ("empty_allow", 0, "gjp ok=1 payload= audio=0 muted=0 video=0"),
    ("empty_allow", 1, "gjp ok=1 payload= audio=0 muted=0 video=0"),
    # cleaning runs first: a '\r'-only payload is empty at the emptiness test,
    # and U+2028-only is removed the same way
    ("cleaned_empty", 0, f"gjp err code=400 msg={EMPTY_ERROR}"),
    ("cleaned_empty", 2, f"gjp err code=400 msg={EMPTY_ERROR}"),
    ("cleaned_empty_allow", 1, "gjp ok=1 payload= audio=0 muted=0 video=0"),
    # branch 2: the second error text, independent of allow_empty
    ("bad_utf8", 0, f"gjp err code=400 msg={UTF8_ERROR}"),
    ("bad_utf8", 4, f"gjp err code=400 msg={UTF8_ERROR}"),
]


def parse_gjp(line: str):
    """Split a `gjp` script row into (payload token, audio, muted, video, allow)."""
    _, payload, audio, muted, video, allow = line.split(" ")
    return payload, int(audio), int(muted), int(video), int(allow)


# (case, 0-based output index, parsed input row) for every `gjp` row. `skips`
# keeps its line numbers because the comment/blank lines print nothing.
INPUTS: dict[str, list[tuple[int, tuple]]] = {}
for _name, _body in CASES:
    _rows = []
    _index = 0
    for _line in _body:
        if _line.startswith("gjp "):
            _rows.append((_index, parse_gjp(_line)))
            _index += 1
        elif _line.startswith("gjpnull "):
            _index += 1
    if _rows:
        INPUTS[_name] = _rows

DERIVED_CELLS = 3

EXPECTED_ROWS = {
    **{name: sum(1 for line in body if line.startswith(("gjp ", "gjpnull "))) for name, body in CASES},
}

OK_PREFIX = "gjp ok=1 payload="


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


def payload_hex(token: str) -> bytes:
    return b"" if token == "-" else bytes.fromhex(token)


def is_valid_utf8(token: str) -> bool:
    try:
        payload_hex(token).decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def is_all_default(line: str) -> bool:
    return (
        field(line, "payload") == ""
        and field(line, "audio") == "0"
        and field(line, "muted") == "0"
        and field(line, "video") == "0"
    )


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

    # Derived prediction 1: every error is code 400 and carries exactly the
    # text the *payload* dictates -- invalid UTF-8 is the UTF-8 error even when
    # the emptiness rule would also fire, every other failure is the emptiness
    # error.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, input_row in rows:
            if index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            line = lines[index]
            if not line.startswith("gjp err "):
                continue
            expected_msg = EMPTY_ERROR if is_valid_utf8(input_row[0]) else UTF8_ERROR
            expected = f"gjp err code=400 msg={expected_msg}"
            if line != expected:
                print(f"CHECK FAIL {name}[{index}]: {line!r} != {expected!r}")
                ok = False

    # Derived prediction 2: allow_empty suppresses the emptiness rule but never
    # the UTF-8 check, so every allow=1 row with valid UTF-8 succeeds.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, input_row in rows:
            if index >= len(lines):
                ok = False
                continue
            if input_row[4] == 1 and is_valid_utf8(input_row[0]) and not lines[index].startswith(OK_PREFIX):
                print(f"CHECK FAIL {name}[{index}]: allow=1 row failed: {lines[index]!r}")
                ok = False

    # Derived prediction 3: a success is all-or-nothing -- an empty payload
    # comes with three zero fields, a non-empty payload echoes all three.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, input_row in rows:
            if index >= len(lines):
                ok = False
                continue
            line = lines[index]
            if not line.startswith(OK_PREFIX):
                continue
            token, audio, muted, video, _allow = input_row
            payload = field(line, "payload")
            if payload == "":
                if not is_all_default(line):
                    print(f"CHECK FAIL {name}[{index}]: empty payload with non-zero fields {line!r}")
                    ok = False
            else:
                copied = (str(audio), str(muted), str(video))
                got = (field(line, "audio"), field(line, "muted"), field(line, "video"))
                if got != copied:
                    print(f"CHECK FAIL {name}[{index}]: fields not copied {line!r} != {copied!r}")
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
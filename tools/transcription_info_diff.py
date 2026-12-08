"""Judge `td::TranscriptionInfo` (`td/telegram/TranscriptionInfo.hpp`): C++ oracle vs Rust.

    uv run python tools/transcription_info_diff.py
    uv run python tools/transcription_info_diff.py --selftest

The oracle is `tools/fixtures/transcription_info_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). The judged face is the `store`/`parse` template pair:

  * the wire is `transcription_id_` (a bare `int64`) plus `text_` (one TL
    string) — no flag word, so the empty object is 12 bytes;
  * `store` starts with `CHECK(is_transcribed())`;
  * `parse` sets the flag unconditionally, reads both fields and then
    `CHECK(transcription_id_ != 0)` — a zero id **aborts** instead of failing
    softly, which is the second abort pair and why no script row carries it.

Criteria:

  (a) narration line by line over one fixed case: four `st` shapes (id 1, a real
      id with `hello`, `-1` and `INT64_MAX`) and seven `p` shapes (two
      round-trips, a missing text, a one-byte tail after the id, a trailing byte
      after the text, and the `abc` string with and without its trailing pad);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) two abort pairs: `store_empty` (default state) and `parse_zero` (id 0),
      each dying on both sides with the same stdout;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row — the object is exactly the int64 plus one TL string, it is never
      shorter than 12 bytes, and `ok` iff `errpos == -1` with nothing left over.

Unmeasured (printed below): the object face (`get_speech_recognition_result_object`,
`recognize_speech`, `copy_if_transcribed`, `update_from`, the transcription
callbacks and the printers) needs a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/transcription_info_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/transcription_info_probe.exe"
WORK = REPO / "work" / "transcription_info"

WIRE = [
    "st 1 -",
    "st 123456789 68656c6c6f",
    "st -1 -",
    "st 9223372036854775807 61",
    "p 010000000000000000000000",
    "p 0100000000000000",
    "p 010000000000000001610000",
    "p 01000000000000000000000000",
    "p 010000000000000000",
    "p 020000000000000003616263",
    "p 02000000000000000361626300",
]

CASES = [("wire", WIRE)]

CHECK_CASES = ["store_empty", "parse_zero"]

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=010000000000000000000000"),
    ("wire", 1, "st len=16 bytes=15cd5b07000000000568656c6c6f0000"),
    ("wire", 2, "st len=12 bytes=ffffffffffffffff00000000"),
    ("wire", 3, "st len=12 bytes=ffffffffffffff7f01610000"),
    ("wire", 4, "p ok=1 errpos=-1 left=0 restore=010000000000000000000000"),
    ("wire", 5, "p ok=0 errpos=8 left=0 restore=010000000000000000000000"),
    ("wire", 6, "p ok=1 errpos=-1 left=0 restore=010000000000000001610000"),
    ("wire", 7, "p ok=0 errpos=12 left=0 restore=010000000000000000000000"),
    ("wire", 8, "p ok=0 errpos=8 left=0 restore=010000000000000000000000"),
    ("wire", 9, "p ok=1 errpos=-1 left=0 restore=020000000000000003616263"),
    ("wire", 10, "p ok=0 errpos=12 left=0 restore=020000000000000003616263"),
]

EXPECTED_ROWS = {"wire": len(WIRE)}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

UNMEASURED = [
    "object face: get_speech_recognition_result_object, recognize_speech, copy_if_transcribed, "
    "update_from, the transcription callbacks and the printers need a live Td",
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


def string_size(prefix: int, length: int) -> int:
    if length < 254:
        stored = length + 1
    elif length < (1 << 24):
        stored = length + 4
    else:
        stored = length + 8
    return (stored + 3) & ~3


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

    def rows():
        for index, row in enumerate(cpp_lines.get("wire", [])):
            if row.startswith("st "):
                yield index, row, field(row, "bytes")
            elif row.startswith("p "):
                yield index, row, field(row, "restore")

    # Prediction 1: the int64 plus one TL string fill the whole buffer.
    for index, row, text in rows():
        data = bytes.fromhex(text)
        if len(data) < 12:
            print(f"CHECK FAIL wire[{index}]: object shorter than an empty one {row!r}")
            ok = False
            continue
        prefix = data[8]
        if prefix < 254:
            length = prefix
        elif prefix == 254:
            length = data[9] | (data[10] << 8) | (data[11] << 16)
        else:
            length = int.from_bytes(data[9:16], "little")
        if 8 + string_size(prefix, length) != len(data):
            print(f"CHECK FAIL wire[{index}]: int64 + string do not fill the buffer {row!r}")
            ok = False

    # Prediction 2: a storeable object always carries a non-zero id.
    for index, row, text in rows():
        data = bytes.fromhex(text)
        if len(data) >= 8 and int.from_bytes(data[:8], "little", signed=True) == 0:
            print(f"CHECK FAIL wire[{index}]: zero id would abort the store CHECK {row!r}")
            ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves
    # a byte behind.
    for index, row in enumerate(cpp_lines.get("wire", [])):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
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

    disable_error_dialogs()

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

    if not check_abort_pairs(args, env):
        return 1

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
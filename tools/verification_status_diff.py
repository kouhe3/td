"""Judge `td/telegram/VerificationStatus.cpp`: C++ oracle vs Rust.

    uv run python tools/verification_status_diff.py
    uv run python tools/verification_status_diff.py --selftest

The oracle is `tools/fixtures/verification_status_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock; the face's `Td *td` parameter is
unused and the probe passes `nullptr`). The face is one predicate plus one
`td_api::make_object<td_api::verificationStatus>(is_verified, is_scam, is_fake,
custom_emoji_id)`:

  * the null arm is exactly "all three flags false and the custom emoji id
    zero", and `CustomEmojiId::is_valid()` is `id != 0`, so a negative id is
    "present" and yields an object;
  * the object's fields are the four arguments, in order, unnormalised.

Criteria:

  (a) narration line by line: all eight (is_verified, is_scam, is_fake)
      combinations at each of five custom emoji ids -- 0, 1, -1, INT64_MIN,
      INT64_MAX -- so the zero-id case pins the null arm and the four non-zero
      cases pin "any non-zero id is present" plus field pass-through;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pairs: nothing in the face is CHECK/UNREACHABLE, every input
      combination returns normally;
  (d) `--selftest`: hand-computed cells pinning the null arm, the
      `verificationStatus::ID` from `td/generate/auto/td/telegram/td_api.h`,
      the flag pass-through, the negative and extreme custom emoji ids and the
      skipped lines, plus two derived mutual predictions (only the all-false,
      zero-emoji row is `obj=null`; every object row carries obj =
      verificationStatus::ID and custom = the emoji argument verbatim).

Not covered: nothing in the file is clock- or thread-dependent, so no output
of the face is unreproducible.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/verification_status_probe.exe"
DEFAULT_RS = (
    REPO / "rust/target/x86_64-pc-windows-gnu/release/verification_status_probe.exe"
)
WORK = REPO / "work" / "verification_status"

VERIFICATION_STATUS_ID = "988193164"

INT64_MIN = "-9223372036854775808"
INT64_MAX = "9223372036854775807"

# Four booleans worth of input, three of them explicit: every
# (is_verified, is_scam, is_fake) combination.
FLAGS = [(v, s, f) for v in (0, 1) for s in (0, 1) for f in (0, 1)]

CASES = [
    # The only all-false row is null; the other seven are objects.
    ("zero", [f"vs {v} {s} {f} 0" for v, s, f in FLAGS]),
    # A non-zero id is present, so every row is an object.
    ("one", [f"vs {v} {s} {f} 1" for v, s, f in FLAGS]),
    # is_valid() is `id != 0`: a negative id is present and kept verbatim.
    ("neg", [f"vs {v} {s} {f} -1" for v, s, f in FLAGS]),
    ("min", [f"vs {v} {s} {f} {INT64_MIN}" for v, s, f in FLAGS]),
    ("max", [f"vs {v} {s} {f} {INT64_MAX}" for v, s, f in FLAGS]),
    # Comments and blank/whitespace-only lines must be skipped without
    # disturbing the commands around them.
    ("skips", ["# comment", "", "   # indented comment", "vs 0 0 0 0", "", "vs 0 0 0 -1", "vs 1 1 1 0"]),
]

# The face has no CHECK/UNREACHABLE arm, so there is nothing to probe for an
# abort.
CHECK_CASES: list[str] = []

# Hand-computed cells: (case, 0-based line index, expected text). The `zero`
# cells pin the null arm and the flag pass-through, `one`/`neg`/`min`/`max` the
# "any non-zero id is present" arm together with the untouched custom id, and
# `skips` the line filter.
SELFTEST_CELLS = [
    ("zero", 0, "vs v=0 s=0 f=0 emoji=0 obj=null"),
    ("zero", 1, f"vs v=0 s=0 f=1 emoji=0 obj={VERIFICATION_STATUS_ID} outv=0 outs=0 outf=1 custom=0"),
    ("zero", 4, f"vs v=1 s=0 f=0 emoji=0 obj={VERIFICATION_STATUS_ID} outv=1 outs=0 outf=0 custom=0"),
    ("zero", 7, f"vs v=1 s=1 f=1 emoji=0 obj={VERIFICATION_STATUS_ID} outv=1 outs=1 outf=1 custom=0"),
    ("one", 0, f"vs v=0 s=0 f=0 emoji=1 obj={VERIFICATION_STATUS_ID} outv=0 outs=0 outf=0 custom=1"),
    ("one", 7, f"vs v=1 s=1 f=1 emoji=1 obj={VERIFICATION_STATUS_ID} outv=1 outs=1 outf=1 custom=1"),
    ("neg", 0, f"vs v=0 s=0 f=0 emoji=-1 obj={VERIFICATION_STATUS_ID} outv=0 outs=0 outf=0 custom=-1"),
    ("neg", 7, f"vs v=1 s=1 f=1 emoji=-1 obj={VERIFICATION_STATUS_ID} outv=1 outs=1 outf=1 custom=-1"),
    (
        "min",
        0,
        f"vs v=0 s=0 f=0 emoji={INT64_MIN} obj={VERIFICATION_STATUS_ID} outv=0 outs=0 outf=0 custom={INT64_MIN}",
    ),
    (
        "max",
        7,
        f"vs v=1 s=1 f=1 emoji={INT64_MAX} obj={VERIFICATION_STATUS_ID} outv=1 outs=1 outf=1 custom={INT64_MAX}",
    ),
    ("skips", 0, "vs v=0 s=0 f=0 emoji=0 obj=null"),
    ("skips", 1, f"vs v=0 s=0 f=0 emoji=-1 obj={VERIFICATION_STATUS_ID} outv=0 outs=0 outf=0 custom=-1"),
    ("skips", 2, f"vs v=1 s=1 f=1 emoji=0 obj={VERIFICATION_STATUS_ID} outv=1 outs=1 outf=1 custom=0"),
]

# Two derived mutual predictions: "null iff the whole input is 0" across every
# case, and the object rows being an identity copy of the arguments.
DERIVED_CELLS = 2


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
    if sys.platform != "win32":
        return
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


def compare_lines(name: str, cpp, rs) -> bool:
    for index, (a, b) in enumerate(zip(cpp, rs)):
        if a != b:
            print(f"DIFF {name} narration line {index + 1}: oracle={a!r} rust={b!r}")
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

    expected_rows = {"zero": 8, "one": 8, "neg": 8, "min": 8, "max": 8, "skips": 3}
    for name, count in expected_rows.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # Mutual prediction 1: a row is `obj=null` exactly when all three flags are
    # false and the custom emoji id is 0 -- not merely on the all-false row of
    # the zero case, and not for any non-zero emoji of any flags.
    null_rows = []
    for name, _body in CASES:
        for index, line in enumerate(cpp_lines.get(name, [])):
            all_false = field(line, "v") == field(line, "s") == field(line, "f") == "0"
            is_null = line.endswith(" obj=null")
            if is_null != (all_false and field(line, "emoji") == "0"):
                print(f"CHECK FAIL nullness {name}[{index}]: {line!r}")
                ok = False
            if is_null:
                null_rows.append((name, index))
    if null_rows != [("zero", 0), ("skips", 0)]:
        print(f"CHECK FAIL null rows: {null_rows!r} (expected only the 0-0-0-0 rows)")
        ok = False

    # Mutual prediction 2: every object row is an identity copy -- the class id
    # is verificationStatus::ID and `custom` is the `emoji` argument verbatim,
    # for every value including the negative and the extremes.
    for name, _body in CASES:
        for index, line in enumerate(cpp_lines.get(name, [])):
            if line.endswith(" obj=null"):
                continue
            if field(line, "obj") != VERIFICATION_STATUS_ID:
                print(f"CHECK FAIL obj id {name}[{index}]: {line!r}")
                ok = False
            if field(line, "custom") != field(line, "emoji"):
                print(f"CHECK FAIL custom copy {name}[{index}]: {line!r}")
                ok = False
            if (field(line, "outv"), field(line, "outs"), field(line, "outf")) != (
                field(line, "v"),
                field(line, "s"),
                field(line, "f"),
            ):
                print(f"CHECK FAIL flag copy {name}[{index}]: {line!r}")
                ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def main() -> int:
    disable_error_dialogs()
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
        if not compare_lines(name, cpp_out, rs_out):
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print(f"FLOOR FAIL: the oracle is not deterministic on {name}")
            return 1

    if CHECK_CASES:
        print(f"FAIL: unexpected CHECK_CASES {CHECK_CASES}")
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(
        f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} "
        f"selftest={len(SELFTEST_CELLS) + DERIVED_CELLS if args.selftest else 0} "
        f"lines={total_lines} elapsed={elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td/telegram/UserPrivacySetting.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/user_privacy_setting_diff.py
    uv run python tools/user_privacy_setting_diff.py --selftest

The oracle is `tools/fixtures/user_privacy_setting_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The face is four switch tables over a
14-value `Type`: wire `privacyKey*` -> Type, Type -> td_api
`userPrivacySetting*`, Type -> `inputPrivacyKey*`, and td_api -> Type, plus the
null `Status`.

Criteria:

  (a) narration line by line: 14 `td` rows (Type + td_api `get_id` + the
      `InputPrivacyKey` id), 14 `wire` rows, 14 `rt` rows (Type -> td_api
      object -> back) and the null Status code/message;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) two abort pairs: a `UserPrivacySetting` pointer that really holds
      `userPrivacySettingRules` (the td_api constructor's `default:
      UNREACHABLE()`), and a `PrivacyKey` reference that really holds
      `inputPrivacyKeyStatusTimestamp` (the wire constructor's default arm);
  (d) `--selftest`: hand-computed cells. The td_api / input / wire ids below are
      transcribed from the generated headers
      `td/generate/auto/td/telegram/td_api.h` and
      `.../telegram_api.h` (`ID` constants), never from oracle stdout; the
      structural checks pin F304's "wire ids and input ids are two different
      id spaces" row by row and `rt` as the identity on all 14 rows.

Not covered (docs/facts.md F305): the two `Type::Size` UNREACHABLE arms —
`type_` is private and there is no default constructor, so the public API
cannot build a `Size` setting. Reflow condition: a new public constructor or
an `operator Type` making `Size` reachable.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/user_privacy_setting_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/user_privacy_setting_probe.exe"
WORK = REPO / "work" / "user_privacy_setting"

# `Type` order: 0 UserStatus .. 13 SavedMusic (14 = Size, unreachable).
TD_NAMES = [
    "userPrivacySettingShowStatus",
    "userPrivacySettingAllowChatInvites",
    "userPrivacySettingAllowCalls",
    "userPrivacySettingAllowPeerToPeerCalls",
    "userPrivacySettingShowLinkInForwardedMessages",
    "userPrivacySettingShowProfilePhoto",
    "userPrivacySettingShowPhoneNumber",
    "userPrivacySettingAllowFindingByPhoneNumber",
    "userPrivacySettingAllowPrivateVoiceAndVideoNoteMessages",
    "userPrivacySettingShowBio",
    "userPrivacySettingShowBirthdate",
    "userPrivacySettingAutosaveGifts",
    "userPrivacySettingAllowUnpaidMessages",
    "userPrivacySettingShowProfileAudio",
]

# `td_api::userPrivacySetting*::ID`, from td/generate/auto/td/telegram/td_api.h.
TD_API_IDS = [
    1862829310,
    1271668007,
    -906967291,
    352500032,
    592688870,
    1408485877,
    -791567831,
    -1846645423,
    338112060,
    959981409,
    1167504607,
    1889167821,
    1430051047,
    610353549,
]

# `telegram_api::inputPrivacyKey*::ID`, from .../telegram_api.h.
INPUT_IDS = [
    1335282456,
    -1107622874,
    -88417185,
    -610373422,
    -1529000952,
    1461304012,
    55761658,
    -786326563,
    -1360618136,
    941870144,
    -698740276,
    -512548031,
    -1111124044,
    1304334886,
]

# `telegram_api::privacyKey*::ID` in the F304 class order.
WIRE_IDS = [
    -1137792208,
    1343122938,
    1030105979,
    961092808,
    1777096355,
    -1777000467,
    -778378131,
    1124062251,
    110621716,
    -1534675103,
    536913176,
    749010424,
    399722706,
    -8759525,
]

CASES = [
    ("td", [f"td {value}" for value in range(14)]),
    ("wire", [f"wire {value}" for value in range(14)]),
    ("rt", [f"rt {value}" for value in range(14)]),
    ("null", ["null"]),
    # Print-free boundaries: blank, comment, and whitespace-only lines.
    ("boundaries", ["", "# boundary", "   ", "\t"]),
]

CHECK_CASES = ["td_forged", "wire_forged"]

# Hand-computed cells: (case, 0-based line index, expected text). Every `td`
# cell carries both the td_api id and the input id of its row; the `wire` cells
# pin the wire -> Type order; every `rt` row is the identity.
SELFTEST_CELLS = [
    (name, index, f"td={index} type={index} objid={TD_API_IDS[index]} wireid={INPUT_IDS[index]}")
    for name, index in [("td", value) for value in range(14)]
] + [
    ("wire", 0, "wire=0 type=0"),
    ("wire", 3, "wire=3 type=3"),
    ("wire", 7, "wire=7 type=7"),
    ("wire", 11, "wire=11 type=11"),
    ("wire", 13, "wire=13 type=13"),
] + [
    ("rt", value, f"rt={value} type2={value}") for value in range(14)
] + [
    ("null", 0, "null code=400 msg=UserPrivacySetting must be non-empty"),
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
    ok = True
    for case in CHECK_CASES:
        cpp_rc, cpp_out, _ = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, _ = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"DIFF check {case}: oracle rc={cpp_rc} rust rc={rs_rc} (one side survived)")
            ok = False
            continue
        if cpp_out != rs_out:
            print(f"DIFF check {case} stdout: oracle={cpp_out!r} rust={rs_out!r}")
            ok = False
            continue
        print(f"  check {case}: both aborted (oracle rc={cpp_rc} rust rc={rs_rc})")
    return ok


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
    if len({len(TD_API_IDS), len(INPUT_IDS), len(WIRE_IDS)}) != 1 or len(TD_API_IDS) != 14:
        print("CHECK FAIL: the three id tables must all have 14 rows")
        ok = False
    for label, table in (("td_api", TD_API_IDS), ("input", INPUT_IDS), ("wire", WIRE_IDS)):
        if len(set(table)) != len(table):
            print(f"CHECK FAIL: duplicate ids in the {label} table")
            ok = False
    for index in range(14):
        if WIRE_IDS[index] == INPUT_IDS[index]:
            print(f"CHECK FAIL row {index}: wire id == input id ({WIRE_IDS[index]})")
            ok = False
        if WIRE_IDS[index] in INPUT_IDS:
            print(f"CHECK FAIL row {index}: wire id {WIRE_IDS[index]} also appears in the input table")
            ok = False
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK")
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
        if not compare_lines(f"{name} narration", cpp_out, rs_out):
            return 1

        floor_rc, floor_out, _ = run(Path(args.cpp), script, env)
        if floor_rc != cpp_rc or floor_out != cpp_out:
            print(f"FLOOR FAIL: the oracle is not deterministic on {name}")
            return 1

    if not check_abort_pair(args, env):
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
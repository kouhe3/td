"""Judge the `PhotoSizeSource` wire: C++ oracle vs Rust.

    uv run python tools/photo_size_source_wires_diff.py
    uv run python tools/photo_size_source_wires_diff.py --selftest
    uv run python tools/photo_size_source_wires_diff.py --dump

The oracle is `tools/fixtures/photo_size_source_wires_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is `PhotoSizeSource::store`/
`parse` and its ten variant members (`td/telegram/PhotoSizeSource.hpp:19-201`);
the object lane (`photo_size_source`) left `store`/`parse` unmeasured.

Wire: an int32 variant offset (0..9) plus the member payload:

  0 Legacy                     int64 secret (store is UNREACHABLE)
  1 Thumbnail                  int32 file_type, int32 thumbnail_type
  2/3 DialogPhotoSmall/Big     int64 dialog_id, int64 dialog_access_hash
  4 StickerSetThumbnail        int64 sticker_set_id, int64 access_hash
  5 FullLegacy                 int64 volume_id, int64 secret, int32 local_id
  6/7 DialogPhotoSmall/BigLegacy  dialog photo + int64 volume_id + int32 local_id
  8 StickerSetThumbnailLegacy  int64 id, int64 access_hash, int64 volume_id, int32 local_id
  9 StickerSetThumbnailVersion int64 id, int64 access_hash, int32 version

Criteria:

  (a) narration line by line over one fixed case: twelve `st` shapes, twenty-one
      `p` wires and six `pv` version rows;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair: `--check store_legacy` stores the UNREACHABLE variant
      (oracle `0xc0000409`, Rust exit 3, stdout `before` on both);
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, `ok` iff
      `errpos == -1` with nothing left over, every restore equals the model of
      its printed fields (and is `-` exactly for offset 0), the default store
      and every invalid-offset restore are `ffffffff`, and offsets 0/4 are
      rejected at version 32 but accepted at 31.

Unmeasured (printed below): the object face -- `get_file_type`, `get_unique`,
`get_unique_name`, `unique_less`, `get_input_peer` and the printers -- lives in
the `photo_size_source` object lane.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/photo_size_source_wires_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/photo_size_source_wires_probe.exe"
WORK = REPO / "work" / "photo_size_source_wires"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def source_wire(offset: int, args: list) -> bytes:
    data = le32(offset)
    if offset in (0,):
        data += le64(args[0])
    elif offset == 1:
        data += le32(args[0]) + le32(args[1])
    elif offset in (2, 3, 4):
        data += le64(args[0]) + le64(args[1])
    elif offset == 5:
        data += le64(args[0]) + le64(args[1]) + le32(args[2])
    elif offset in (6, 7):
        data += le64(args[0]) + le64(args[1]) + le64(args[2]) + le32(args[3])
    elif offset == 8:
        data += le64(args[0]) + le64(args[1]) + le64(args[2]) + le32(args[3])
    elif offset == 9:
        data += le64(args[0]) + le64(args[1]) + le32(args[2])
    return data


def payload_len(offset: int) -> int:
    return {
        0: 8,
        1: 8,
        2: 16,
        3: 16,
        4: 16,
        5: 20,
        6: 28,
        7: 28,
        8: 28,
        9: 20,
    }[offset]


STORES = [
    ("-", []),
    ("1", [0, 97]),
    ("1", [28, 127]),
    ("1", [-1, -1]),
    ("2", [123, 777]),
    ("3", [-42, 888]),
    ("4", [900, 901]),
    ("5", [111, 222, 333]),
    ("6", [42, 5, 111, 222]),
    ("7", [42, 5, 111, 222]),
    ("8", [900, 901, 111, 222]),
    ("9", [900, 901, 7]),
]

P_WIRES = [
    b"",
    le32(-1),
    le32(10),
    le32(0) + le64(123),
    le32(1) + le32(0) + le32(97),
    le32(1) + le32(29) + le32(0),
    le32(1) + le32(5) + le32(128),
    le32(1) + le32(5),
    le32(2) + le64(123) + le64(7),
    le32(2) + le64(0) + le64(7),
    le32(2) + le64(-1999999999995) + le64(7),
    le32(3) + le64(-1000000000042) + le64(9),
    le32(4) + le64(900) + le64(901),
    le32(5) + le64(111) + le64(222) + le32(333),
    le32(5) + le64(111) + le64(222),
    le32(6) + le64(123) + le64(5) + le64(111) + le32(222),
    le32(6) + le64(123) + le64(5) + le64(111) + le32(-1),
    le32(7) + le64(0) + le64(5) + le64(111) + le32(222),
    le32(8) + le64(900) + le64(901) + le64(111) + le32(-1),
    le32(9) + le64(900) + le64(901) + le32(7),
    le32(1) + le32(0) + le32(127) + b"\x00",
]

PV_SPECS = [
    (31, le32(0) + le64(123)),
    (32, le32(0) + le64(123)),
    (31, le32(4) + le64(900) + le64(901)),
    (32, le32(4) + le64(900) + le64(901)),
    (32, le32(2) + le64(123) + le64(7)),
    (31, le32(-1)),
]


def case_body() -> list[str]:
    lines = ["# st"]
    for type_token, args in STORES:
        lines.append("st " + " ".join([type_token] + [str(arg) for arg in args]))
    lines.append("# p")
    lines.extend(f"p {hexs(data)}" for data in P_WIRES)
    lines.append("# pv")
    lines.extend(f"pv {version} {hexs(data)}" for version, data in PV_SPECS)
    return lines


CASES = [("wire", case_body())]

CHECK_CASES = ["store_legacy"]

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=ffffffff"),
    ("wire", 1, "st len=12 bytes=010000000000000061000000"),
    ("wire", 7, "st len=24 bytes=050000006f00000000000000de000000000000004d010000"),
    (
        "wire",
        len(STORES) + 1,
        "p version=61 ok=0 errpos=4 left=0 type=-1 restore=ffffffff",
    ),
    (
        "wire",
        len(STORES) + 3,
        "p version=61 ok=0 errpos=12 left=0 type=0 secret=123 restore=-",
    ),
    (
        "wire",
        len(STORES) + 5,
        "p version=61 ok=0 errpos=8 left=0 type=1 file_type=30 thumbnail_type=0 restore=010000001e00000000000000",
    ),
    (
        "wire",
        len(STORES) + len(P_WIRES),
        "p version=31 ok=1 errpos=-1 left=0 type=0 secret=123 restore=-",
    ),
]

EXPECTED_ROWS = {"wire": len(STORES) + len(P_WIRES) + len(PV_SPECS)}

DERIVED_CELLS = 5

UNMEASURED = [
    "object face: get_file_type, get_unique, get_unique_name, unique_less, get_input_peer, "
    "get_input_sticker_set and the printers live in the photo_size_source object lane",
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


def last_field(line: str, key: str) -> str:
    # `p version=<parser>` collides with the offset-9 `version=` payload field.
    for token in reversed(line.split(" ")):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def parse_row(row: str):
    offset = int(field(row, "type"))
    if offset == -1:
        return None, []
    if offset == 0:
        return 0, [int(field(row, "secret"))]
    if offset == 1:
        return 1, [int(field(row, "file_type")), int(field(row, "thumbnail_type"))]
    if offset in (2, 3):
        return offset, [int(field(row, "dialog")), int(field(row, "access"))]
    if offset == 4:
        return 4, [int(field(row, "id")), int(field(row, "access"))]
    if offset == 5:
        return 5, [int(field(row, "volume")), int(field(row, "secret")), int(field(row, "local"))]
    if offset in (6, 7):
        return offset, [
            int(field(row, "dialog")),
            int(field(row, "access")),
            int(field(row, "volume")),
            int(field(row, "local")),
        ]
    if offset == 8:
        return 8, [
            int(field(row, "id")),
            int(field(row, "access")),
            int(field(row, "volume")),
            int(field(row, "local")),
        ]
    if offset == 9:
        return 9, [int(field(row, "id")), int(field(row, "access")), int(last_field(row, "version"))]
    raise AssertionError(offset)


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

    rows = cpp_lines.get("wire", [])

    # Prediction 1: every `st` row equals the Python-built wire.
    for index, (type_token, args) in enumerate(STORES):
        expected = hexs(le32(-1)) if type_token == "-" else hexs(source_wire(int(type_token), args))
        if field(rows[index], "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the model {rows[index]!r} != {expected!r}")
            ok = False

    # Prediction 2: `ok` is exactly `errpos == -1` with nothing left over.
    for index, row in enumerate(rows):
        if row.startswith("st "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 3: every restore equals the model of its printed fields; the
    # legacy offset never stores and the invalid offset stores `ffffffff`.
    for index, row in enumerate(rows[len(STORES) :]):
        offset, args = parse_row(row)
        restore = field(row, "restore")
        if offset is None:
            expected = hexs(le32(-1))
        elif offset == 0:
            expected = "-"
        else:
            expected = hexs(source_wire(offset, args))
        if restore != expected:
            print(f"CHECK FAIL wire[{len(STORES) + index}]: restore disagrees with the model {row!r} != {expected!r}")
            ok = False

    # Prediction 4: the version gate rejects offsets 0 and 4 at 32 and accepts
    # them at 31, with the error position at the end of the payload.
    gate = [(version, data) for version, data in PV_SPECS]
    pv_base = len(STORES) + len(P_WIRES)
    for index, (version, data) in enumerate(gate):
        row = rows[pv_base + index]
        offset = int.from_bytes(data[:4], "little", signed=True)
        if offset in (0, 4):
            if version >= 32:
                expected_pos = 4 + payload_len(offset)
                if field(row, "errpos") != str(expected_pos):
                    print(f"CHECK FAIL wire[{pv_base + index}]: version gate errpos {row!r} != {expected_pos}")
                    ok = False
            elif field(row, "ok") != "1":
                print(f"CHECK FAIL wire[{pv_base + index}]: version {version} should accept offset {offset} {row!r}")
                ok = False
        elif version >= 32 and offset >= 0 and field(row, "ok") != "1":
            print(f"CHECK FAIL wire[{pv_base + index}]: version {version} should accept offset {offset} {row!r}")
            ok = False

    # Prediction 5: the default store and every invalid-offset parse restore
    # exactly `ffffffff`.
    if field(rows[0], "bytes") != "ffffffff":
        print(f"CHECK FAIL wire[0]: default store is not ffffffff {rows[0]!r}")
        ok = False
    for index, row in enumerate(rows[len(STORES) : len(STORES) + len(P_WIRES)]):
        if field(row, "type") == "-1" and field(row, "restore") != "ffffffff":
            print(f"CHECK FAIL wire[{len(STORES) + index}]: invalid offset does not restore ffffffff {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def check_abort_pairs(args, env) -> bool:
    for case in CHECK_CASES:
        cpp_rc, cpp_out, cpp_err = run_check(Path(args.cpp), case, env)
        rs_rc, rs_out, rs_err = run_check(Path(args.rs), case, env)
        if cpp_rc == 0 or rs_rc == 0:
            print(f"CHECK FAIL {case}: one side survived (oracle={cpp_rc}, rust={rs_rc}) {cpp_err!r} {rs_err!r}")
            return False
        if cpp_out != rs_out:
            print(f"CHECK FAIL {case}: stdout differs oracle={cpp_out!r} rust={rs_out!r}")
            return False
    return True


def dump(cpp_lines: dict[str, list[str]]) -> None:
    for index, row in enumerate(cpp_lines.get("wire", [])):
        print(f"[{index}] {row}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--dump", action="store_true")
    args = parser.parse_args()

    if not Path(args.cpp).exists():
        print(f"MISSING {args.cpp}")
        return 2
    if not args.dump and not Path(args.rs).exists():
        print(f"MISSING {args.rs}")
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
        if cpp_rc != 0:
            print(f"FAIL {name}: the oracle exited {cpp_rc}: {cpp_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        if args.dump:
            dump(cpp_lines)
            return 0
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if rs_rc != 0:
            print(f"FAIL {name}: both sides exited {rs_rc}: {rs_err!r}")
            return 1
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
    disable_error_dialogs()
    sys.exit(main())

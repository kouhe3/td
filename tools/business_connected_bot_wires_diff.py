"""Judge the `BusinessConnectedBot` wire: C++ oracle vs Rust.

    uv run python tools/business_connected_bot_wires_diff.py
    uv run python tools/business_connected_bot_wires_diff.py --selftest
    uv run python tools/business_connected_bot_wires_diff.py --dump

The oracle is `tools/fixtures/business_connected_bot_wires_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is
`BusinessConnectedBot::store`/`parse` (`td/telegram/BusinessConnectedBot.hpp:19-76`);
the object lane (`business_connected_bot`) left `store`/`parse` unmeasured.

Wire: a five-bit flag word -- bit0 `can_reply` (a local constant false in
store), bit1 `has_rights` (a local constant true), bits 2..4 derived from
`device_`/`location_`/`date_` -- then `user_id_` (a `UserId`), the judged
`BusinessRecipients` pair (seven-bit word plus two optional `vector<UserId>`),
the fourteen-bit `BusinessBotRights` word, and the optional device string,
location string and int32 date.

Criteria:

  (a) narration line by line over one fixed case: six `st` shapes and eleven
      `p` wires;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus four derived predictions over every
      row -- each `st` byte string equals the Python-built wire, `ok` iff
      `errpos == -1` with nothing left over, every restore equals the store
      model of its printed fields, and the printed `flags=` always equals that
      model's first word.

The location trap is pinned by hand: `store` shadows the member with a local
empty string, so a stored non-empty location writes bit3 and an **empty** string,
and a parsed non-empty location keeps bit3 while the next store rewrites the
string as empty.

Unmeasured (printed below): the `telegram_api`/`td_api` constructors, the object
builders and `operator==` live in the `business_connected_bot` object lane; the
nested `UserId` version branch is judged by the star-gift and recipients lanes,
so the probe pins version 61.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_connected_bot_wires_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_connected_bot_wires_probe.exe"
WORK = REPO / "work" / "business_connected_bot_wires"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        prefix = bytes([size])
        stored = 1 + size
    elif size < (1 << 24):
        prefix = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
        stored = 4 + size
    else:
        assert size < (1 << 32)
        prefix = bytes([255]) + size.to_bytes(4, "little") + b"\x00\x00\x00"
        stored = 8 + size
    return prefix + data + b"\x00" * (-stored % 4)


def name_token(data: bytes) -> str:
    # `script_tokens::parse_name`: `-` empty, `hex-<bytes>`, or plain text.
    return "-" if not data else "hex-" + data.hex()


def bits_string(value: int, count: int) -> str:
    return "".join("1" if value & (1 << index) else "0" for index in range(count))


def recipients_wire(rbits: int, users: list, excluded: list) -> bytes:
    flags = rbits | (0x20 if users else 0) | (0x40 if excluded else 0)
    data = le32(flags)
    for ids in (users, excluded):
        if ids:
            data += le32(len(ids)) + b"".join(le64(value) for value in ids)
    return data


def bot_wire(spec: dict) -> bytes:
    flags = (
        2
        | (4 if spec["device"] else 0)
        | (8 if spec["location"] else 0)
        | (16 if spec["date"] != 0 else 0)
    )
    data = le32(flags) + le64(spec["user"]) + recipients_wire(spec["rbits"], spec["users"], spec["excl"])
    data += le32(spec["rights"])
    if spec["device"]:
        data += tl_string(spec["device"])
    if spec["location"]:
        # The C++ store shadows the member with a local empty `location_`.
        data += tl_string(b"")
    if spec["date"] != 0:
        data += le32(spec["date"])
    return data


STORES = [
    dict(user=0, rbits=0, users=[], excl=[], rights=0, device=b"", location=b"", date=0),
    dict(user=123, rbits=0b10101, users=[], excl=[], rights=1 | (1 << 13), device=b"", location=b"", date=0),
    dict(
        user=456,
        rbits=0b00110,
        users=[1, 2],
        excl=[],
        rights=0,
        device=b"dev1",
        location=b"",
        date=1700000000,
    ),
    dict(user=789, rbits=0, users=[], excl=[], rights=0, device=b"", location=b"loc1", date=0),
    dict(
        user=-1,
        rbits=0b11111,
        users=[-1, 0, (1 << 40) - 1],
        excl=[7],
        rights=0x3FFF,
        device=b"\x00\xff",
        location=b"x",
        date=-5,
    ),
    dict(
        user=1 << 40,
        rbits=0b01010,
        users=[],
        excl=[3],
        rights=(1 << 13) | 1,
        device=b"",
        location=b"x",
        date=-5,
    ),
]


def store_line(spec: dict) -> str:
    recipients = f"{bits_string(spec['rbits'], 5)}/{','.join(map(str, spec['users'])) or '-'}/"
    recipients += ",".join(map(str, spec["excl"])) or "-"
    return " ".join(
        [
            "st",
            str(spec["user"]),
            recipients,
            bits_string(spec["rights"], 14),
            name_token(spec["device"]),
            name_token(spec["location"]),
            str(spec["date"]),
        ]
    )


P_WIRES = [
    b"",
    le32(0) + le64(0) + le32(0),
    le32(0x3) + le64(0) + le32(0) + le32(0x2001),
    le32(0x1) + le64(0) + le32(0),
    le32(0x20) + le64(0) + le32(0) + le32(0),
    bot_wire(
        dict(user=123, rbits=0b00110, users=[1, 2], excl=[], rights=0, device=b"dev1", location=b"", date=1700000000)
    ),
    le32(0x2 | 0x8) + le64(789) + le32(0) + le32(0) + tl_string(b"loc1"),
    le32(0x2 | 0x8) + le64(789) + le32(0) + le32(0) + tl_string(b""),
    le32(0x2) + le64(5),
    le32(0x2) + le64(5) + le32(0x20) + le32(1),
    bot_wire(
        dict(
            user=77,
            rbits=0b11111,
            users=[1, 2],
            excl=[3],
            rights=0x3FFF,
            device=b"dev1",
            location=b"loc1",
            date=12,
        )
    ),
    le32(0x2) + le64(5) + le32(0) + le32(0) + b"\x06\x00",
]


def case_body() -> list[str]:
    lines = ["# st"]
    lines.extend(store_line(spec) for spec in STORES)
    lines.append("# p")
    lines.extend(f"p {hexs(data)}" for data in P_WIRES)
    return lines


CASES = [("wire", case_body())]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=20 bytes=0200000000000000000000000000000000000000"),
    (
        "wire",
        3,
        "st len=24 bytes=0a0000001503000000000000000000000000000000000000",
    ),
    (
        "wire",
        len(STORES) + 1,
        "p ok=1 errpos=-1 left=0 flags=01000 user=0 rbits=00000 users=- excl=- rights=00000000000000 device=- "
        "location=- date=0 restore=0200000000000000000000000000000000000000",
    ),
    (
        "wire",
        len(STORES) + 3,
        "p ok=1 errpos=-1 left=0 flags=01000 user=0 rbits=00000 users=- excl=- rights=10000000000000 device=- "
        "location=- date=0 restore=0200000000000000000000000000000001000000",
    ),
    (
        "wire",
        len(STORES) + 6,
        "p ok=1 errpos=-1 left=0 flags=01010 user=789 rbits=00000 users=- excl=- rights=00000000000000 device=- "
        "location=6c6f6331 date=0 restore=0a0000001503000000000000000000000000000000000000",
    ),
    (
        "wire",
        len(STORES) + 2,
        "p ok=1 errpos=-1 left=0 flags=01000 user=0 rbits=00000 users=- excl=- rights=10000000000001 device=- "
        "location=- date=0 restore=0200000000000000000000000000000001200000",
    ),
]

EXPECTED_ROWS = {"wire": len(STORES) + len(P_WIRES)}

DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the telegram_api/td_api constructors, the object builders and operator== live in the "
    "business_connected_bot object lane; the nested UserId version branch is judged elsewhere (version 61 pinned)",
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
        timeout=120,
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


def parse_bits(token: str) -> int:
    value = 0
    for index, char in enumerate(token):
        if char == "1":
            value |= 1 << index
    return value


def parse_text(token: str) -> bytes:
    return b"" if token == "-" else bytes.fromhex(token)


def parse_ids(token: str) -> list:
    return [] if token == "-" else [int(part) for part in token.split(",")]


def spec_from_print(row: str) -> dict:
    return dict(
        user=int(field(row, "user")),
        rbits=parse_bits(field(row, "rbits")),
        users=parse_ids(field(row, "users")),
        excl=parse_ids(field(row, "excl")),
        rights=parse_bits(field(row, "rights")),
        device=parse_text(field(row, "device")),
        location=parse_text(field(row, "location")),
        date=int(field(row, "date")),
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

    rows = cpp_lines.get("wire", [])

    # Prediction 1: every `st` row equals the Python-built wire.
    for index, spec in enumerate(STORES):
        expected = hexs(bot_wire(spec))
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

    # Prediction 3: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows[len(STORES) :]):
        spec = spec_from_print(row)
        expected = hexs(bot_wire(spec))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{len(STORES) + index}]: restore disagrees with the model {row!r} != {expected!r}")
            ok = False

    # Prediction 4: the printed `flags=` is that model's first word (bit0 0,
    # bit1 1, bits 2..4 from the printed members).
    for index, row in enumerate(rows[len(STORES) :]):
        spec = spec_from_print(row)
        expected = bits_string(int.from_bytes(bot_wire(spec)[:4], "little"), 5)
        if field(row, "flags") != expected:
            print(f"CHECK FAIL wire[{len(STORES) + index}]: flags disagree with the model {row!r} != {expected}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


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

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

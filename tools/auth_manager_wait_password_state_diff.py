"""Judge `td::AuthManager::WaitPasswordState`: C++ oracle vs Rust.

    uv run python tools/auth_manager_wait_password_state_diff.py
    uv run python tools/auth_manager_wait_password_state_diff.py --selftest
    uv run python tools/auth_manager_wait_password_state_diff.py --dump

The oracle is `tools/fixtures/auth_manager_wait_password_state_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`td/telegram/AuthManager.hpp:15-43`):

  * **no flag word**: ten fields in order -- the TL strings
    `current_client_salt_`, `current_server_salt_`, the int32 `srp_g_`, the
    strings `srp_p_`, `srp_B_`, the int64 `srp_id_`, the string `hint_`, the
    int32-shaped bool `has_recovery_`, the string `email_address_pattern_` and
    the int32-shaped bool `has_secure_values_`;
  * the default object is 44 bytes: six empty string headers (24), the int32,
    the int64 and the two booleans;
  * `store(bool)` writes an int32 0/1 and `parse(bool)` reads
    `fetch_int() != 0`, so a non-canonical int32 (2, -1, INT32_MIN) parses true
    and normalizes to 1 on restore;
  * nothing validates, nothing CHECKs and there is no version branch, so no
    abort pair and a bare `td::TlParser` is enough.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (the
      default, every field, only the scalars, the scalar extremes, arbitrary
      bytes, a 254-byte string with the long header, each boolean alone, and a
      mixed small object) and twenty-four `p` shapes (the empty wire, the
      default object, every truncation boundary, a dropped last byte, the
      non-canonical booleans, trailing bytes, a truncated header and a truncated
      long string, and the scalar extremes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus four derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 44 zero bytes, `ok` iff `errpos == -1` with nothing
      left over, and every restore equals the model of its printed fields.

Unmeasured (printed below): `AuthManager` itself, the state machine, the
`wait_password` DbState factory and the printers need a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/auth_manager_wait_password_state_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/auth_manager_wait_password_state_probe.exe"
WORK = REPO / "work" / "auth_manager_wait_password_state"

I32_MIN = -(1 << 31)
I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def td_string(value: bytes) -> bytes:
    n = len(value)
    if n < 254:
        data = bytes([n]) + value
    elif n < (1 << 24):
        data = bytes([254, n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF]) + value
    else:
        data = bytes([255, n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF, (n >> 24) & 0xFF, 0, 0, 0]) + value
    while len(data) % 4 != 0:
        data += b"\x00"
    return data


def state_wire(
    cs: bytes, ss: bytes, g: int, p: bytes, b: bytes, sid: int, hint: bytes, recovery: int, email: bytes, secure: int
) -> bytes:
    return (
        td_string(cs)
        + td_string(ss)
        + le32(g)
        + td_string(p)
        + td_string(b)
        + le64(sid)
        + td_string(hint)
        + le32(recovery)
        + td_string(email)
        + le32(secure)
    )


LONG_NAME = "hex-" + "41" * 254

# st constructions, written as script lines.
ST_SPECS = [
    "st - - 0 - - 0 - 0 - 0",  # default object
    "st salt1 salt2 3 p1 B1 42 hint1 1 a@b 1",  # every field
    "st cs ss 7 - - -1 - 0 - 0",  # only the scalars differ
    f"st - - {I32_MIN} - - {I64_MAX} - 1 - 1",  # scalar extremes
    "st hex-00ff hex-0102 0 hex-aabb hex-ccdd 0 hex-ee 1 hex-1122 0",  # arbitrary bytes
    f"st {LONG_NAME} - 0 - - 0 - 0 - 0",  # 254-byte string: the long header
    "st - - 5 - - 7 - 1 - 0",  # recovery alone
    "st - - 5 - - 7 - 0 - 1",  # secure values alone
    "st x y 1 z w 2 hint 0 email 1",  # mixed small object
]

# Raw wires the probe parses.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    state_wire(b"", b"", 0, b"", b"", 0, b"", 0, b"", 0),  # default object: 44 zero bytes
    td_string(b"cs"),  # server salt missing -> errpos 4
    td_string(b"cs") + td_string(b"ss"),  # g missing -> errpos 8
    td_string(b"cs") + td_string(b"ss") + le32(3),  # p missing -> errpos 12
    td_string(b"cs") + td_string(b"ss") + le32(3) + td_string(b"p"),  # B missing -> errpos 16
    td_string(b"cs") + td_string(b"ss") + le32(3) + td_string(b"p") + td_string(b"b"),  # id missing -> errpos 20
    td_string(b"cs") + td_string(b"ss") + le32(3) + td_string(b"p") + td_string(b"b") + le64(9),  # hint missing
    state_wire(b"", b"", 0, b"", b"", 0, b"", 0, b"", 0)[:-1],  # last byte dropped -> errpos 40
    state_wire(b"cs", b"ss", 1, b"p", b"b", 2, b"h", 2, b"e", 0),  # recovery 2 -> true, restores 1
    state_wire(b"", b"", 0, b"", b"", 0, b"", -1, b"", 0),  # recovery -1 -> true
    state_wire(b"", b"", 0, b"", b"", 0, b"", 0, b"", 7),  # secure values 7 -> true, restores 1
    state_wire(b"", b"", 0, b"", b"", 0, b"", I32_MIN, b"", 0),  # INT32_MIN recovery -> true
    state_wire(b"", b"", 0, b"", b"", 0, b"", 0, b"", 0) + b"\x00",  # trailing byte -> errpos 44
    state_wire(b"", b"", 0, b"", b"", 0, b"", 0, b"", 0) + b"\x00\x00\x00\x00",  # four trailing bytes
    b"\x02\x00",  # header truncated -> errpos 0
    bytes([5]) + b"abc",  # string data truncated inside the header chunk -> errpos 4
    bytes([254, 5, 0, 0]) + b"hello" + b"\x00\x00\x00" + b"\x00\x00\x00\x00",  # long header, then ss missing
    state_wire(b"A" * 254, b"", 0, b"", b"", 0, b"", 0, b"", 0),  # 254-byte salt round-trip
    state_wire(b"", b"", I32_MIN, b"", b"", I64_MIN, b"", 0, b"", 0),  # scalar extremes round-trip
    state_wire(b"\x00\xff", b"\xfe", -7, b"\x01", b"\x02", -9, b"\x03", 1, b"\x04", 1),  # arbitrary bytes
    td_string(b"cs") + td_string(b"ss") + le32(3) + td_string(b"p") + td_string(b"b") + le64(9) + td_string(b"h")
    + le32(1) + td_string(b"e"),  # secure values missing -> errpos 40
    bytes([254, 5, 0, 0]) + b"hel",  # long string data truncated -> errpos 4
    state_wire(b"c", b"s", 0, b"p", b"b", 0, b"h", 1, b"e", 1),  # small fields with both booleans
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=44 bytes=" + "00" * 44),
    (
        "wire",
        1,
        "st len=56 bytes=0573616c743100000573616c743200000300000002703100024231002a000000000000000568696e74310000010000000361406201000000",
    ),
    (
        "wire",
        8,
        "st len=52 bytes=017800000179000001000000017a00000177000002000000000000000468696e740000000000000005656d61696c000001000000",
    ),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 cs= ss= g=0 p= b= id=0 hint= recovery=0 email= secure=0 restore=" + "00" * 44,
    ),
    (
        "wire",
        11,
        "p ok=0 errpos=4 left=0 cs=6373 ss= g=0 p= b= id=0 hint= recovery=0 email= secure=0 restore=02637300"
        + "00" * 40,
    ),
    (
        "wire",
        16,
        "p ok=0 errpos=28 left=0 cs=6373 ss=7373 g=3 p=70 b=62 id=9 hint= recovery=0 email= secure=0 restore=0263730002737300030000000170000001620000090000000000000000000000000000000000000000000000",
    ),
    (
        "wire",
        18,
        "p ok=1 errpos=-1 left=0 cs=6373 ss=7373 g=1 p=70 b=62 id=2 hint=68 recovery=1 email=65 secure=0 restore=0263730002737300010000000170000001620000020000000000000001680000010000000165000000000000",
    ),
    (
        "wire",
        22,
        "p ok=0 errpos=44 left=0 cs= ss= g=0 p= b= id=0 hint= recovery=0 email= secure=0 restore=" + "00" * 44,
    ),
    (
        "wire",
        25,
        "p ok=0 errpos=4 left=0 cs= ss= g=0 p= b= id=0 hint= recovery=0 email= secure=0 restore=" + "00" * 44,
    ),
    (
        "wire",
        26,
        "p ok=0 errpos=16 left=0 cs=68656c6c6f ss= g=0 p= b= id=0 hint= recovery=0 email= secure=0 restore=0568656c6c6f000000000000000000000000000000000000000000000000000000000000000000000000000000000000",
    ),
    (
        "wire",
        28,
        "p ok=1 errpos=-1 left=0 cs= ss= g=-2147483648 p= b= id=-9223372036854775808 hint= recovery=0 email= secure=0 restore=0000000000000000000000800000000000000000000000000000008000000000000000000000000000000000",
    ),
    (
        "wire",
        29,
        "p ok=1 errpos=-1 left=0 cs=00ff ss=fe g=-7 p=01 b=02 id=-9 hint=03 recovery=1 email=04 secure=1 restore=0200ff0001fe0000f9ffffff0101000001020000f7ffffffffffffff01030000010000000104000001000000",
    ),
    (
        "wire",
        30,
        "p ok=0 errpos=40 left=0 cs=6373 ss=7373 g=3 p=70 b=62 id=9 hint=68 recovery=1 email=65 secure=0 restore=0263730002737300030000000170000001620000090000000000000001680000010000000165000000000000",
    ),
    (
        "wire",
        31,
        "p ok=0 errpos=4 left=0 cs= ss= g=0 p= b= id=0 hint= recovery=0 email= secure=0 restore=" + "00" * 44,
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: AuthManager itself, the state machine, the wait_password "
    "DbState factory and the printers need a live Td",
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


def hex_field(line: str, key: str) -> bytes:
    value = field(line, key)
    return b"" if value == "-" else bytes.fromhex(value)


def parse_name_token(token: str) -> bytes:
    if token == "-":
        return b""
    if token.startswith("hex-"):
        return bytes.fromhex(token[4:])
    return token.encode()


def spec_fields(spec: str):
    tokens = spec.split(" ")
    return (
        parse_name_token(tokens[1]),
        parse_name_token(tokens[2]),
        int(tokens[3]),
        parse_name_token(tokens[4]),
        parse_name_token(tokens[5]),
        int(tokens[6]),
        parse_name_token(tokens[7]),
        tokens[8] == "1",
        parse_name_token(tokens[9]),
        tokens[10] == "1",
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

    # Prediction 1: each st byte string equals the Python-built wire.
    for index, spec in enumerate(ST_SPECS):
        expected = hexs(state_wire(*spec_fields(spec)))
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 44 zero bytes.
    if rows[0] != "st len=44 bytes=" + "00" * 44:
        print(f"CHECK FAIL wire[0]: default object is not 44 zero bytes {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` never leaves a byte.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 4: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = state_wire(
            hex_field(row, "cs"),
            hex_field(row, "ss"),
            int(field(row, "g")),
            hex_field(row, "p"),
            hex_field(row, "b"),
            int(field(row, "id")),
            hex_field(row, "hint"),
            1 if field(row, "recovery") == "1" else 0,
            hex_field(row, "email"),
            1 if field(row, "secure") == "1" else 0,
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r} != {hexs(expected)!r}")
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
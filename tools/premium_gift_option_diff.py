"""Judge `td::PremiumGiftOption`: C++ oracle vs Rust.

    uv run python tools/premium_gift_option_diff.py
    uv run python tools/premium_gift_option_diff.py --selftest
    uv run python tools/premium_gift_option_diff.py --dump

The oracle is `tools/fixtures/premium_gift_option_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the `store`/`parse`
template pair (`PremiumGiftOption.hpp:14-70`):

  * a `uint32` flag word with eight bits in this order: `months != 0`,
    `!currency.empty()`, `amount != 0`, `!bot_url.empty()`,
    `!store_product.empty()`, `is_current` (real), `is_upgrade` (real),
    `!transaction.empty()`;
  * the payload follows in the same field order, each only when its bit is set:
    months (`int32`), currency (TL string), amount (`int64`), bot_url,
    store_product and transaction (TL strings); the two real flags carry no
    payload and sit between the string bits;
  * no validation on the wire, no version branch, no CHECK.

Criteria:

  (a) narration line by line over one fixed case: eight `st` shapes (default,
      months only, currency plus amount, the two real flags, everything, the
      transaction alone, negatives and the extremes) and fifteen `p` shapes
      (default, payload round-trips, a flag byte above bit 7, one missing
      payload per bit, a full row, a truncated last string, trailing bytes and
      an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, every restore equals the model of its printed fields, and every
      flags-only restore is 4 bytes.

Unmeasured (printed below): the `telegram_api` constructor, the two object
getters, `is_valid` and `get_monthly_price` need generated API objects or
runtime state.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/premium_gift_option_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/premium_gift_option_probe.exe"
WORK = REPO / "work" / "premium_gift_option"

I32_MAX = (1 << 31) - 1
I32_MIN = -(1 << 31)
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        head = bytes([size])
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
    else:
        head = bytes([255, size & 255, (size >> 8) & 255, (size >> 16) & 255, (size >> 24) & 255, 0, 0, 0])
    body = head + data
    return body + b"\x00" * (-len(body) % 4)


def option_wire(months: int, current: bool, upgrade: bool, currency: bytes, amount: int, bot: bytes,
                store: bytes, tx: bytes) -> bytes:
    flags = 0
    if months:
        flags |= 1
    if currency:
        flags |= 2
    if amount:
        flags |= 4
    if bot:
        flags |= 8
    if store:
        flags |= 16
    if current:
        flags |= 32
    if upgrade:
        flags |= 64
    if tx:
        flags |= 128
    data = le32(flags)
    if months:
        data += le32(months)
    if currency:
        data += tl_string(currency)
    if amount:
        data += le64(amount)
    if bot:
        data += tl_string(bot)
    if store:
        data += tl_string(store)
    if tx:
        data += tl_string(tx)
    return data


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 - 0 - - -",  # default object
    "st 12 0 0 - 0 - - -",  # months only
    "st 0 0 0 555344 9900 - - -",  # currency plus amount
    "st 0 1 1 - 0 - - -",  # the two real flags, no payload
    "st 12 1 1 555344 9900 68747470733a2f2f62 73746f7265 7478",  # everything
    "st 0 0 0 - 0 - - 7478",  # transaction alone
    "st -3 0 0 - -5 - - -",  # negative months and amount
    f"st {I32_MAX} 1 1 78 {I64_MAX} 79 7a 77",  # extremes
]

# Raw wires the probe parses.
P_WIRES = [
    le32(0),  # default: 4 bytes
    option_wire(12, False, False, b"USD", 9900, b"", b"", b""),  # months, currency, amount
    le32(0x60),  # current and upgrade only
    option_wire(0, False, False, b"", 0, b"", b"", b"tx"),  # transaction only
    le32(0x100),  # bit above the eighth -> errpos 4
    le32(1),  # months claimed, missing -> errpos 4
    le32(2),  # currency claimed, missing -> errpos 4
    le32(4),  # amount claimed, missing -> errpos 4
    le32(8),  # bot_url claimed, missing -> errpos 4
    le32(16),  # store_product claimed, missing -> errpos 4
    le32(128),  # transaction claimed, missing -> errpos 4
    option_wire(1, True, True, b"X", 1, b"b", b"s", b"t"),  # every bit set
    option_wire(1, False, False, b"", 0, b"", b"", b"abcd")[:-2],  # truncated last string
    option_wire(1, False, False, b"", 0, b"", b"", b"") + b"\x00\x00\x00\x00",  # trailing
    b"",  # empty
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=" + "00" * 4),
    ("wire", 1, "st len=8 bytes=010000000c000000"),
    ("wire", 2, "st len=16 bytes=0600000003555344ac26000000000000"),
    ("wire", 3, "st len=4 bytes=60000000"),
    (
        "wire",
        4,
        "st len=44 bytes=ff0000000c00000003555344ac260000000000000968747470733a2f2f6200000573746f7265"
        "000002747800",
    ),
    ("wire", 5, "st len=8 bytes=8000000002747800"),
    ("wire", 6, "st len=16 bytes=05000000fdfffffffbffffffffffffff"),
    (
        "wire",
        7,
        "st len=32 bytes=ff000000ffffff7f01780000ffffffffffffff7f01790000017a000001770000",
    ),
    (
        "wire",
        8,
        "p ok=1 errpos=-1 left=0 months=0 current=0 upgrade=0 currency=- amount=0 bot=- store=- tx=- "
        "restore=00000000",
    ),
    (
        "wire",
        9,
        "p ok=1 errpos=-1 left=0 months=12 current=0 upgrade=0 currency=555344 amount=9900 bot=- store=- tx=- "
        "restore=070000000c00000003555344ac26000000000000",
    ),
    (
        "wire",
        10,
        "p ok=1 errpos=-1 left=0 months=0 current=1 upgrade=1 currency=- amount=0 bot=- store=- tx=- "
        "restore=60000000",
    ),
    (
        "wire",
        11,
        "p ok=1 errpos=-1 left=0 months=0 current=0 upgrade=0 currency=- amount=0 bot=- store=- tx=7478 "
        "restore=8000000002747800",
    ),
    (
        "wire",
        12,
        "p ok=0 errpos=4 left=0 months=0 current=0 upgrade=0 currency=- amount=0 bot=- store=- tx=- "
        "restore=00000000",
    ),
    (
        "wire",
        19,
        "p ok=1 errpos=-1 left=0 months=1 current=1 upgrade=1 currency=58 amount=1 bot=62 store=73 tx=74 "
        "restore=ff00000001000000015800000100000000000000016200000173000001740000",
    ),
    (
        "wire",
        20,
        "p ok=0 errpos=12 left=0 months=1 current=0 upgrade=0 currency=- amount=0 bot=- store=- tx=- "
        "restore=0100000001000000",
    ),
    (
        "wire",
        21,
        "p ok=0 errpos=8 left=0 months=1 current=0 upgrade=0 currency=- amount=0 bot=- store=- tx=- "
        "restore=0100000001000000",
    ),
    (
        "wire",
        22,
        "p ok=0 errpos=0 left=0 months=0 current=0 upgrade=0 currency=- amount=0 bot=- store=- tx=- "
        "restore=00000000",
    ),
]

EXPECTED_ROWS = {"wire": len([line for line in WIRE if not line.startswith("#")])}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "object face: the telegram_api constructor, the two object getters, is_valid and "
    "get_monthly_price need generated API objects or runtime state",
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


def hex_or_empty(text: str) -> bytes:
    return b"" if text == "-" else bytes.fromhex(text)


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
        tokens = spec.split(" ")
        expected = hexs(
            option_wire(
                int(tokens[1]),
                tokens[2] == "1",
                tokens[3] == "1",
                hex_or_empty(tokens[4]),
                int(tokens[5]),
                hex_or_empty(tokens[6]),
                hex_or_empty(tokens[7]),
                hex_or_empty(tokens[8]),
            )
        )
        row = rows[index]
        if row.startswith("st len=") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is exactly 4 zero bytes.
    if rows[0] != "st len=4 bytes=" + "00" * 4:
        print(f"CHECK FAIL wire[0]: default object is not 4 zero bytes {rows[0]!r}")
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

    # Predictions 4 and 5: every restore equals the model of its printed fields,
    # and flags-only rows restore to 4 bytes.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = option_wire(
            int(field(row, "months")),
            field(row, "current") == "1",
            field(row, "upgrade") == "1",
            hex_or_empty(field(row, "currency")),
            int(field(row, "amount")),
            hex_or_empty(field(row, "bot")),
            hex_or_empty(field(row, "store")),
            hex_or_empty(field(row, "tx")),
        )
        if field(row, "restore") != hexs(expected):
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the model {row!r}")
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

    for path in (args.cpp, args.rs):
        if not Path(path).exists():
            print(f"MISSING {path}")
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
        rs_rc, rs_out, rs_err = run(Path(args.rs), script, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc} {cpp_err!r} {rs_err!r}")
            return 1
        if cpp_rc != 0:
            print(f"FAIL {name}: both sides exited {cpp_rc}: {cpp_err!r} {rs_err!r}")
            return 1
        cpp_lines[name] = cpp_out
        total_lines += len(cpp_out) + len(rs_out)
        if args.dump:
            dump(cpp_lines)
            return 0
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
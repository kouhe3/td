"""Judge `td::SuggestedPost`: C++ oracle vs Rust.

    uv run python tools/suggested_post_diff.py
    uv run python tools/suggested_post_diff.py --selftest
    uv run python tools/suggested_post_diff.py --dump

The oracle is `tools/fixtures/suggested_post_probe.cpp` over `libtdcore.a` (no
`Td`, no actor). The judged face is the `store`/`parse` template pair
(`td/telegram/SuggestedPost.hpp:18-52`), composed with the already judged
`SuggestedPostPrice` wire (`SuggestedPostPrice.hpp:14-34`, F583/F584):

  * a `uint32` flag word with four bits in `STORE_FLAG` order: `is_accepted_`
    and `is_rejected_` (real, no payload), `!price_.is_empty()` and
    `schedule_date_ != 0`;
  * `SuggestedPostPrice::is_empty()` is `type_ == Type::None`, so a nonzero
    amount alone does not make the price present, while a `Type::Star` price
    with amount zero does; then the nested price (its own derived
    `amount != 0` bit, the always-written `type_` int32, the optional int64
    amount) and the `int32` date; the default object is four bytes;
  * nothing validates, but `store` recomputes both derived bits: a wire with
    bit2 set and a parsed `type_ == None` re-stores without the price segment,
    and bit3 with a zero date disappears the same way -- `ok` stays true;
  * no CHECK and no version branch, so no abort pair and a bare `TlParser`.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (default,
      accepted, rejected, both, price without amount, price with a negative
      amount, type None with an amount that is dropped, date only, everything)
      and twenty-one `p` shapes (default, truncations, unknown bits in both
      flag words, the two derived drops, non-canonical price wires, negative
      and extreme dates, trailing bytes and an empty wire);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus four derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is exactly 4 zero bytes, `ok` iff `errpos == -1` with nothing left
      over, and every restore equals `store(printed fields)` with both derived
      bits recomputed.

Unmeasured (printed below): the constructors, `get_suggested_post`,
`get_input_suggested_post`, `get_suggested_post_info_object`,
`get_input_suggested_post_info_object`, `clone` and `operator==` need a live
`Td` or `telegram_api` objects.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/suggested_post_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/suggested_post_probe.exe"
WORK = REPO / "work" / "suggested_post"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def price_wire(ptype: int, amount: int) -> bytes:
    has_amount = amount != 0
    data = le32(1 if has_amount else 0) + le32(ptype)
    if has_amount:
        data += le64(amount)
    return data


def post_wire(accepted: bool, rejected: bool, ptype: int, amount: int, date: int) -> bytes:
    has_price = ptype != 0  # `SuggestedPostPrice::is_empty()` is `type_ == None`
    has_date = date != 0
    flags = 0
    if accepted:
        flags |= 1
    if rejected:
        flags |= 2
    if has_price:
        flags |= 4
    if has_date:
        flags |= 8
    data = le32(flags)
    if has_price:
        data += price_wire(ptype, amount)
    if has_date:
        data += le32(date)
    return data


# st constructions, written as script lines.
ST_SPECS = [
    "st 0 0 0 0 0",  # default object
    "st 1 0 0 0 0",  # accepted alone
    "st 0 1 0 0 0",  # rejected alone
    "st 1 1 0 0 0",  # both real bits
    "st 0 0 1 0 0",  # Type::Star without an amount is a present price
    "st 0 0 1 100000000 0",  # price with an amount
    "st 0 0 0 5 0",  # Type::None drops the amount: the price segment is absent
    "st 0 0 0 0 1700000000",  # date only
    "st 1 1 2 -100 1600000000",  # both flags, price with a negative amount, date
]

# Raw wires the probe parses.
P_WIRES = [
    b"",  # empty wire -> errpos 0
    le32(0),  # default object: 4 zero bytes
    b"\x00\x00",  # truncated flag word -> errpos 0
    le32(1),  # accepted alone
    le32(2),  # rejected alone
    le32(3),  # both real bits
    le32(4) + price_wire(0, 0),  # price present but empty: bit2 dropped on restore
    le32(4) + price_wire(1, 0),  # Star with amount 0 survives
    le32(4) + price_wire(1, 5),  # Star with an amount
    le32(4) + price_wire(-7, -3),  # out-of-enum type and a negative amount
    le32(4) + price_wire(0, 5),  # None with an amount: the whole segment is dropped
    le32(8) + le32(0),  # bit3 with a zero date: dropped on restore
    le32(8) + le32(-5),  # negative date survives
    le32(8) + le32(-(1 << 31)),  # INT32_MIN date
    le32(15) + price_wire(2, 100) + le32(1600000000),  # every bit and segment
    le32(0x10) + le32(0),  # outer bit above the fourth -> errpos 4, no early return
    le32(4) + le32(2) + le32(1),  # price flag bit above the first -> errpos 8
    le32(4),  # price bit set, price wire missing -> errpos 4
    le32(8),  # date bit set, date missing -> the failed fetch starts at 4
    le32(0) + b"\x00",  # trailing byte -> errpos 4
    le32(4) + le32(1) + le32(1),  # price says an amount is present, none follows
    le32(15) + price_wire(1, 8) + b"\x00\x00",  # truncated date after a full price
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=" + "00" * 4),
    ("wire", 4, "st len=12 bytes=040000000000000001000000"),
    ("wire", 5, "st len=20 bytes=04000000010000000100000000e1f50500000000"),
    ("wire", 6, "st len=4 bytes=00000000"),
    ("wire", 8, "st len=24 bytes=0f00000001000000020000009cffffffffffffff00105e5f"),
    (
        "wire",
        15,
        "p ok=1 errpos=-1 left=0 accepted=0 rejected=0 ptype=0 amount=0 date=0 restore=00000000",
    ),
    (
        "wire",
        16,
        "p ok=1 errpos=-1 left=0 accepted=0 rejected=0 ptype=1 amount=0 date=0 restore=040000000000000001000000",
    ),
    (
        "wire",
        19,
        "p ok=1 errpos=-1 left=0 accepted=0 rejected=0 ptype=0 amount=5 date=0 restore=00000000",
    ),
    (
        "wire",
        23,
        "p ok=1 errpos=-1 left=0 accepted=1 rejected=1 ptype=2 amount=100 date=1600000000 restore=0f0000000100000002000000640000000000000000105e5f",
    ),
    (
        "wire",
        29,
        "p ok=0 errpos=12 left=0 accepted=0 rejected=0 ptype=1 amount=0 date=0 restore=040000000000000001000000",
    ),
    (
        "wire",
        30,
        "p ok=0 errpos=20 left=0 accepted=1 rejected=1 ptype=1 amount=8 date=0 restore=0700000001000000010000000800000000000000",
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Four derived predictions over every row, not single cells.
DERIVED_CELLS = 4

UNMEASURED = [
    "object face: the constructors, get_suggested_post, "
    "get_input_suggested_post, get_suggested_post_info_object, "
    "get_input_suggested_post_info_object, clone and operator== need a live "
    "Td or telegram_api objects",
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


def spec_fields(spec: str):
    tokens = spec.split(" ")
    return tokens[1] == "1", tokens[2] == "1", int(tokens[3]), int(tokens[4]), int(tokens[5])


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
        expected = hexs(post_wire(*spec_fields(spec)))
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

    # Prediction 4: every restore equals the store model of its printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = post_wire(
            field(row, "accepted") == "1",
            field(row, "rejected") == "1",
            int(field(row, "ptype")),
            int(field(row, "amount")),
            int(field(row, "date")),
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
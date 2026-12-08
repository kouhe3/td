"""Judge `td::InputInvoice::Invoice`: C++ oracle vs Rust.

    uv run python tools/input_invoice_invoice_diff.py
    uv run python tools/input_invoice_invoice_diff.py --selftest
    uv run python tools/input_invoice_invoice_diff.py --dump

The oracle is `tools/fixtures/input_invoice_invoice_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the nested
`InputInvoice::Invoice` `store`/`parse` pair (`td/telegram/InputInvoice.hpp:20-94`;
the struct is `InputInvoice.h:34-58`) including `LabeledPricePart`
(`LabeledPricePart.h:40-49`):

  * a twelve-bit `uint32` flag word: bits 0..7 the eight real booleans, bits
    8..11 derived from `max_tip_amount != 0`, a non-empty recurring URL, a
    non-empty terms URL and `subscription_period != 0`;
  * the always-written currency (TL string) and the price parts (an int32 count
    then, per element, a label TL string and an int64 amount), the optional tip
    (int64 plus a `vector<int64>`), the two optional URLs and the optional int32
    period;
  * no version branch, no `CHECK`, no validation; unknown bits record an error
    at offset 4 and parsing continues; a `vector<T>` count is refused when the
    remaining byte count is smaller.

Criteria:

  (a) narration line by line over one fixed case: twelve `st` shapes (the
      default object, a minimal invoice, all eight booleans, a tip with two
      suggestions, both URLs, a negative and a positive period, an empty
      label, a 300-byte currency, two negative amounts and a 300-byte label)
      and eighteen `p` wires (each derived bit, the three round trips, unknown
      bits, empty and truncated wires, both vector count guards, a truncated
      label and amount, and a trailing word);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, every printed
      field equals the Python parse, `ok` iff `errpos == -1` with nothing left
      over, the restore equals the Python store of the parsed value, and the
      vector counts follow the guard.

Unmeasured (printed below): the outer `InputInvoice::store`/`parse` needs
`context()` through `Photo`/`MessageExtendedMedia` (F602); the `telegram_api`
constructors, `operator==` and the object face are outside this lane.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/input_invoice_invoice_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/input_invoice_invoice_probe.exe"
WORK = REPO / "work" / "input_invoice_invoice"

FLAG_TIP = 1 << 8
FLAG_RECURRING = 1 << 9
FLAG_TERMS = 1 << 10
FLAG_PERIOD = 1 << 11


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(value: bytes) -> bytes:
    size = len(value)
    if size < 254:
        head = bytes([size])
        stored = size + 1
    elif size < (1 << 24):
        head = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
        stored = size + 4
    else:
        head = bytes([255]) + size.to_bytes(4, "little") + b"\x00\x00\x00"
        stored = size + 8
    return head + value + b"\x00" * ((-stored) % 4)


def default_invoice(**overrides) -> dict:
    invoice = {
        "currency": b"",
        "parts": [],
        "subscription_period": 0,
        "max_tip_amount": 0,
        "suggested": [],
        "recurring": b"",
        "terms": b"",
        "is_test": False,
        "need_name": False,
        "need_phone_number": False,
        "need_email_address": False,
        "need_shipping_address": False,
        "is_flexible": False,
        "send_phone_number_to_provider": False,
        "send_email_address_to_provider": False,
    }
    invoice.update(overrides)
    return invoice


def flags_of(invoice: dict) -> int:
    flags = 0
    real = [
        "is_test",
        "need_name",
        "need_phone_number",
        "need_email_address",
        "need_shipping_address",
        "is_flexible",
        "send_phone_number_to_provider",
        "send_email_address_to_provider",
    ]
    for bit, name in enumerate(real):
        if invoice[name]:
            flags |= 1 << bit
    if invoice["max_tip_amount"] != 0:
        flags |= FLAG_TIP
    if invoice["recurring"]:
        flags |= FLAG_RECURRING
    if invoice["terms"]:
        flags |= FLAG_TERMS
    if invoice["subscription_period"] != 0:
        flags |= FLAG_PERIOD
    return flags


def invoice_store(invoice: dict) -> bytes:
    flags = flags_of(invoice)
    data = le32(flags) + tl_string(invoice["currency"]) + le32(len(invoice["parts"]))
    for label, amount in invoice["parts"]:
        data += tl_string(label) + le64(amount)
    if flags & FLAG_TIP:
        data += le64(invoice["max_tip_amount"]) + le32(len(invoice["suggested"]))
        for amount in invoice["suggested"]:
            data += le64(amount)
    if flags & FLAG_RECURRING:
        data += tl_string(invoice["recurring"])
    if flags & FLAG_TERMS:
        data += tl_string(invoice["terms"])
    if flags & FLAG_PERIOD:
        data += le32(invoice["subscription_period"])
    return data


class Reader:
    """`TlParser`: the first failure records its offset and later fetches read zeros."""

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self.err = None

    def left(self) -> int:
        return 0 if self.err is not None else len(self.data) - self.pos

    def fail(self) -> None:
        if self.err is None:
            self.err = self.pos
        self.pos = len(self.data)

    def take(self, size: int):
        if self.err is not None:
            return None
        if len(self.data) - self.pos < size:
            self.fail()
            return None
        out = self.data[self.pos : self.pos + size]
        self.pos += size
        return out

    def i32(self) -> int:
        chunk = self.take(4)
        return 0 if chunk is None else int.from_bytes(chunk, "little", signed=True)

    def i64(self) -> int:
        chunk = self.take(8)
        return 0 if chunk is None else int.from_bytes(chunk, "little", signed=True)

    def string(self) -> bytes:
        """`fetch_string` (`tl_parsers.h:122-171`): the short form consumes only
        the 4-byte header chunk plus `(len >> 2) << 2`."""
        if self.err is not None:
            return b""
        if len(self.data) - self.pos < 4:
            self.fail()
            return b""
        header = self.pos
        self.pos += 4
        first = self.data[header]
        if first < 254:
            size = first
            data_start = header + 1
            aligned = (size >> 2) << 2
        elif first == 254:
            size = self.data[header + 1] | (self.data[header + 2] << 8) | (self.data[header + 3] << 16)
            data_start = header + 4
            aligned = (size + 3) & ~3
        else:
            if len(self.data) - self.pos < 4:
                self.fail()
                return b""
            self.pos += 4
            size = int.from_bytes(self.data[header + 1 : header + 8], "little")
            data_start = header + 8
            aligned = (size + 3) & ~3
        if len(self.data) - self.pos < aligned:
            self.fail()
            return b""
        self.pos += aligned
        return self.data[data_start : data_start + size]

    def vector_len(self):
        """`parse(vector)`: the count is read as uint32 and refused when the
        remaining byte count is smaller."""
        size = self.i32() & 0xFFFFFFFF
        if self.left() < size:
            self.fail()
            return None
        return size


def invoice_parse(data: bytes):
    reader = Reader(data)
    flags = reader.i32() & 0xFFFFFFFF
    if flags & ~0xFFF:
        reader.fail()
    invoice = default_invoice()
    invoice["currency"] = reader.string()
    count = reader.vector_len()
    if count is not None:
        invoice["parts"] = [(reader.string(), reader.i64()) for _ in range(count)]
    if flags & FLAG_TIP:
        invoice["max_tip_amount"] = reader.i64()
        suggested = reader.vector_len()
        if suggested is not None:
            invoice["suggested"] = [reader.i64() for _ in range(suggested)]
    if flags & FLAG_RECURRING:
        invoice["recurring"] = reader.string()
    if flags & FLAG_TERMS:
        invoice["terms"] = reader.string()
    if flags & FLAG_PERIOD:
        invoice["subscription_period"] = reader.i32()
    for bit, name in enumerate(
        [
            "is_test",
            "need_name",
            "need_phone_number",
            "need_email_address",
            "need_shipping_address",
            "is_flexible",
            "send_phone_number_to_provider",
            "send_email_address_to_provider",
        ]
    ):
        invoice[name] = bool(flags & (1 << bit))
    if reader.err is None and reader.pos != len(data):
        reader.fail()
    return invoice, reader.err, reader.left()


LONG_BYTES = bytes(range(256)) + bytes(range(44))


def spec_store(args) -> bytes:
    parts = []
    for item in args[9].split(","):
        if item == "-":
            continue
        label, amount = item.split(":")
        parts.append((decode_hex(label), int(amount)))
    suggested = [] if args[11] == "-" else [int(item) for item in args[11].split(",")]
    return invoice_store(
        default_invoice(
            is_test=bool(int(args[0])),
            need_name=bool(int(args[1])),
            need_phone_number=bool(int(args[2])),
            need_email_address=bool(int(args[3])),
            need_shipping_address=bool(int(args[4])),
            is_flexible=bool(int(args[5])),
            send_phone_number_to_provider=bool(int(args[6])),
            send_email_address_to_provider=bool(int(args[7])),
            currency=decode_hex(args[8]),
            parts=parts,
            max_tip_amount=int(args[10]),
            suggested=suggested,
            recurring=decode_hex(args[12]),
            terms=decode_hex(args[13]),
            subscription_period=int(args[14]),
        )
    )


ST_SPECS = [
    "0 0 0 0 0 0 0 0 - - 0 - - - 0",  # the default object: 12 bytes
    "0 0 0 0 0 0 0 0 555344 6c626c:100 0 - - - 0",  # a minimal invoice: USD, one part
    "1 1 1 1 1 1 1 1 - - 0 - - - 0",  # all eight real booleans: flags 0xff
    "0 0 0 0 0 0 0 0 555344 6c626c:100 1000 50,100 - - 0",  # a tip with two suggestions
    "0 0 0 0 0 0 0 0 555344 6c626c:100 0 - 68747470733a2f2f61 - 0",  # a recurring URL
    "0 0 0 0 0 0 0 0 555344 6c626c:100 0 - - 68747470733a2f2f62 0",  # a terms URL
    "0 0 0 0 0 0 0 0 555344 6c626c:100 0 - - - 2592000",  # a positive period
    "0 0 0 0 0 0 0 0 555344 6c626c:100 0 - - - -5",  # a negative period still sets bit11
    "0 0 0 0 0 0 0 0 - -:5 0 - - - 0",  # an empty label
    f"0 0 0 0 0 0 0 0 {LONG_BYTES.hex()} 6c626c:100 0 - - - 0",  # a 300-byte currency
    "0 0 0 0 0 0 0 0 555344 61:-1,62:-2 0 - - - 0",  # two negative amounts
    f"0 0 0 0 0 0 0 0 555344 {LONG_BYTES.hex()}:7 0 - - - 0",  # a 300-byte label
    "0 0 0 0 0 0 0 0 555344 6c626c:100 -1000 - - - 0",  # a negative tip still sets bit8
]

P_WIRES = [
    le32(0) + tl_string(b"") + le32(0),  # the default wire
    le32(0) + tl_string(b"USD") + le32(1) + tl_string(b"lbl") + le64(100),  # a minimal invoice
    le32(0xFF) + tl_string(b"") + le32(0),  # all eight real booleans
    le32(0x1000) + tl_string(b"") + le32(0),  # an unknown bit -> errpos 4
    b"",  # empty wire -> errpos 0
    le32(0) + tl_string(b"USD"),  # the price parts count is missing -> errpos 8
    le32(0) + tl_string(b"USD") + le32(5) + b"\x00\x00\x00\x00",  # count 5 against 4 bytes -> guard
    le32(0) + tl_string(b"USD") + le32(1) + bytes([5, 0, 0, 0]),  # a 5-byte label body is missing
    le32(0) + tl_string(b"USD") + le32(1) + tl_string(b"lbl") + le64(1) + le32(0),  # a trailing word
    le32(FLAG_TIP) + tl_string(b"USD") + le32(0),  # the tip bit without a payload -> errpos 12
    le32(FLAG_TIP) + tl_string(b"USD") + le32(0) + le64(10) + le32(9) + le64(1),  # suggested count 9 vs 8 bytes
    le32(FLAG_TIP) + tl_string(b"USD") + le32(0) + le64(0) + le32(0),  # bit8 with tip 0 drops bit8
    le32(FLAG_RECURRING) + tl_string(b"USD") + le32(0) + tl_string(b""),  # an empty recurring URL drops bit9
    le32(FLAG_TERMS) + tl_string(b"USD") + le32(0) + tl_string(b""),  # an empty terms URL drops bit10
    le32(FLAG_PERIOD) + tl_string(b"USD") + le32(0) + le32(0),  # period 0 drops bit11
    le32(0) + tl_string(b"USD") + le32(1) + tl_string(b"lbl") + le64(-5),  # a negative amount
    le32(0) + tl_string(b"") + le32(1) + tl_string(b"") + le64(7),  # an empty label
    (
        le32(0xFFF)
        + tl_string(b"USD")
        + le32(1)
        + tl_string(b"lbl")
        + le64(100)
        + le64(1000)
        + le32(1)
        + le64(50)
        + tl_string(b"https://a")
        + tl_string(b"https://b")
        + le32(2592000)
    ),  # every bit with a full payload
]

WIRE = ["# st"] + [f"st {spec}" for spec in ST_SPECS] + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

SELFTEST_CELLS = [
    ("wire", 0, "st len=12 bytes=000000000000000000000000"),
    (
        "wire",
        3,
        "st len=52 bytes=000100000355534401000000036c626c6400000000000000e803000000000000020000003200000000000000"
        "6400000000000000",
    ),
    ("wire", 6, "st len=28 bytes=000800000355534401000000036c626c6400000000000000008d2700"),
    ("wire", 12, "st len=36 bytes=000100000355534401000000036c626c640000000000000018fcffffffffffff00000000"),
    (
        "wire",
        13,
        "p ok=1 errpos=-1 left=0 test=0 need_name=0 need_phone=0 need_email=0 need_ship=0 flexible=0 send_phone=0 "
        "send_email=0 currency=- parts=- tip=0 suggested=- recurring=- terms=- period=0 "
        "restore=000000000000000000000000",
    ),
    (
        "wire",
        15,
        "p ok=1 errpos=-1 left=0 test=1 need_name=1 need_phone=1 need_email=1 need_ship=1 flexible=1 send_phone=1 "
        "send_email=1 currency=- parts=- tip=0 suggested=- recurring=- terms=- period=0 "
        "restore=ff0000000000000000000000",
    ),
    (
        "wire",
        16,
        "p ok=0 errpos=4 left=0 test=0 need_name=0 need_phone=0 need_email=0 need_ship=0 flexible=0 send_phone=0 "
        "send_email=0 currency=- parts=- tip=0 suggested=- recurring=- terms=- period=0 "
        "restore=000000000000000000000000",
    ),
    (
        "wire",
        19,
        "p ok=0 errpos=12 left=0 test=0 need_name=0 need_phone=0 need_email=0 need_ship=0 flexible=0 send_phone=0 "
        "send_email=0 currency=555344 parts=- tip=0 suggested=- recurring=- terms=- period=0 "
        "restore=000000000355534400000000",
    ),
    (
        "wire",
        20,
        "p ok=0 errpos=16 left=0 test=0 need_name=0 need_phone=0 need_email=0 need_ship=0 flexible=0 send_phone=0 "
        "send_email=0 currency=555344 parts=-:0 tip=0 suggested=- recurring=- terms=- period=0 "
        "restore=000000000355534401000000000000000000000000000000",
    ),
    (
        "wire",
        23,
        "p ok=0 errpos=24 left=0 test=0 need_name=0 need_phone=0 need_email=0 need_ship=0 flexible=0 send_phone=0 "
        "send_email=0 currency=555344 parts=- tip=10 suggested=- recurring=- terms=- period=0 "
        "restore=0001000003555344000000000a0000000000000000000000",
    ),
    (
        "wire",
        24,
        "p ok=1 errpos=-1 left=0 test=0 need_name=0 need_phone=0 need_email=0 need_ship=0 flexible=0 send_phone=0 "
        "send_email=0 currency=555344 parts=- tip=0 suggested=- recurring=- terms=- period=0 "
        "restore=000000000355534400000000",
    ),
    (
        "wire",
        30,
        "p ok=1 errpos=-1 left=0 test=1 need_name=1 need_phone=1 need_email=1 need_ship=1 flexible=1 send_phone=1 "
        "send_email=1 currency=555344 parts=6c626c:100 tip=1000 suggested=50 recurring=68747470733a2f2f61 "
        "terms=68747470733a2f2f62 period=2592000 "
        "restore=ff0f00000355534401000000036c626c6400000000000000e803000000000000010000003200000000000000"
        "0968747470733a2f2f6100000968747470733a2f2f620000008d2700",
    ),
]

DERIVED_CELLS = 5

UNMEASURED = [
    "the outer InputInvoice::store/parse needs context() through Photo/MessageExtendedMedia (F602); the "
    "telegram_api constructors, operator== and the object face are outside this lane",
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


def decode_hex(text: str) -> bytes:
    return b"" if text == "-" else bytes.fromhex(text)


def parts_text(parts) -> str:
    if not parts:
        return "-"
    return ",".join(f"{hexs(label)}:{amount}" for label, amount in parts)


def amounts_text(amounts) -> str:
    if not amounts:
        return "-"
    return ",".join(str(amount) for amount in amounts)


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

    # Prediction 1: each st byte string equals the Python store model.
    for index, spec in enumerate(ST_SPECS):
        expected = hexs(spec_store(spec.split(" ")))
        row = rows[index]
        if row.startswith("st ") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2..5: parse rows against the Python parser and store model.
    offset = len(ST_SPECS)
    for index_in_wires, data in enumerate(P_WIRES):
        index = offset + index_in_wires
        invoice, err, left = invoice_parse(data)
        row = rows[index]
        expected = [
            field(row, "ok") == str(0 if err is not None else 1),
            field(row, "errpos") == str(-1 if err is None else err),
            field(row, "left") == str(left),
            field(row, "test") == str(1 if invoice["is_test"] else 0),
            field(row, "need_name") == str(1 if invoice["need_name"] else 0),
            field(row, "need_phone") == str(1 if invoice["need_phone_number"] else 0),
            field(row, "need_email") == str(1 if invoice["need_email_address"] else 0),
            field(row, "need_ship") == str(1 if invoice["need_shipping_address"] else 0),
            field(row, "flexible") == str(1 if invoice["is_flexible"] else 0),
            field(row, "send_phone") == str(1 if invoice["send_phone_number_to_provider"] else 0),
            field(row, "send_email") == str(1 if invoice["send_email_address_to_provider"] else 0),
            decode_hex(field(row, "currency")) == invoice["currency"],
            field(row, "parts") == parts_text(invoice["parts"]),
            int(field(row, "tip")) == invoice["max_tip_amount"],
            field(row, "suggested") == amounts_text(invoice["suggested"]),
            decode_hex(field(row, "recurring")) == invoice["recurring"],
            decode_hex(field(row, "terms")) == invoice["terms"],
            int(field(row, "period")) == invoice["subscription_period"],
            field(row, "restore") == hexs(invoice_store(invoice)),
        ]
        if not all(expected):
            print(f"CHECK FAIL wire[{index}]: parser/store model disagrees with the row {row!r}")
            ok = False
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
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
        script.write_text(script_text(body), encoding="utf-8")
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
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""Judge `td::ProfileShareTheme::ThemeEmoji`: C++ oracle vs Rust.

    uv run python tools/profile_share_theme_theme_emoji_diff.py
    uv run python tools/profile_share_theme_theme_emoji_diff.py --selftest
    uv run python tools/profile_share_theme_theme_emoji_diff.py --dump

The oracle is `tools/fixtures/profile_share_theme_theme_emoji_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the nested struct's
`store`/`parse` pair (`td/telegram/ProfileShareTheme.hpp:17-47`; the struct is
`ProfileShareTheme.h:27-39`):

  * a `uint32` flag word with two bits, both derived: bit0 `!emoji_.empty()`,
    bit1 `custom_emoji_id_.is_valid()` (the int64 id is not zero);
  * the optional `emoji_` (a TL string) then the optional `custom_emoji_id_`
    (an int64);
  * parse does not validate: a hand-written wire can set bit1 with id 0, which
    the restore drops, and a negative id stays valid; the default object is four
    zero bytes;
  * no `CHECK`, no versioned field, no parse-time reset: nothing aborts.

Criteria:

  (a) narration line by line over one fixed case: nine `st` shapes (the default
      object, each flag alone, both flags, an empty emoji with an id, a negative
      id, a 260-byte emoji, a four-byte UTF-8 emoji and the int64 extreme) and
      fourteen `p` wires (the default, each flag alone, both, a non-canonical
      bit with an empty payload, an unknown bit above the second, truncation at
      every field, a missing string body, a long string and trailing bytes);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: nothing here has a `CHECK`/`UNREACHABLE` path;
  (d) `--selftest`: hand-pinned cells plus five derived predictions over every
      row -- each `st` byte string equals the Python-built wire, the default
      object is four zero bytes, `ok` iff `errpos == -1` with nothing left over,
      the restore equals the store model of the printed fields, and every
      printed field equals the Python parser.

Unmeasured (printed below): the enclosing `ProfileShareTheme` wire (blocked by
`context()` in the F602 screen), `operator==`, the `.cpp` constructors and the
object face need `Td`/the higher layer.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/profile_share_theme_theme_emoji_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/profile_share_theme_theme_emoji_probe.exe"
WORK = REPO / "work" / "profile_share_theme_theme_emoji"

LONG_EMOJI = "e" * 260
UTF8_EMOJI = "\U0001f600"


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


def emoji_wire(emoji: bytes, custom_emoji_id: int) -> bytes:
    flags = (1 if emoji else 0) | (2 if custom_emoji_id != 0 else 0)
    data = le32(flags)
    if emoji:
        data += tl_string(emoji)
    if custom_emoji_id != 0:
        data += le64(custom_emoji_id)
    return data


ST_SPECS = [
    "st - 0",  # the default object: four zero bytes
    "st hi 0",  # bit0 alone
    "st - 7",  # bit1 alone
    "st hi 7",  # both bits
    'st "" 7',  # an empty emoji with an id: bit0 stays clear
    "st hi -3",  # a negative id is still valid
    f"st {LONG_EMOJI} 0",  # a 260-byte emoji: the fe prefix
    f"st {UTF8_EMOJI} 0",  # a four-byte UTF-8 emoji
    "st - 9223372036854775807",  # the int64 maximum
]

P_WIRES = [
    le32(0),  # the default object
    le32(1) + tl_string(b"hi"),  # bit0 and its string
    le32(2) + le64(7),  # bit1 and its id
    le32(3) + tl_string(b"hi") + le64(7),  # both
    le32(1) + tl_string(b""),  # bit0 set but the string is empty: derived -> drops
    le32(2) + le64(0),  # bit1 set but the id is zero: is_valid -> drops
    le32(4),  # an unknown bit above the second -> errpos 4
    b"",  # empty wire -> errpos 0
    le32(1),  # bit0 set but the string is missing -> errpos 4
    le32(2) + le32(5),  # bit1 set but the id is truncated -> errpos 8
    le32(0) + le32(0),  # one trailing word -> errpos 4
    le32(1) + tl_string(("x" * 260).encode()),  # a long string
    le32(1) + bytes([5, 0, 0, 0]),  # a 5-byte string body is missing -> errpos 8
    le32(3) + tl_string(b"hi"),  # bit1 set but the id is missing -> errpos 8
]

WIRE = ["# st"] + ST_SPECS + ["# p"] + [f"p {hexs(data)}" for data in P_WIRES]

CASES = [("wire", WIRE)]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "st len=4 bytes=00000000"),
    ("wire", 3, "st len=16 bytes=03000000026869000700000000000000"),
    ("wire", 7, "st len=12 bytes=0100000004f09f9880000000"),
    ("wire", 9, 'p ok=1 errpos=-1 left=0 emoji="" id=0 restore=00000000'),
    (
        "wire",
        12,
        "p ok=1 errpos=-1 left=0 emoji=hi id=7 restore=03000000026869000700000000000000",
    ),
    ("wire", 13, 'p ok=1 errpos=-1 left=0 emoji="" id=0 restore=00000000'),
    ("wire", 14, 'p ok=1 errpos=-1 left=0 emoji="" id=0 restore=00000000'),
    ("wire", 15, 'p ok=0 errpos=4 left=0 emoji="" id=0 restore=00000000'),
    ("wire", 17, 'p ok=0 errpos=4 left=0 emoji="" id=0 restore=00000000'),
    ("wire", 18, 'p ok=0 errpos=4 left=0 emoji="" id=0 restore=00000000'),
    ("wire", 21, 'p ok=0 errpos=8 left=0 emoji="" id=0 restore=00000000'),
    (
        "wire",
        22,
        'p ok=0 errpos=8 left=0 emoji=hi id=0 restore=0100000002686900',
    ),
]

EXPECTED_ROWS = {"wire": len(ST_SPECS) + len(P_WIRES)}

# Five derived predictions over every row, not single cells.
DERIVED_CELLS = 5

UNMEASURED = [
    "the enclosing ProfileShareTheme wire is blocked by context() in the F602 screen; "
    "operator==, the .cpp constructors and the object face need Td",
]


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
        if self.err is not None:
            return b""
        if len(self.data) - self.pos < 4:
            self.fail()
            return b""
        header = self.pos
        self.pos += 4
        first = self.data[header]
        if first == 254:
            size = self.data[header + 1] | (self.data[header + 2] << 8) | (self.data[header + 3] << 16)
            data_start = header + 4
            aligned = (size + 3) & ~3
        elif first == 255:
            if len(self.data) - self.pos < 4:
                self.fail()
                return b""
            self.pos += 4
            size = int.from_bytes(self.data[header + 1 : header + 8], "little")
            data_start = header + 8
            aligned = (size + 3) & ~3
        else:
            size = first
            data_start = header + 1
            aligned = (size >> 2) << 2
        if len(self.data) - data_start < aligned:
            self.fail()
            return b""
        self.pos += aligned
        return self.data[data_start : data_start + size]


def emoji_parse(data: bytes):
    reader = Reader(data)
    flags = reader.i32() & 0xFFFFFFFF
    if flags & ~0x3:
        reader.fail()
    emoji = reader.string() if flags & 1 else b""
    custom_emoji_id = reader.i64() if flags & 2 else 0
    if reader.err is None and reader.pos != len(data):
        reader.fail()
    return {"emoji": emoji, "id": custom_emoji_id}, reader.err, reader.left()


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


def unescape(text: str) -> bytes:
    if text == '""':
        return b""
    raw = text.encode("utf-8")
    out = bytearray()
    index = 0
    while index < len(raw):
        if raw[index] == 0x5C and index + 1 < len(raw) and raw[index + 1] == 0x78:
            out.append(int(raw[index + 2 : index + 4], 16))
            index += 4
        else:
            out.append(raw[index])
            index += 1
    return bytes(out)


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
            emoji_wire(
                b"" if tokens[1] == "-" else unescape(tokens[1]),
                int(tokens[2]),
            )
        )
        row = rows[index]
        if row.startswith("st ") and field(row, "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: st bytes disagree with the wire model {row!r} != {expected!r}")
            ok = False

    # Prediction 2: the default object is four zero bytes.
    if rows[0] != "st len=4 bytes=" + "00" * 4:
        print(f"CHECK FAIL wire[0]: the default object is not four zero bytes {rows[0]!r}")
        ok = False

    # Prediction 3: `ok` is exactly `errpos == -1` and `fetch_end` leaves nothing.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
            print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
            ok = False
        if field(row, "left") != "0":
            print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
            ok = False

    # Prediction 4: the restore equals the store model of the printed fields.
    for index, row in enumerate(rows):
        if not row.startswith("p "):
            continue
        expected = hexs(emoji_wire(unescape(field(row, "emoji")), int(field(row, "id"))))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{index}]: restore disagrees with the store model {row!r}")
            ok = False

    # Prediction 5: every printed field equals the Python parser.
    for offset, data in enumerate(P_WIRES):
        value, err, left = emoji_parse(data)
        row = rows[len(ST_SPECS) + offset]
        expected = [
            field(row, "ok") == str(0 if err is not None else 1),
            field(row, "errpos") == str(-1 if err is None else err),
            field(row, "left") == str(left),
            unescape(field(row, "emoji")) == value["emoji"],
            int(field(row, "id")) == value["id"],
        ]
        if not all(expected):
            print(f"CHECK FAIL wire[{len(ST_SPECS) + offset}]: parser model disagrees with the row {row!r}")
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
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
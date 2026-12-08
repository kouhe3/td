"""Judge `td/mtproto/TcpTransport.cpp` (`ObfuscatedTransport`): C++ vs Rust.

    uv run python tools/tcp_transport_diff.py
    uv run python tools/tcp_transport_diff.py --selftest

The oracle is `tools/fixtures/tcp_transport_probe.cpp` over `libtdcore.a` +
`libtdmtproto.a` (no `Td`, no actor, no clock). The only non-determinism in the
file is `td::Random`, so the probe replaces `Random::secure_bytes`/`secure_*`
with either the seeded xorshift64 stream or an exact byte queue from the
script (`-Wl,--allow-multiple-definition`, the probe's definitions win).

The face is the whole `ObfuscatedTransport` half:

  * header generation: a 64-byte random block per attempt, `try_cnt < 10`
    (`CHECK` on the 10th), rejected when the first byte is `0xef`, the first
    int is one of `HEAD`/`POST`/`GET `/`OPTI`/`dddddddd`/`eeeeeeee`/`
    0x02010316`, or the second int is zero; TLS emulation skips every check;
  * the wire header is `plain[0..56] || AES-CTR(plain)[56..64]`, so the tag is
    encrypted and only the first 56 bytes are visible;
  * keys: output `h[8..40]`/`h[40..56]`, incoming `reverse(h)[8..40]`/
    `reverse(h)[40..56]`, both SHA-256-mixed with the proxy secret when present
    (the 17-byte form hides 16 bytes after its first byte);
  * `write`: `CHECK(size % 4 == 0 && size < 1<<24)`, random padding `0..15`
    counted by the 4-byte length, bit31 for a quick ack, one continuous CTR
    stream that already consumed the 64 header bytes;
  * TLS records: `14 03 03 00 01 01` before the first `17 03 03 <len>`, split
    at `MAX_TLS_PACKET_LENGTH = 2878` minus the pending header, the header only
    in the first record;
  * `read_next`: TLS records are stripped, the stream CTR-decrypted, then a
    4-byte framing pass (short -> that expected size, bit31 -> quick ack, else
    the whole packet).

Criteria:

  (a) narration line by line over six cases: every header rejection rule fed
      as an exact byte queue, the ten-attempt abort, xorshift seeds with
      different attempt counts, main and TLS writes (empty/4/8/2800/6000-byte
      payloads, quick acks, padding on/off), and reads (full, partial `send`,
      multiple packets, TLS records, an invalid TLS prefix);
  (b) FLOOR: a second oracle run prints the same lines;
  (c) two abort pairs (`--check`): a 3-byte message at the `size % 4` CHECK and
      nine rejected header blocks at the `try_cnt < 10` CHECK;
  (d) `--selftest`: hand-pinned cells plus two derived predictions recomputed
      in Python -- (1) the visible first 56 header bytes are the first block
      the documented rejection loop accepts from that seed/byte queue, and
      (2) every write's length is `4 + payload + padding` (plus the 64-byte
      header on the first packet) and every TLS record obeys the 2878 rule.

Unmeasured (printed below): the payload/header CTR bytes themselves are only
compared (both sides share the AES-CTR contract), the hidden tag bytes 56..64
of the wire header, `1<<24` message abort (16 MB input), and the `error_code`
out-parameter (never written by these paths).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/tcp_transport_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/tcp_transport_probe.exe"
WORK = REPO / "work" / "tcp_transport"

MASK64 = (1 << 64) - 1
FORBIDDEN = [0x44414548, 0x54534F50, 0x20544547, 0x4954504F, 0xDDDDDDDD, 0xEEEEEEEE, 0x02010316]
MAX_TLS = 2878


class SimRng:
    """The same two sources the probes use."""

    def __init__(self, seed: int, stream: bytes | None = None):
        self.stream = stream
        self.pos = 0
        self.state = seed or 1

    def bytes(self, n: int) -> bytes:
        if self.stream is not None:
            out = self.stream[self.pos : self.pos + n]
            if len(out) != n:
                raise ValueError("simulated random stream exhausted")
            self.pos += n
            return out
        out = bytearray()
        for _ in range(n):
            x = self.state
            x ^= (x << 13) & MASK64
            x ^= x >> 7
            x ^= (x << 17) & MASK64
            self.state = x & MASK64
            out.append(x & 0xFF)
        return bytes(out)


def accepted_block(rng: SimRng, tls: bool) -> tuple[bytes, int]:
    attempts = 0
    while True:
        attempts += 1
        if attempts >= 10:
            raise ValueError("the oracle would abort after 9 attempts")
        block = rng.bytes(64)
        if tls:
            return block, attempts
        if block[0] == 0xEF:
            continue
        first = int.from_bytes(block[0:4], "little")
        if first in FORBIDDEN:
            continue
        second = int.from_bytes(block[4:8], "little")
        if second == 0:
            continue
        return block, attempts


def block(fill: int = 0x11, b0: int | None = None, first: int | None = None, second: int | None = None) -> bytes:
    data = bytearray([fill] * 64)
    if b0 is not None:
        data[0] = b0
    if first is not None:
        data[0:4] = first.to_bytes(4, "little")
    if second is not None:
        data[4:8] = second.to_bytes(4, "little")
    return bytes(data)


def hexstr(data: bytes) -> str:
    return data.hex()


SECRET16 = bytes(range(16))
SECRET17_PAD = bytes([0x01]) + bytes(range(1, 17))
SECRET17_TLS = bytes([0xEE]) + bytes(range(1, 17))

VALID_BLOCK = block(fill=0x42)
PAD_ZERO = bytes(4)
PAD_ONE = (1).to_bytes(4, "little") + bytes([0x5A])
PAD_FIFTEEN = (15).to_bytes(4, "little") + bytes(range(0x60, 0x6F))


def rejection_stream(rejects: list[bytes]) -> bytes:
    return b"".join(rejects) + VALID_BLOCK


CASES = [
    (
        "header_stream",
        [
            "# one exact queue per rejection rule, then the accepted block",
            f"init 0 0 - {hexstr(rejection_stream([block(b0=0xEF)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0x44414548)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0x54534F50)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0x20544547)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0x4954504F)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0xDDDDDDDD)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0xEEEEEEEE)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0x02010316)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(first=0x01010101, second=0)]))}",
            f"init 0 0 - {hexstr(rejection_stream([block(b0=0xEF), block(b0=0xEF), block(first=0x44414548)]))}",
            "# TLS skips every check: a rejected-looking block is accepted as is",
            f"init 0 0 {hexstr(SECRET17_TLS)} {hexstr(block(b0=0xEF, first=0x44414548) + PAD_ZERO)}",
            "max",
            "write 61626364 0",
        ],
    ),
    (
        "header_seed",
        [
            "# xorshift seeds: 1 = first try, 47 = two tries, 6683 = three tries",
            "init 1 0 -",
            "init 47 0 -",
            "init 6683 0 -",
            "init 12345 2 -",
            "init 12345 -2 -",
            "init 12345 32767 -",
            "init 12345 -32768 -",
            f"init 12345 0 {hexstr(SECRET16)}",
            f"init 12345 0 {hexstr(SECRET17_PAD)}",
        ],
    ),
    (
        "write_main",
        [
            "# seed 1 has padding byte 0, seed 144 has 15",
            "init 1 0 -",
            "max",
            "write - 0",
            "max",
            "write 61626364 0",
            "write 6162636465666768 1",
            f"init 144 0 {hexstr(SECRET17_PAD)}",
            "write 61626364 0",
            "write 61626364 1",
            "max",
            f"init 47 3 {hexstr(SECRET16)}",
            "write 61626364 0",
            "init 6683 -2 -",
            "write 6162636465666768 0",
        ],
    ),
    (
        "tls_frames",
        [
            "# one record, then splits at 2878 (first record carries the 64-byte header)",
            f"init 1 0 {hexstr(SECRET17_TLS)}",
            "write 61626364 0",
            "max",
            f"init 1 0 {hexstr(SECRET17_TLS)}",
            "write " + "61" * 2800 + " 0",
            f"init 144 0 {hexstr(SECRET17_TLS)}",
            "write " + "62" * 6000 + " 0",
        ],
    ),
    (
        "read_main",
        [
            "init 7 0 -",
            "in 61626364 0 0",
            "send -1",
            "read",
            "in 61626364 0 3",
            "send -1",
            "read",
            "in - 1 0",
            "send -1",
            "read",
            "# a split delivery: 3 + 2 + the rest",
            "in 6162636465666768 0 0",
            "send 3",
            "read",
            "send 2",
            "read",
            "send -1",
            "read",
            "# raw bytes are treated as ciphertext: 3 bytes are too short for a header",
            "rawin 1717",
            "read",
        ],
    ),
    (
        "read_tls",
        [
            f"init 7 0 {hexstr(SECRET17_TLS)}",
            "in 61626364 0 2",
            "send 3",
            "read",
            "send 2",
            "read",
            "send -1",
            "read",
            "# a second packet keeps the same CTR stream",
            "in 71717272 0 1",
            "send -1",
            "read",
            "# a quick ack is just the 4-byte length inside a record",
            "in - 1 0",
            "send -1",
            "read",
            "# a record header with the wrong type closes the input for good",
            "rawin 1603030003",
            "read",
            "rawin 1703030001",
            "read",
        ],
    ),
    (
        "skips",
        ["# comment", "", "   # indented", "init 1 0 -", "", "write 61626364 0"],
    ),
]

CHECK_CASES = ["write3", "header10"]

# Hand-pinned cells: the visible header block, the exact padding lengths and
# the read framing. The AES/SHA bytes are compared, not hand-derived.
SELFTEST_CELLS = [
    (
        "header_stream",
        0,
        "init pad=0 tls=0 dc=0 plain="
        + "42" * 56
        + "c0ca4896bdb68a42 out= pre=68 app=15 ik="
        + "42" * 32
        + " iv="
        + "42" * 16
        + " ok="
        + "42" * 32
        + " ov="
        + "42" * 16,
    ),
    ("write_main", 4, "write out=42d01f56e9d2d460 n=8"),
    ("write_main", 5, "write out=19661c5266bb2bce964c6580 n=12"),
    ("read_main", 3, "read rc=ok size=0 msg=61626364 qa=0 err=0"),
    ("read_main", 6, "read rc=ok size=0 msg=61626364abacad qa=0 err=0"),
    ("read_main", 9, "read rc=ok size=0 msg= qa=2147483648 err=0"),
    ("read_main", 12, "read rc=ok size=4 msg= qa=0 err=0"),
    ("read_main", 14, "read rc=ok size=12 msg= qa=0 err=0"),
    ("read_main", 16, "read rc=ok size=0 msg=6162636465666768 qa=0 err=0"),
    ("read_tls", 3, "read rc=ok size=4 msg= qa=0 err=0"),
    ("read_tls", 7, "read rc=ok size=0 msg=61626364abac qa=0 err=0"),
    ("read_tls", 10, "read rc=ok size=0 msg=71717272ab qa=0 err=0"),
    ("read_tls", 13, "read rc=ok size=0 msg= qa=2147483648 err=0"),
    ("read_tls", 17, "read rc=ok size=4 msg= qa=0 err=0"),
]

EXPECTED_ROWS = {
    "header_stream": 13,
    "header_seed": 9,
    "write_main": 14,
    "tls_frames": 7,
    "read_main": 19,
    "read_tls": 18,
    "skips": 2,
}

# Two derived predictions over every row, recomputed in Python:
#   (1) the visible first 56 header bytes are the block the documented
#       rejection loop accepts from that seed or byte queue;
#   (2) writes carry `4 + payload + padding` (plus 64 on the first packet),
#       and TLS records respect the 2878 split with the header in the first.
DERIVED_CELLS = 2

UNMEASURED = [
    "ctr_bytes: the payload/header ciphertext is compared between the two sides, "
    "not against a third AES implementation",
    "tag_bytes: wire header bytes 56..64 are ciphertext of the magic/dc tag",
    "big_message: 1<<24 and above would need a 16 MB payload",
    "error_code: read_next never writes the out-parameter on these paths",
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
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


def field(line: str, key: str) -> str:
    for token in line.split(" "):
        if token.startswith(key + "="):
            return token[len(key) + 1 :]
    raise KeyError(key)


def init_args(command: str):
    tokens = command.split(" ")
    seed = int(tokens[1])
    dc = int(tokens[2])
    secret = bytes.fromhex(tokens[3]) if tokens[3] != "-" else b""
    stream = bytes.fromhex(tokens[4]) if len(tokens) > 4 and tokens[4] != "-" else None
    return seed, dc, secret, stream


def parse_records(data: bytes):
    records = []
    pos = 0
    if data[:6] == bytes([0x14, 0x03, 0x03, 0x00, 0x01, 0x01]):
        pos = 6
    while pos < len(data):
        if data[pos : pos + 3] != bytes([0x17, 0x03, 0x03]):
            raise ValueError("bad record header")
        length = int.from_bytes(data[pos + 3 : pos + 5], "big")
        pos += 5
        if pos + length > len(data):
            raise ValueError("record overruns")
        records.append(length)
        pos += length
    return records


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

    for name, count in EXPECTED_ROWS.items():
        lines = cpp_lines.get(name, [])
        if len(lines) != count:
            print(f"CHECK FAIL {name}: expected {count} rows, got {len(lines)}")
            ok = False

    # Replay every case command against the simulator.
    for name, body in CASES:
        lines = cpp_lines.get(name, [])
        commands = [line for line in body if line.strip() and not line.lstrip().startswith("#")]
        if len(commands) != len(lines):
            print(f"CHECK FAIL {name}: {len(commands)} commands produced {len(lines)} rows")
            ok = False
            continue
        rng: SimRng | None = None
        tls = False
        padding_on = False
        pending_header = 0
        for index, (command, line) in enumerate(zip(commands, lines)):
            tokens = command.split(" ")
            if tokens[0] == "init":
                seed, _dc, secret, stream = init_args(command)
                rng = SimRng(seed, stream)
                tls = len(secret) >= 17 and secret[0] == 0xEE
                padding_on = len(secret) >= 17
                try:
                    accepted, _attempts = accepted_block(rng, tls)
                except ValueError:
                    print(f"CHECK FAIL {name}[{index}]: simulator aborted")
                    ok = False
                    break
                header = bytes.fromhex(field(line, "plain"))
                if header[:56] != accepted[:56]:
                    print(f"CHECK FAIL {name}[{index}]: visible header is not the accepted block")
                    ok = False
                pending_header = 64
            elif tokens[0] == "write" and rng is not None:
                payload = bytes.fromhex(tokens[1]) if tokens[1] != "-" else b""
                pad = 0
                if padding_on:
                    pad = int.from_bytes(rng.bytes(4), "little") % 16
                    rng.bytes(pad)
                header_before = pending_header
                emitted = bytes.fromhex(field(line, "out"))
                if not tls and len(emitted) != header_before + 4 + len(payload) + pad:
                    print(f"CHECK FAIL {name}[{index}]: write length disagrees with padding")
                    ok = False
                pending_header = 0
                if tls:
                    try:
                        records = parse_records(emitted)
                    except ValueError as error:
                        print(f"CHECK FAIL {name}[{index}]: {error}")
                        ok = False
                        continue
                    total = 4 + len(payload) + pad + header_before
                    expected_first = min(total, MAX_TLS)
                    if not records or records[0] != expected_first:
                        print(f"CHECK FAIL {name}[{index}]: first TLS record {records} != {expected_first}")
                        ok = False
                    if any(length != MAX_TLS for length in records[:-1]) or sum(records) != total:
                        print(f"CHECK FAIL {name}[{index}]: TLS split does not add up {records} total={total}")
                        ok = False
            elif tokens[0] == "send" and rng is not None:
                pass  # the read rows below carry the observable state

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

    if not check_abort_pair(args, env):
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
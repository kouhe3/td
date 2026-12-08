"""Judge `td/telegram/TonWalletOwnershipProof.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/ton_wallet_ownership_proof_diff.py
    uv run python tools/ton_wallet_ownership_proof_diff.py --selftest

The oracle is `tools/fixtures/ton_wallet_ownership_proof_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is the pure function
`TonWalletOwnershipProof::get_ton_wallet_ownership_proof(
td_api::object_ptr<td_api::tonWalletOwnershipProof> &&)` and its exact branch
order:

  1. null `proof` -> `400 "Proof must be non-empty"`;
  2. otherwise `public_key_.size() != Ed25519::PrivateKey::LENGTH` (32) ->
     `400 "Invalid public key specified"`. The public-key test runs BEFORE the
     signature one, so a wrong public key hides a wrong signature;
  3. `signature_.size() != 64` -> `400 "Invalid signature specified"`;
  4. otherwise `public_key_` is COPIED into a `BufferSlice`, `timestamp_` is
     carried over unchanged (never validated), and
     `telegram_api::walletOwnershipProof(timestamp_, BufferSlice(signature_))`
     is built. The probe reads the copy back through `result.public_key_`,
     `result.proof_->timestamp_` and `result.proof_->signature_`.

Criteria:

  (a) narration line by line: `twp <hex pubkey> <ts i32> <hex signature>`
      prints `twp ok ts=<v> pub=<hex> sig=<hex>`, `twpnull` prints
      `twp err code=<c> msg=<text>`. The corpus crosses public-key lengths
      0/31/32/33 with signature lengths 0/63/64/65 so each error branch is
      reached independently and the order is pinned: every `pk != 32` row is
      the public-key error even with a wrong signature, and `pk == 32` rows
      split on the signature length. `ts` is 0 / -1 / INT32_MAX on success (and
      rides along on error rows), and the 64-byte signature carries the
      non-ASCII pattern `00 ff 80 80` plus 60 bytes of `ab`, so the copy is
      judged byte for byte;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: hand-computed cells for every branch -- all three error
      texts, the crossed lengths, the three timestamps, the byte-exact echo --
      plus three derived predictions: every failing row is exactly the error
      its two lengths dictate (public key first), every row with
      `(32, 64)` succeeds, and every success echoes the key and signature hex
      verbatim and the timestamp verbatim.

`--check` cases: **none**. The function only ever returns a `Status` -- there is
no CHECK/UNREACHABLE on any reachable path, so there is no abort pair to
compare and the channel is deliberately empty in the instrument.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/ton_wallet_ownership_proof_probe.exe"
DEFAULT_RS = (
    REPO / "rust/target/x86_64-pc-windows-gnu/release/ton_wallet_ownership_proof_probe.exe"
)
WORK = REPO / "work" / "ton_wallet_ownership_proof"

INT32_MAX = 2147483647

NULL_ERROR = "Proof must be non-empty"
PUB_ERROR = "Invalid public key specified"
SIG_ERROR = "Invalid signature specified"

PUB32 = "0102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20"  # 32 bytes
PUB31 = PUB32[:-2]  # 31 bytes
PUB33 = PUB32 + "21"  # 33 bytes

# 64 bytes: the 00 ff 80 80 pattern (NUL, two non-ASCII bytes) then 60 x 0xab.
SIG64 = "00ff8080" + "ab" * 60
SIG63 = SIG64[:-2]  # 63 bytes
SIG65 = SIG64 + "cd"  # 65 bytes

EMPTY = "-"

# A 0x00 byte must survive as data, so the empty hex token `-` is the only
# spelling of "empty".

CASES = [
    (
        # Every public-key length crossed with every signature length: the
        # public-key branch fires regardless of the signature.
        "pub_lengths",
        [
            f"twp {pk} 0 {sig}"
            for pk in (EMPTY, PUB31, PUB33)
            for sig in (EMPTY, SIG63, SIG64, SIG65)
        ],
    ),
    (
        # pk == 32: only the signature length decides.
        "sig_lengths",
        [
            f"twp {PUB32} 0 {EMPTY}",
            f"twp {PUB32} 0 {SIG63}",
            f"twp {PUB32} 0 {SIG65}",
        ],
    ),
    (
        # The only success shape, at the three timestamps.
        "signature_success",
        [
            f"twp {PUB32} 0 {SIG64}",
            f"twp {PUB32} -1 {SIG64}",
            f"twp {PUB32} {INT32_MAX} {SIG64}",
        ],
    ),
    (
        # Branch order: the public-key test precedes the signature test.
        "branch_order",
        [
            f"twp {PUB31} -1 {SIG63}",
            f"twp {PUB33} {INT32_MAX} {SIG64}",
            f"twp {PUB32} {INT32_MAX} {SIG65}",
            f"twp {PUB32} 0 {SIG63}",
        ],
    ),
    ("null", ["twpnull"]),
    (
        "skips",
        [
            "# comment",
            "",
            "   # indented comment",
            f"twp {PUB32} 0 {SIG64}",
            "",
            "twpnull",
        ],
    ),
]

# The function only returns Status: no CHECK/UNREACHABLE, no abort pair.
CHECK_CASES: list[tuple[str, str]] = []


def ok_line(pub: str, ts: int, sig: str) -> str:
    return f"twp ok ts={ts} pub={'' if pub == EMPTY else pub} sig={'' if sig == EMPTY else sig}"


def err_line(message: str) -> str:
    return f"twp err code=400 msg={message}"


# Hand-computed cells: (case, 0-based output line index, expected text).
SELFTEST_CELLS = [
    # branch 2: empty public key, whatever the signature
    ("pub_lengths", 0, err_line(PUB_ERROR)),
    ("pub_lengths", 3, err_line(PUB_ERROR)),
    # branch 2: 31 and 33 bytes, at both signature extremes
    ("pub_lengths", 4, err_line(PUB_ERROR)),
    ("pub_lengths", 7, err_line(PUB_ERROR)),
    ("pub_lengths", 8, err_line(PUB_ERROR)),
    ("pub_lengths", 11, err_line(PUB_ERROR)),
    # branch 3: pk == 32, empty / 63 / 65-byte signature
    ("sig_lengths", 0, err_line(SIG_ERROR)),
    ("sig_lengths", 1, err_line(SIG_ERROR)),
    ("sig_lengths", 2, err_line(SIG_ERROR)),
    # branch 4: the key and signature are copied byte for byte, the timestamp
    # is carried unchanged at its extremes
    ("signature_success", 0, ok_line(PUB32, 0, SIG64)),
    ("signature_success", 1, ok_line(PUB32, -1, SIG64)),
    ("signature_success", 2, ok_line(PUB32, INT32_MAX, SIG64)),
    # branch order pinned from both sides
    ("branch_order", 0, err_line(PUB_ERROR)),
    ("branch_order", 1, err_line(PUB_ERROR)),
    ("branch_order", 2, err_line(SIG_ERROR)),
    ("branch_order", 3, err_line(SIG_ERROR)),
    # branch 1
    ("null", 0, err_line(NULL_ERROR)),
    # the skipped lines print nothing
    ("skips", 0, ok_line(PUB32, 0, SIG64)),
    ("skips", 1, err_line(NULL_ERROR)),
]

DERIVED_CELLS = 3

EXPECTED_ROWS = {
    name: sum(1 for line in body if line.split(" ")[0] in ("twp", "twpnull"))
    for name, body in CASES
}

OK_PREFIX = "twp ok ts="


def parse_twp(line: str):
    """Split a `twp` script row into (pubkey token, timestamp, signature token)."""
    _, pub, ts, sig = line.split(" ")
    return pub, int(ts), sig


def hex_len(token: str) -> int:
    return 0 if token == EMPTY else len(token) // 2


# (case, [(pubkey token, timestamp, signature token), ...]) for every row.
INPUTS: dict[str, list[tuple[str, int, str]]] = {}
for _name, _body in CASES:
    _rows = []
    for _line in _body:
        if _line.startswith("twp "):
            _rows.append(parse_twp(_line))
        elif _line.startswith("twpnull"):
            _rows.append(("null", 0, "null"))
    if _rows:
        INPUTS[_name] = _rows


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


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

    # Derived prediction 1: a failing row carries exactly the error its two
    # lengths dictate, public key first -- code 400 in every case.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, (pub, _ts, sig) in enumerate(rows):
            if index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            if pub == "null":
                expected = err_line(NULL_ERROR)
            elif hex_len(pub) != 32:
                expected = err_line(PUB_ERROR)
            elif hex_len(sig) != 64:
                expected = err_line(SIG_ERROR)
            else:
                continue
            if lines[index] != expected:
                print(f"CHECK FAIL {name}[{index}]: {lines[index]!r} != {expected!r}")
                ok = False

    # Derived prediction 2: `(32, 64)` -- and only that shape -- succeeds.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, (pub, _ts, sig) in enumerate(rows):
            if index >= len(lines):
                ok = False
                continue
            succeeds = pub != "null" and hex_len(pub) == 32 and hex_len(sig) == 64
            line = lines[index]
            if succeeds and not line.startswith(OK_PREFIX):
                print(f"CHECK FAIL {name}[{index}]: (32, 64) row failed: {line!r}")
                ok = False
            if not succeeds and line.startswith(OK_PREFIX):
                print(f"CHECK FAIL {name}[{index}]: unexpected success: {line!r}")
                ok = False

    # Derived prediction 3: a success echoes key and signature hex verbatim and
    # the timestamp verbatim -- the copies are byte-exact.
    for name, rows in INPUTS.items():
        lines = cpp_lines.get(name, [])
        for index, (pub, ts, sig) in enumerate(rows):
            if index >= len(lines):
                ok = False
                continue
            line = lines[index]
            if not line.startswith(OK_PREFIX):
                continue
            expected = ok_line(pub, ts, sig)
            if line != expected:
                print(f"CHECK FAIL {name}[{index}]: copy changed {line!r} != {expected!r}")
                ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def main() -> int:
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

    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
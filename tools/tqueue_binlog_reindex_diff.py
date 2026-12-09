"""Judge the queue-layer automatic reindex: C++ vs Rust.

    uv run python tools/tqueue_binlog_reindex_diff.py
    uv run python tools/tqueue_binlog_reindex_diff.py --selftest
    uv run python tools/tqueue_binlog_reindex_diff.py --dump

`TQueueBinlog` turns every queue mutation into `Binlog::add_event`, and that
function reindexes the whole file once the dead ratio crosses a level
(`tddb/td/db/binlog/Binlog.cpp:226-241`):

    fd_size > 50000 && fd_size / 5 > live   (then 100000/4, 300000/3, 500000/2)

`do_reindex` (`Binlog.cpp:633-700`) writes `path.new` from the processor's live
set -- every frame re-emitted byte for byte, ids and flags preserved -- and
renames it over `path`. A plaintext file stays byte-identical; an encrypted
generation keeps its salt (`reset_encryption` reuses `aes_ctr_key_salt_`) and
draws a fresh iv.

Three corpora; a push frame is 52 bytes (2-byte payload) and an erase frame is
32 bytes, and the first push carries hint 1 so the ids are deterministic:

  1. `a.txt`: 1000 pushes + 900 forgets -- the 50 KiB / 5 rule fires on the
     713th forget (fd 74816, live 14924) and the file ends at 20908 bytes;
  2. `b.txt`: 2000 pushes + 1400 forgets -- the 100 KiB / 4 rule fires on the
     1301st forget and the file ends at 39516 bytes;
  3. the encrypted pair: `enc_pre.txt` (2000 pushes + 1299 forgets, `--key
     raw`) stops just before the trigger; `enc_go.txt` reopens that file
     (`attach`) and one `forget` crosses the rule, so the salt before and
     after belongs to the same file.

Criteria:

  (a) the A file is byte-identical and matches its hand-pinned sha256; its
      narration is compared line by line;
  (b) the same for B, whose trigger is the 100 KiB / 4 level;
  (c) in the encrypted pair the files are 145696 and 36528 bytes, `enc_go`
      narrates `attach frames=701`, the first frame is a `-3` header whose
      key_hash matches its own salt, and the salt is **unchanged** by the
      reindex while the iv is fresh;
  (d) FLOOR: a second B run is byte-identical.

The digest of an encrypted file is masked everywhere: salt and iv are random
per generation, so only sizes and header cells are judged there.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/tqueue_binlog_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/tqueue_binlog_probe.exe"
WORK = REPO / "work" / "tqueue_binlog_reindex"

MIN_SIZE = 32
HEADER_FRAME_SIZE = 128

FIRST_PUSH = "push 1 6161 3000 0 1"
PUSH = "push 1 6161 3000 0 -"

A_PUSHES = 1000
A_FORGETS = 900
A_SIZE = 20908
A_SHA256 = "c6fefafd8b004a33a2c363f0b636eb7b872e6f91f04123789c7794e26183a87c"

B_PUSHES = 2000
B_FORGETS = 1400
B_SIZE = 39516
B_SHA256 = "10bc6bc6861e58d8a6156dda314b7fc4b9719cc4d1b5a642f635c052b4bc52bd"

ENC_PRE_FORGETS = 1299
ENC_PRE_SIZE = 145696
ENC_GO_SIZE = 36528
ENC_ATTACH = "attach frames=701"

SELFTEST_CELLS = [
    ("a", "size", A_SIZE),
    ("a", "sha256", A_SHA256),
    ("b", "size", B_SIZE),
    ("b", "sha256", B_SHA256),
    ("enc", "pre_size", ENC_PRE_SIZE),
    ("enc", "go_size", ENC_GO_SIZE),
    ("enc", "attach", ENC_ATTACH),
    ("enc", "salt_reused", True),
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def corpus(pushes: int, forgets: int, tail=("size 1", "close", "dumpfile")):
    lines = [FIRST_PUSH] + [PUSH] * (pushes - 1)
    lines += [f"forget 1 {index}" for index in range(1, forgets + 1)]
    return list(lines) + list(tail)


def run(exe: Path, script: Path, path: Path, env: dict, key: str):
    proc = subprocess.run(
        [str(exe), "--key", key, str(script), str(path)],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
        timeout=180,
    )
    return proc.returncode, proc.stdout.splitlines(), proc.stderr.strip()


def compare_lines(name: str, cpp, rs) -> bool:
    if len(cpp) != len(rs):
        print(f"DIFF {name}: line count oracle={len(cpp)} rust={len(rs)}")
        for index in range(min(len(cpp), len(rs))):
            if cpp[index] != rs[index]:
                print(f"  first mismatch at line {index + 1}: oracle={cpp[index]!r} rust={rs[index]!r}")
                break
        return False
    for index, (left, right) in enumerate(zip(cpp, rs)):
        if left != right:
            print(f"DIFF {name} line {index + 1}: oracle={left!r} rust={right!r}")
            return False
    return True


def frames(data: bytes):
    rows = []
    offset = 0
    while offset + 4 <= len(data):
        size = struct.unpack_from("<I", data, offset)[0]
        if size < MIN_SIZE or offset + size > len(data):
            break
        rows.append(
            {
                "id": struct.unpack_from("<Q", data, offset + 4)[0],
                "type": struct.unpack_from("<i", data, offset + 12)[0],
                "data": data[offset + 28 : offset + size - 4],
                "size": size,
            }
        )
        offset += size
    return rows, offset


def tl_string(data: bytes, offset: int):
    if offset >= len(data):
        return None, offset
    first = data[offset]
    if first <= 253:
        length = first
        start = offset + 1
    elif first == 254:
        if offset + 4 > len(data):
            return None, offset
        length = data[offset + 1] | (data[offset + 2] << 8) | (data[offset + 3] << 16)
        start = offset + 4
    else:
        return None, offset
    end = start + length
    if end > len(data):
        return None, offset
    total = (start - offset) + length
    padded = end + ((4 - total % 4) % 4)
    return data[start:end], min(padded, len(data))


def encrypted_header(data: bytes):
    rows, _ = frames(data)
    if not rows:
        return None
    first = rows[0]
    if first["id"] != 0 or first["type"] != -3:
        return None
    body = first["data"]
    if len(body) < 4:
        return None
    salt, offset = tl_string(body, 4)
    iv, offset = tl_string(body, offset)
    stored, offset = tl_string(body, offset)
    if salt is None or iv is None or stored is None or offset != len(body):
        return None
    return {"size": first["size"], "salt": salt, "iv": iv, "hash": stored}


def header_key_matches(header) -> bool:
    derived = hashlib.pbkdf2_hmac("sha256", b"cucumber", header["salt"], 2, dklen=32)
    want = hmac.new(derived, b"cucumbers everywhere", "sha256").digest()
    return want == header["hash"]


def masked(lines):
    out = []
    for line in lines:
        if line.startswith("dumpfile size="):
            size = line.split("size=")[1].split(" ")[0]
            out.append(f"dumpfile size={size} sha256=<random>")
        else:
            out.append(line)
    return out


def dump_size(lines):
    for line in lines:
        if line.startswith("dumpfile size="):
            return int(line.split("size=")[1].split(" ")[0])
    return None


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
    if not Path(args.rs).exists():
        print(f"MISSING {args.rs}")
        return 2

    scripts_dir = WORK / "scripts"
    if scripts_dir.exists():
        for child in scripts_dir.iterdir():
            child.unlink()
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for name, body in (
        ("a", corpus(A_PUSHES, A_FORGETS)),
        ("b", corpus(B_PUSHES, B_FORGETS)),
        ("enc_pre", corpus(B_PUSHES, ENC_PRE_FORGETS)),
        ("enc_go", ["attach", "forget 1 1300", "close", "dumpfile"]),
    ):
        (scripts_dir / f"{name}.txt").write_text(script_text(body))

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")
    started = time.time()
    ok = True

    def want(condition: bool, message: str) -> bool:
        nonlocal ok
        if not condition:
            print(f"CHECK FAIL {message}")
            ok = False
        return condition

    # Phase 1: the two plaintext corpora, byte for byte.
    plain = {}
    for name in ("a", "b"):
        paths = {"cpp": WORK / f"cpp.{name}.bin", "rs": WORK / f"rs.{name}.bin"}
        out = {}
        for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
            paths[side].unlink(missing_ok=True)
            rc, lines, err = run(Path(exe), scripts_dir / f"{name}.txt", paths[side], env, "empty")
            if rc != 0:
                print(f"FAIL {name} {side}: exit {rc}: {err!r}")
                return 1
            out[side] = lines
        if not compare_lines(f"{name} narration", out["cpp"], out["rs"]):
            return 1
        cpp_data = paths["cpp"].read_bytes()
        rs_data = paths["rs"].read_bytes()
        want(cpp_data == rs_data, f"{name}: the plaintext files differ")
        plain[name] = (paths, out)
        if args.dump:
            print(f"[{name}] size={len(cpp_data)} sha256={hashlib.sha256(cpp_data).hexdigest()}")
            print(f"[{name}] last={out['cpp'][-1]}")

    a_data = plain["a"][0]["cpp"].read_bytes()
    b_data = plain["b"][0]["cpp"].read_bytes()
    want(len(a_data) == A_SIZE, f"a size {len(a_data)} != {A_SIZE}")
    want(hashlib.sha256(a_data).hexdigest() == A_SHA256, "a sha256 disagrees with the hand pin")
    want(len(b_data) == B_SIZE, f"b size {len(b_data)} != {B_SIZE}")
    want(hashlib.sha256(b_data).hexdigest() == B_SHA256, "b sha256 disagrees with the hand pin")
    for name in ("a", "b"):
        for side in ("cpp", "rs"):
            lines = plain[name][1][side]
            want(dump_size(lines) == len(plain[name][0][side].read_bytes()), f"{name} {side}: dumpfile size")

    # Phase 2: FLOOR -- the B corpus repeats byte for byte.
    floor = WORK / "cpp.b.floor.bin"
    floor.unlink(missing_ok=True)
    rc, lines, err = run(Path(args.cpp), scripts_dir / "b.txt", floor, env, "empty")
    if rc != 0:
        print(f"FAIL floor b: exit {rc}: {err!r}")
        return 1
    if not compare_lines("floor b narration", plain["b"][1]["cpp"], lines):
        return 1
    want(floor.read_bytes() == b_data, "the second B run is not byte-identical")

    # Phase 3: the encrypted pair -- stop just before the trigger, then cross it
    # by reopening the same file, so the salt comparison is within one file.
    enc = {"cpp": WORK / "cpp.enc.bin", "rs": WORK / "rs.enc.bin"}
    out = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        enc[side].unlink(missing_ok=True)
        rc, lines, err = run(Path(exe), scripts_dir / "enc_pre.txt", enc[side], env, "raw")
        if rc != 0:
            print(f"FAIL enc_pre {side}: exit {rc}: {err!r}")
            return 1
        out[("pre", side)] = lines
    if not compare_lines("enc_pre narration", masked(out[("pre", "cpp")]), masked(out[("pre", "rs")])):
        return 1
    before = {}
    for side in ("cpp", "rs"):
        data = enc[side].read_bytes()
        want(len(data) == ENC_PRE_SIZE, f"enc_pre {side} size {len(data)} != {ENC_PRE_SIZE}")
        header = encrypted_header(data)
        if want(header is not None, f"enc_pre {side}: no -3 header"):
            want(header["size"] == HEADER_FRAME_SIZE, f"enc_pre {side}: header frame size {header['size']}")
            want(header_key_matches(header), f"enc_pre {side}: key_hash does not match its salt")
        before[side] = header
        want(dump_size(out[("pre", side)]) == len(data), f"enc_pre {side}: dumpfile size")

    out = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        rc, lines, err = run(Path(exe), scripts_dir / "enc_go.txt", enc[side], env, "raw")
        if rc != 0:
            print(f"FAIL enc_go {side}: exit {rc}: {err!r}")
            return 1
        out[("go", side)] = lines
    if not compare_lines("enc_go narration", masked(out[("go", "cpp")]), masked(out[("go", "rs")])):
        return 1
    go_cpp = out[("go", "cpp")]
    if go_cpp[:1] != [ENC_ATTACH]:
        want(False, f"enc_go does not replay 701 frames: {go_cpp[:1]}")
    for side in ("cpp", "rs"):
        data = enc[side].read_bytes()
        want(len(data) == ENC_GO_SIZE, f"enc_go {side} size {len(data)} != {ENC_GO_SIZE}")
        header = encrypted_header(data)
        if want(header is not None, f"enc_go {side}: no -3 header"):
            want(header_key_matches(header), f"enc_go {side}: key_hash does not match its salt")
            if before[side] is not None:
                want(header["salt"] == before[side]["salt"], f"enc_go {side}: the reindex changed the salt")
                want(header["iv"] != before[side]["iv"], f"enc_go {side}: the reindex reused the iv")
        want(dump_size(out[("go", side)]) == len(data), f"enc_go {side}: dumpfile size")
    if args.dump:
        print(f"[enc] attach={go_cpp[0]!r} sizes={ENC_PRE_SIZE}->{ENC_GO_SIZE}")

    if args.selftest:
        checks = [
            len(a_data) == A_SIZE,
            hashlib.sha256(a_data).hexdigest() == A_SHA256,
            len(b_data) == B_SIZE,
            hashlib.sha256(b_data).hexdigest() == B_SHA256,
            len(enc["cpp"].read_bytes()) == ENC_GO_SIZE,
            (encrypted_header(enc["cpp"].read_bytes()) or {}).get("size") == HEADER_FRAME_SIZE,
            go_cpp[:1] == [ENC_ATTACH],
            before["cpp"] is not None
            and (encrypted_header(enc["cpp"].read_bytes()) or {}).get("salt") == before["cpp"]["salt"],
        ]
        for (name, field, expected), passed in zip(SELFTEST_CELLS, checks):
            if not passed:
                print(f"CHECK FAIL selftest {name}.{field} != {expected!r}")
                ok = False
        if ok:
            print(f"  selftest {len(SELFTEST_CELLS)} cells OK")

    elapsed = time.time() - started
    print(f"PASS cases=3 checks=4 elapsed={elapsed:.2f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

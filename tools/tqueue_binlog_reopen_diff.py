"""Judge the queue-layer reopen of a plaintext binlog with a key: C++ vs Rust.

    uv run python tools/tqueue_binlog_reopen_diff.py
    uv run python tools/tqueue_binlog_reopen_diff.py --selftest
    uv run python tools/tqueue_binlog_reopen_diff.py --dump

The oracle is `tools/fixtures/tqueue_binlog_probe.cpp` over a real `td::Binlog`
and `td::TQueueBinlog<Binlog>`. `tqueue_binlog_diff.py` covers the queue under a
key written from scratch; this lane covers `Binlog::init`'s **regenerate**
branch at the queue layer: a plaintext queue file is reopened with
`DbKey::raw_key("cucumber")`, `load_binlog` reports `db_key_used_ == false`, and
`do_reindex` rewrites the file as a fresh `-3` header plus the live frames
(ids and flags preserved) before the queue accepts new pushes.

Four runs per side, three of them on one path:

  1. `write.txt` (`--key empty`, fresh): pushes, a forget and a second queue,
     then `close` + `dumpfile`; the two files must be byte-identical;
  2. `attach1.txt` (`--key raw`, `attach` first): replay the plaintext live
     frames into the queue while `init` regenerates the file, then push one
     event into the encrypted generation;
  3. `attach2.txt` (`--key raw`): replay again (`db_key_used_ == true`); the
     file must be byte-identical before and after.
  4. `attach2.txt` again, on a second path whose file exists only as
     `<path>.new` (an interrupted `do_reindex`): `Binlog::init` renames the
     orphan back (`Binlog.cpp:197-199`), replays the three live frames and
     regenerates the file.

Criteria:

  (a) the plaintext files are byte-identical and match the hand-pinned
      256-byte sha256; the narration of every run is line by line (the
      encrypted `dumpfile` digest is masked -- salt and iv are fresh);
  (b) the regenerated file is `128 + live` bytes on both sides, its first
      frame is `id=0 type=-3 size=128`, and Python re-derives the key and
      `key_hash` from the file's own salt;
  (c) run 3 leaves the file byte-for-byte alone, and cross-reads of the
      encrypted files (C++ on the Rust file and vice versa) print the same
      narration -- a wrong keystream byte breaks the frame crc there;
  (d) `--key empty` on an encrypted file is `Wrong password` (exit 3) with the
      same narration and an unchanged file on both sides;
  (e) FLOOR: a second plaintext write is byte-identical and a second C++ run 2
      on a fresh copy of the plaintext file prints the same masked narration.
  (f) the orphan `<path>.new` is restored and consumed: the narration is
      `attach frames=3`, the regenerated file is 300 bytes with the same
      header criteria as (b), and a stale `.new` next to an existing file is
      ignored -- neither the main file nor the `.new` may change.

The push in run 2 is what proves the regenerated generation is writable: it
lands behind the fresh header with the next log id.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/tqueue_binlog_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/tqueue_binlog_probe.exe"
WORK = REPO / "work" / "tqueue_binlog_reopen"

MIN_SIZE = 32
HEADER_FRAME_SIZE = 128

WRITE_SCRIPT = [
    "push 1 6161 1000 7 100",
    "push 1 6262 2000 0 -",
    "push 1 6363 3000 0 -",
    "forget 1 101",
    "push 2 64 3000 5 500",
    "size 1",
    "size 2",
    "close",
    "dumpfile",
]

ATTACH1_SCRIPT = [
    "attach",
    "head 1",
    "tail 1",
    "size 1",
    "head 2",
    "size 2",
    "push 1 6767 4000 0 -",
    "size 1",
    "close",
    "dumpfile",
]

ATTACH2_SCRIPT = [
    "attach",
    "head 1",
    "tail 1",
    "size 1",
    "head 2",
    "size 2",
    "close",
    "dumpfile",
]

WRONG_SCRIPT = [
    "attach",
    "close",
]

PLAIN_SIZE = 256
PLAIN_SHA256 = "a96c39b131fce04b1534ff01b961436c49ac246958f6e364771748537effa558"
ENCRYPTED_SIZE = 352
ORPHAN_SIZE = 300

SELFTEST_CELLS = [
    ("plain", "size", 256),
    ("plain", "sha256", PLAIN_SHA256),
    ("attach1", "first", "attach frames=3"),
    ("attach2", "first", "attach frames=4"),
    ("encrypted", "size", ENCRYPTED_SIZE),
    ("encrypted", "header", HEADER_FRAME_SIZE),
    ("orphan", "first", "attach frames=3"),
    ("orphan", "size", ORPHAN_SIZE),
    ("stale", "first", "attach frames=4"),
]


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def run(exe: Path, script: Path, path: Path, env: dict, key: str):
    proc = subprocess.run(
        [str(exe), "--key", key, str(script), str(path)],
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
        timeout=120,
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
                "flags": struct.unpack_from("<i", data, offset + 16)[0],
                "extra": struct.unpack_from("<Q", data, offset + 20)[0],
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
        ("write", WRITE_SCRIPT),
        ("attach1", ATTACH1_SCRIPT),
        ("attach2", ATTACH2_SCRIPT),
        ("wrong", WRONG_SCRIPT),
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

    plain = {"cpp": WORK / "cpp.bin", "rs": WORK / "rs.bin"}
    for side, path in plain.items():
        path.unlink(missing_ok=True)

    # Phase 1: the plaintext corpus, byte for byte.
    out = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        rc, lines, err = run(Path(exe), scripts_dir / "write.txt", plain[side], env, "empty")
        if rc != 0:
            print(f"FAIL write {side}: exit {rc}: {err!r}")
            return 1
        out[("write", side)] = lines
    if not compare_lines("write narration", out[("write", "cpp")], out[("write", "rs")]):
        return 1
    write_cpp = out[("write", "cpp")]
    cpp_plain = plain["cpp"].read_bytes()
    rs_plain = plain["rs"].read_bytes()
    want(cpp_plain == rs_plain, "the plaintext files differ")
    want(len(cpp_plain) == PLAIN_SIZE, f"plaintext size {len(cpp_plain)} != {PLAIN_SIZE}")
    want(hashlib.sha256(cpp_plain).hexdigest() == PLAIN_SHA256, "plaintext sha256 disagrees with the hand pin")
    if args.dump:
        print(f"[plain] size={len(cpp_plain)} sha256={hashlib.sha256(cpp_plain).hexdigest()}")
        for line in out[("write", "cpp")]:
            print(f"[write] {line}")

    # Phase 2: reopen the plaintext file with a key; init must regenerate it.
    shutil.copyfile(plain["cpp"], WORK / "cpp.plain.bin")
    shutil.copyfile(plain["rs"], WORK / "rs.plain.bin")
    out = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        rc, lines, err = run(Path(exe), scripts_dir / "attach1.txt", plain[side], env, "raw")
        if rc != 0:
            print(f"FAIL attach1 {side}: exit {rc}: {err!r}")
            return 1
        out[("attach1", side)] = lines
    if not compare_lines("attach1 narration", masked(out[("attach1", "cpp")]), masked(out[("attach1", "rs")])):
        return 1
    attach1_cpp = out[("attach1", "cpp")]
    if out[("attach1", "cpp")][:1] != ["attach frames=3"]:
        want(False, f"attach1 does not replay 3 frames: {out[('attach1', 'cpp')][:1]}")
    cpp_enc = plain["cpp"].read_bytes()
    rs_enc = plain["rs"].read_bytes()
    want(len(cpp_enc) == ENCRYPTED_SIZE, f"encrypted size {len(cpp_enc)} != {ENCRYPTED_SIZE}")
    want(len(cpp_enc) == len(rs_enc), "the encrypted sizes differ")
    for side, data in (("cpp", cpp_enc), ("rs", rs_enc)):
        header = encrypted_header(data)
        if not want(header is not None, f"{side}: the regenerated file does not start with a -3 header"):
            continue
        want(header["size"] == HEADER_FRAME_SIZE, f"{side}: header frame size {header['size']}")
        want(header_key_matches(header), f"{side}: key_hash does not match the file's own salt")
        want(dump_size(out[("attach1", side)]) == len(data), f"{side}: dumpfile size disagrees with the file")
    if args.dump:
        print(f"[attach1] sizes cpp={len(cpp_enc)} rs={len(rs_enc)}")
        for line in masked(out[("attach1", "cpp")]):
            print(f"[attach1] {line}")

    # Phase 3: a second reopen must leave the file alone.
    out = {}
    before = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        before[side] = plain[side].read_bytes()
        rc, lines, err = run(Path(exe), scripts_dir / "attach2.txt", plain[side], env, "raw")
        if rc != 0:
            print(f"FAIL attach2 {side}: exit {rc}: {err!r}")
            return 1
        out[("attach2", side)] = lines
    if not compare_lines("attach2 narration", masked(out[("attach2", "cpp")]), masked(out[("attach2", "rs")])):
        return 1
    attach2_cpp = out[("attach2", "cpp")]
    if out[("attach2", "cpp")][:1] != ["attach frames=4"]:
        want(False, f"attach2 does not replay 4 frames: {out[('attach2', 'cpp')][:1]}")
    for side in ("cpp", "rs"):
        want(plain[side].read_bytes() == before[side], f"attach2 {side} rewrote the encrypted file")
    if args.dump:
        for line in masked(out[("attach2", "cpp")]):
            print(f"[attach2] {line}")

    # Phase 3b: cross-reads of the encrypted files.
    read_dir = WORK / "read"
    read_dir.mkdir(parents=True, exist_ok=True)
    for reader, exe, source, own in (
        ("cpp-on-rs", args.cpp, plain["rs"], "cpp"),
        ("rs-on-cpp", args.rs, plain["cpp"], "rs"),
    ):
        copy = read_dir / f"{reader}.bin"
        shutil.copyfile(source, copy)
        rc, lines, err = run(Path(exe), scripts_dir / "attach2.txt", copy, env, "raw")
        if rc != 0:
            print(f"FAIL {reader}: exit {rc}: {err!r}")
            return 1
        if not compare_lines(f"{reader} narration", masked(out[("attach2", own)]), masked(lines)):
            return 1
        want(copy.read_bytes() == source.read_bytes(), f"{reader} rewrote the file")

    # Phase 3c: an orphaned `.new` -- what an interrupted `do_reindex` leaves
    # behind -- is renamed back over the missing file by `Binlog::init`
    # (Binlog.cpp:197-199) and then goes through the regenerate branch.
    orphan = {"cpp": WORK / "cpp.orphan.bin", "rs": WORK / "rs.orphan.bin"}
    out = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        source = WORK / f"{side}.plain.bin"
        (WORK / f"{orphan[side].name}.new").write_bytes(source.read_bytes())
        orphan[side].unlink(missing_ok=True)
        rc, lines, err = run(Path(exe), scripts_dir / "attach2.txt", orphan[side], env, "raw")
        if rc != 0:
            print(f"FAIL orphan {side}: exit {rc}: {err!r}")
            return 1
        out[("orphan", side)] = lines
    if not compare_lines("orphan narration", masked(out[("orphan", "cpp")]), masked(out[("orphan", "rs")])):
        return 1
    orphan_cpp = out[("orphan", "cpp")]
    if orphan_cpp[:1] != ["attach frames=3"]:
        want(False, f"orphan does not replay 3 frames: {orphan_cpp[:1]}")
    orphan_sizes = set()
    for side in ("cpp", "rs"):
        data = orphan[side].read_bytes()
        orphan_sizes.add(len(data))
        want(len(data) == ORPHAN_SIZE, f"orphan {side} size {len(data)} != {ORPHAN_SIZE}")
        header = encrypted_header(data)
        if want(header is not None, f"orphan {side}: the restored file does not start with a -3 header"):
            want(header["size"] == HEADER_FRAME_SIZE, f"orphan {side}: header frame size {header['size']}")
            want(header_key_matches(header), f"orphan {side}: key_hash does not match the file's own salt")
        want(not (WORK / f"{orphan[side].name}.new").exists(), f"orphan {side}: the .new was not consumed")
        want(dump_size(out[("orphan", side)]) == len(data), f"orphan {side}: dumpfile size disagrees with the file")
    want(len(orphan_sizes) == 1, f"the orphan regenerations differ in size: {sorted(orphan_sizes)}")

    # Phase 3d (negative): a stale `.new` next to an existing file is ignored;
    # the restore must never overwrite the main file.
    stale = {"cpp": WORK / "cpp.stale.bin", "rs": WORK / "rs.stale.bin"}
    out = {}
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        stale[side].write_bytes(plain[side].read_bytes())
        (WORK / f"{stale[side].name}.new").write_bytes(b"stale-new")
        rc, lines, err = run(Path(exe), scripts_dir / "attach2.txt", stale[side], env, "raw")
        if rc != 0:
            print(f"FAIL stale {side}: exit {rc}: {err!r}")
            return 1
        out[("stale", side)] = lines
    stale_cpp = out[("stale", "cpp")]
    for side in ("cpp", "rs"):
        if not compare_lines(f"stale {side} narration", masked(attach2_cpp), masked(out[("stale", side)])):
            return 1
        want(stale[side].read_bytes() == plain[side].read_bytes(), f"stale {side} rewrote the main file")
        want((WORK / f"{stale[side].name}.new").read_bytes() == b"stale-new", f"stale {side} touched the stale .new")

    # Phase 4: the wrong key pair.
    for side, exe in (("cpp", args.cpp), ("rs", args.rs)):
        rc, lines, err = run(Path(exe), scripts_dir / "wrong.txt", plain[side], env, "empty")
        out[("wrong", side)] = (rc, lines)
    if out[("wrong", "cpp")][0] != 3 or out[("wrong", "rs")][0] != 3:
        print(f"DIFF wrong-key exit: oracle={out[('wrong', 'cpp')][0]} rust={out[('wrong', 'rs')][0]}")
        return 1
    if not compare_lines("wrong-key narration", out[("wrong", "cpp")][1], out[("wrong", "rs")][1]):
        return 1
    for side in ("cpp", "rs"):
        want(plain[side].read_bytes() == before[side], f"wrong-key {side} rewrote the file")

    # Phase 5: FLOOR -- the plaintext write repeats, and a second C++ run 2 on a
    # fresh copy prints the same masked narration.
    floor_plain = WORK / "cpp.floor.bin"
    floor_plain.unlink(missing_ok=True)
    rc, lines, err = run(Path(args.cpp), scripts_dir / "write.txt", floor_plain, env, "empty")
    if rc != 0:
        print(f"FAIL floor write: exit {rc}: {err!r}")
        return 1
    if not compare_lines("floor write narration", write_cpp, lines):
        return 1
    want(floor_plain.read_bytes() == cpp_plain, "the second plaintext write is not byte-identical")

    floor_enc = WORK / "cpp.floor.enc.bin"
    shutil.copyfile(WORK / "cpp.plain.bin", floor_enc)
    rc, lines, err = run(Path(args.cpp), scripts_dir / "attach1.txt", floor_enc, env, "raw")
    if rc != 0:
        print(f"FAIL floor attach1: exit {rc}: {err!r}")
        return 1
    if not compare_lines("floor attach1 narration", masked(attach1_cpp), masked(lines)):
        return 1
    want(len(floor_enc.read_bytes()) == len(cpp_enc), "the second regeneration changed the size")

    floor_orphan = WORK / "cpp.floor.orphan.bin"
    (WORK / "cpp.floor.orphan.bin.new").write_bytes((WORK / "cpp.plain.bin").read_bytes())
    floor_orphan.unlink(missing_ok=True)
    rc, lines, err = run(Path(args.cpp), scripts_dir / "attach2.txt", floor_orphan, env, "raw")
    if rc != 0:
        print(f"FAIL floor orphan: exit {rc}: {err!r}")
        return 1
    if not compare_lines("floor orphan narration", masked(orphan_cpp), masked(lines)):
        return 1
    want(len(floor_orphan.read_bytes()) == ORPHAN_SIZE, "the second orphan regeneration changed the size")

    if args.selftest:
        checks = [
            len(cpp_plain) == 256,
            hashlib.sha256(cpp_plain).hexdigest() == PLAIN_SHA256,
            attach1_cpp[:1] == ["attach frames=3"],
            attach2_cpp[:1] == ["attach frames=4"],
            len(cpp_enc) == ENCRYPTED_SIZE,
            (encrypted_header(cpp_enc) or {}).get("size") == HEADER_FRAME_SIZE,
            orphan_cpp[:1] == ["attach frames=3"],
            len(orphan["cpp"].read_bytes()) == ORPHAN_SIZE,
            stale_cpp[:1] == ["attach frames=4"],
        ]
        for (name, field, expected), passed in zip(SELFTEST_CELLS, checks):
            if not passed:
                print(f"CHECK FAIL selftest {name}.{field} != {expected!r}")
                ok = False
        if ok:
            print(f"  selftest {len(SELFTEST_CELLS)} cells OK")

    elapsed = time.time() - started
    print(f"PASS cases=4 checks=6 elapsed={elapsed:.2f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

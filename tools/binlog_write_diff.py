"""Judge the td::Binlog write path: C++ oracle vs the Rust writer, byte for byte.

    uv run python tools/binlog_write_diff.py
    uv run python tools/binlog_write_diff.py --selftest

Both sides drive the same script against the same output path; the comparison is
the two *files* (bytes) plus the two narrations (stdout, line by line), so a
difference in either the framing or the returned ids shows up.

Unencrypted only: every run uses `DbKey::empty()`, so no AesCtrEncryption header
event exists and the file is plaintext. The encrypted writer (key derivation,
AES-CTR state across flush boundaries) is a different lane.

What the corpus pins down (measured against tddb/td/db/binlog/Binlog.cpp):
  * frame `[size][id][type][flags][extra][data][crc32]`, little endian,
    `size` = 32 + data length, `extra` always 0, crc32 = zlib's crc32 over the
    frame minus its own 4 bytes (BinlogEvent.cpp:66-70);
  * `add` takes the next id, `rewrite` burns a sequence number but writes the
    *target* id with flags=1, `erase` writes type=-2/flags=1 with no data;
  * `size % 4 != 0` is a LOG(FATAL) precondition (Binlog.cpp:232), so a raw
    payload must be 4-byte aligned -- the probe prints `skip … unaligned` where
    the oracle would abort, and both sides must agree on the refusal;
  * only flush/sync/close reach the disk, and how often you flush never changes
    the bytes (the `flushmany`/`flushonce` pair is compared to each other);
  * `last_event_id` is not persisted: a reopen rebuilds it from the replay, which
    only counts appended events, so ids burned by `rewrite`/`erase` and any
    service-type frame are gone -- the counter can even go backwards.
  * the file is not append-only: past 50 KiB with a 5:1 dead ratio `add_event`
    regenerates it from the live set (100 KiB at 4:1, 300 KiB at 3:1, 500 KiB at
    2:1), and each surviving frame keeps the bytes it was written with.

With `--key raw` the same corpus runs under AES-256-CTR. Two encrypted files can
never be byte equal (the header's 32-byte key_salt and 16-byte iv are random per
run, so the keystream -- and therefore every ciphertext byte -- differs), so the
criteria there are:
  * structure: same total size, same first-frame header (size/id/type/flags/extra)
    and the same per-frame size sequence, recovered from the decoders' `size`
    tags (frame size = data + 32) and checked to sum to the file length;
  * td's own decoder reads both files: `binlog_dump.exe` (which validates every
    frame's crc32 while decrypting) and the read lane's `binlog_head.exe` print
    identical `LogEvent[…]` lines for the C++ file and the Rust file -- this is
    what makes ciphertext equality unnecessary: a single wrong keystream byte
    breaks the crc;
  * randomness stays local: two oracle runs of the same script agree on every
    byte up to the salt's length prefix (measured: 33 shared bytes -- the 28-byte
    frame header, the zeroed flags word and the `0x20` salt length) and diverge
    inside key_salt, so nothing structural is random;
  * Python recomputes the key and `key_hash` from the file's own key_salt with
    `hashlib.pbkdf2_hmac` / `hmac` and replays the header-event layout, plus the
    crc32 of that plaintext frame.
`change_key` is driven through `Binlog::change_key`; it regenerates the file with
a fresh header, and the Python check uses the key the script ends with, so a
`change_key raw …` that is then reverted is judged end to end. `change_key empty`
drops encryption and the file is then compared byte by byte again.

Both probes also take `--key <spec>` / `--old-key <spec>` (`empty` | `raw` |
`raw:<hex>`), i.e. `Binlog::init`'s `db_key`/`old_db_key` pair, and `--keep`
leaves the file on disk. Together those reach every reload branch: a header that
matches the new key (`db_key_used_`, nothing written), one that only matches the
old key (regenerate under the new one), a wrong key (`Wrong password`, both
probes print `init failed code=-1037284 message=Wrong password` and exit 3), and
an empty key over an encrypted file (migrate to plaintext).

The storage §4 items that neither lane had driven (docs/facts.md F323/F324,
F330/F331):
  * `reindex_plain` / `reindex_enc` cross the automatic reindex trigger for real.
    200 live frames totalling 66908 bytes plus 598 same-size rewrites take
    `fd_size` from 267500 (no reindex) to 267836 (`fd_size / 4 > 66908`), and the
    last rewrite is the one that fires, so the file must end as the live set
    alone: `summary frames=200 size=66908`, no partial frame. Under `--key raw`
    the 128-byte header counts in `fd_size` too, so the crossing is one rewrite
    earlier for every other corpus; 66908 was chosen to land both keys on the
    same rewrite (encrypted `fd_size / 4` is one byte short at 597).
  * `reopen_key` writes a plaintext corpus with `--key empty`, then reopens the
    same path twice with `--key raw --keep` (`--keep` = do not
    `Binlog::destroy`). Run 2 is `Binlog::init`'s regenerate branch:
    `db_key_used_ == false` on a plaintext file, so `do_reindex()` installs a
    `-3` header and re-encrypts the live set (128 + 76 bytes here). Run 3 finds
    `db_key_used_ == true` and must leave the file byte-for-byte alone.
  * `reindex_salt` stops the reindex corpus one rewrite short of the trigger,
    then lets a `--keep` run perform that rewrite on the same file: the
    automatic reindex keeps the header's key_salt and only draws a fresh iv
    (`reset_encryption` reuses `aes_ctr_key_salt_`), while `change_key` and the
    init regenerate start from a cleared salt.
  * replay after a regeneration is NOT line-identical to replay before it, which
    F326 predicted it would be. `do_reindex` re-emits each live frame with the
    bytes it was written with, so a surviving `rewrite` keeps Flags::Rewrite, and
    the regenerated file lists each id once in ascending order -- nothing has a
    predecessor to fold the flag into, so the replay reports `flags=1` for
    exactly the ids the script rewrote. Measured: 199 of `reindex_plain`'s 200
    lines change, only in that field, and the untouched tail id does not.
    `expect_after_reindex` states that rule from the script, not from the output.
  * `migrate_enc` / `migrate_plain` / `wrong_key` / `same_key_reopen`
    (`migration_block`) drive the `change_key` migration branch of §4. One
    76-byte live set (`MIGRATE_WRITE`: a rewritten id 1 and a TL-string id 3, id 2
    erased) is written under `raw` (A), then reopened with `--key raw:<B>
    --old-key raw --keep`: the load falls back to A, never sets `db_key_used_`,
    and init regenerates the file under B -- 128 + 76 bytes, `key_hash`
    recomputed from the new salt with B, and a reopen with B alone replays it
    (`flags=1` for id 1). The plaintext variant (`--key empty --old-key raw`)
    has no random salt at all, so its result is compared byte for byte.
    `wrong_key` drops the old key: exit 3 and the same one-line narration on both
    sides. `same_key_reopen` opens with the key the file already has: the file
    must be byte-identical before and after. No ciphertext byte is compared in
    the encrypted cases -- size, replay, cross-reads and the Python key checks
    stand in for that.

The Python side recomputes one frame's crc32 with zlib and reads the header
fields back, which is the third opinion next to the two implementations.

Coverage boundary and invalidation: the unencrypted writer is judged byte for
byte and the encrypted one structurally (size, frame sequence, cross-reads, the
key and key_hash recomputed in Python), so a change inside `reset_encryption` or
`AesCtrEncryptionEvent` shows up as a size/frame-sequence/cross-read difference
rather than as a byte difference. The corpus deliberately touches only live ids, because rewriting or
erasing an unknown id makes `BinlogEventsProcessor` return an error that
`Binlog` turns into LOG(FATAL) on the oracle side; the two `skip …` narrations
cover the alignment precondition instead. Any edit to the frame layout,
`create_raw`, the `size % 4` precondition or the replay's id accounting in
tddb/td/db/binlog/ must be re-measured before this gate is trusted. stdout is
compared; the C++ side's LOG output goes to stderr and is ignored.

Exit codes: 0 = PASS, 1 = diff / self-test failure, 2 = missing binary.

`--encrypted` runs only the encrypted corpus (same entry point, for iteration);
the default and `--selftest` run both halves.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/binlog_write_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/binlog_write_probe.exe"
DUMP = Path("C:/projects/td/.td-build/tddb/binlog_dump.exe")
HEAD = REPO / "rust/target/x86_64-pc-windows-gnu/release/binlog_head.exe"
WORK = REPO / "work" / "binlog-write"

HEADER_SIZE = 4 + 8 + 4 + 4 + 8
TAIL_SIZE = 4
MIN_SIZE = HEADER_SIZE + TAIL_SIZE
HEADER_FLAGS_SIZE = 4  # END_STORE_FLAGS' zeroed uint32 at the start of the header event
SERVICE_AES_CTR_ENCRYPTION = -3
KEY_CHECK = b"cucumbers everywhere"
DEFAULT_KEY = b"cucumber"


def hexed(data: bytes) -> str:
    return data.hex() if data else "-"


BIG = bytes(range(256)) * 256  # 65536 bytes, exactly 64 KiB

# The §4 reindex corpus: 199 live events of a 304-byte payload (336-byte frames)
# plus one 12-byte payload (a 44-byte frame), so the live set is 199 * 336 + 44 =
# 66908 bytes; then same-size rewrites, which grow `fd_size` by one 336-byte
# frame each while `total_raw_events_size` stays exactly 66908. Measured on the
# oracle: `fd_size` reaches 267500 at 597 rewrites (fd/4 = 66875 <= 66908, no
# reindex) and 267836 at 598 (fd/4 = 66959 > 66908 -> reindex), so the 598th
# rewrite is the one that regenerates the file and the script ends on the live
# set. The (100000,4) row is always the first to fire: the (50000,5) row needs
# fd > 5 * live, and fd cannot reach that before 4 * live does.
# Under `--key raw` the 128-byte header also counts in `fd_size`, which moves the
# crossing one rewrite earlier; 66908 was picked so both keys cross on the same
# rewrite (encrypted fd/4 = 66907 at 597, one byte short).
REINDEX_PAYLOAD = b"ABCDEFGHIJKLMNOP" * 19  # 304 bytes -> a 336-byte frame
REINDEX_TAIL = bytes(range(12))  # 12 bytes -> a 44-byte frame, never rewritten
REINDEX_EVENTS = 199
REINDEX_REWRITES = 598
REINDEX_LIVE = REINDEX_EVENTS * (32 + len(REINDEX_PAYLOAD)) + 32 + len(REINDEX_TAIL)
REINDEX_HEADER = 128  # the type -3 frame a keyed file starts with
REINDEX_SALT_PRE_SIZE = REINDEX_HEADER + REINDEX_LIVE + (REINDEX_REWRITES - 1) * (32 + len(REINDEX_PAYLOAD))
REINDEX_SALT_POST_SIZE = REINDEX_HEADER + REINDEX_LIVE


def reindex_script(rewrites: int = REINDEX_REWRITES) -> list[str]:
    """`reindex_plain`/`reindex_enc`: grow a 66908-byte live set past 4 * 66908.

    The rewrites cycle over ids 1..199 and never touch the 44-byte tail id, so
    the live byte count is constant and only `fd_size` moves.
    """
    body = [
        f"bulk {REINDEX_EVENTS} 7 {hexed(REINDEX_PAYLOAD)}",
        f"add 7 {hexed(REINDEX_TAIL)}",
        "close",
        "reopen",
        "nextid",
    ]
    for index in range(rewrites):
        body.append(f"rewrite {index % REINDEX_EVENTS + 1} 7 {hexed(REINDEX_PAYLOAD)}")
    body += ["close", "reopen", "nextid", "close"]
    return body


def reindexed_ids() -> set[int]:
    return {index % REINDEX_EVENTS + 1 for index in range(REINDEX_REWRITES)}


CASES = [
    # an empty script: init() creates the file, nothing is ever written
    ("emptyscript", ["# nothing at all"]),
    ("single", ["add 7 41424344", "close"]),
    (
        "multi",
        [
            "add 7 41424344",
            "add 42 4142434445464748",
            "add 1000 4142434445464748494a4b4c",
            "close",
        ],
    ),
    # an empty payload still writes a full 32-byte frame
    ("zerodata", ["add 42 -", "add 7 41424344", "close"]),
    # a 1-byte payload is impossible as a raw Slice (size 33 is not 4-aligned),
    # but a TL `string` pads it to 4 bytes on disk
    ("onebyte", ["add 7 41", "addtl 7 41", "close"]),
    ("big", [f"add 7 {hexed(BIG)}", "close"]),
    (
        "rewrite",
        [
            "add 7 41424344",
            "add 7 45464748",
            "rewrite 1 9 0102030405060708",
            "close",
            "reopen",
            "nextid",
            "close",
        ],
    ),
    (
        "erase",
        [
            "add 7 41424344",
            "add 8 45464748",
            "erase 1",
            "close",
            "reopen",
            "nextid",
            "close",
        ],
    ),
    (
        "interleaved",
        [
            "add 7 41424344",
            "add 8 45464748",
            "rewrite 2 9 00000000",
            "add 10 11121314",
            "erase 1",
            "rewrite 4 11 20212224",
            "add 12 31323334",
            "close",
        ],
    ),
    ("closereopen", ["add 7 41424344", "close", "reopen", "add 7 45464748", "nextid", "close"]),
    ("flushmany", ["add 7 41424344", "flush", "add 7 45464748", "flush", "add 7 48474645", "close"]),
    ("flushonce", ["add 7 41424344", "add 7 45464748", "add 7 48474645", "flush", "close"]),
    # the sequence number spent by a rewrite is never written, so the reopened
    # counter goes backwards (5 -> 3 here) and the next add reuses it
    (
        "reopenids",
        [
            "add 7 41424344",
            "add 8 45464748",
            "nextid",
            "rewrite 2 9 00000000",
            "nextid",
            "close",
            "reopen",
            "nextid",
            "add 7 01020304",
            "close",
        ],
    ),
    ("lazy", ["add 7 41424344", "lazy", "add 8 45464748", "lazy", "add 9 48474645", "close"]),
    (
        "erasebatch",
        [
            "add 7 41424344",
            "add 8 45464748",
            "add 9 48474645",
            "erasebatch 1,3",
            "close",
            "reopen",
            "nextid",
            "close",
        ],
    ),
    # TL string padding: 1 / 10 / 253 / 254 bytes -> 4 / 12 / 256 / 260 on disk
    (
        "strpad",
        [
            f"addtl 7 {hexed(bytes([0x41]))}",
            f"addtl 7 {hexed(bytes(range(10)))}",
            f"addtl 7 {hexed(bytes([0x62]) * 253)}",
            f"addtl 7 {hexed(bytes([0x63]) * 254)}",
            "close",
        ],
    ),
    # a negative type is written but skipped by the replay: nextid does not move
    ("svc", ["add -5 00000000", "add -1 00000000", "add 7 41424344", "close", "reopen", "nextid", "close"]),
    # a Rewrite frame whose target is past everything seen so far is appended as
    # a *live* event with flags=1, while a service frame past it is skipped --
    # and the later add then repeats id 9 in the file
    (
        "quirk",
        [
            "add 7 41424344",
            "rewrite 7 9 41414141",
            "erase 9",
            "close",
            "reopen",
            "nextid",
            "add 7 02020202",
            "close",
        ],
    ),
    ("unaligned", ["add 7 41", "add 7 414243", "rewrite 1 9 41", "add 7 41424344", "close"]),
    # the writer is not append-only: 1500 rewrites of one id push the file past
    # 50 KiB with a 5:1 dead ratio, so add_event reindexes and the final file is
    # the folded live set (measured: 114 frames, 4104 bytes)
    ("compact", ["add 7 41424344"] + ["rewrite 1 7 45464748"] * 1500 + ["add 7 48474645", "close"]),
    # the §4 automatic reindex at scale: 200 live frames, 598 same-size rewrites,
    # the last of which pushes `fd_size` past 4 * 66908 (see REINDEX_* above).
    # The file must end as the live set only -- 200 frames, 66908 bytes -- and the
    # replay after that regeneration differs from the replay before it in exactly
    # one field per rewritten id (flags 0 -> 1), which reindex_block checks.
    ("reindex_plain", reindex_script()),
]

# (case, the key the script ends with, script). Every entry is opened with
# `--key raw` = DbKey::raw_key("cucumber"); `change_key` may move it elsewhere.
ENCRYPTED_CASES = [
    (
        "enc_basic",
        DEFAULT_KEY,
        ["add 7 41424344", "add 8 45464748", "rewrite 1 9 0102030405060708", "erase 2", "close"],
    ),
    # three flushes: the keystream has to continue across flush boundaries
    (
        "enc_flush",
        DEFAULT_KEY,
        ["add 7 41424344", "flush", "add 8 45464748", "flush", "add 9 48474645", "close"],
    ),
    (
        "enc_reopen",
        DEFAULT_KEY,
        ["add 7 41424344", "add 8 45464748", "close", "reopen", "nextid", "add 7 01020304", "close"],
    ),
    # 64 KiB in one frame crosses the lazy_flush threshold mid-stream
    ("enc_big", DEFAULT_KEY, [f"add 7 {hexed(BIG)}", "add 8 45464748", "close"]),
    # change_key to the same key still regenerates the header (new salt and iv)
    (
        "enc_change_same",
        DEFAULT_KEY,
        ["add 7 41424344", "add 8 45464748", "change_key raw 637563756d626572", "add 9 48474645", "close"],
    ),
    # away to another key and back: the final read only works if the second
    # change_key re-encrypted the frames written under the first one
    (
        "enc_rekey",
        DEFAULT_KEY,
        [
            "add 7 41424344",
            "change_key raw 6f74686572206b6579",
            "add 8 45464748",
            "change_key raw 637563756d626572",
            "add 9 48474645",
            "close",
        ],
    ),
    # dropping the key regenerates the file as plaintext: full byte comparison
    (
        "enc_then_plain",
        None,
        ["add 7 41424344", "add 8 45464748", "change_key empty", "add 9 48474645", "close"],
    ),
]

EVENT_RE = re.compile(r"LogEvent\[\[event_id:0x([0-9a-f]+)\]\[type:(-?\d+)\]\[flags:(\d+)\]\[size:(\d+)\]")

# Measured with binlog_head on the oracle's own file: the decrypted frame
# sequence every script must produce, as (id, type, flags, data length). This is
# what the ciphertext has to say once decrypted, and it was copied from a run --
# no AES anywhere in the table. The payload bytes themselves are pinned by the
# cpp-vs-rust decoder comparison.
EXPECTED_EVENTS = {
    "enc_basic": [(0, -3, 0, 96), (1, 7, 0, 4), (2, 8, 0, 4), (1, 9, 1, 8), (2, -2, 1, 0)],
    "enc_flush": [(0, -3, 0, 96), (1, 7, 0, 4), (2, 8, 0, 4), (3, 9, 0, 4)],
    "enc_reopen": [(0, -3, 0, 96), (1, 7, 0, 4), (2, 8, 0, 4), (4, 7, 0, 4)],
    "enc_big": [(0, -3, 0, 96), (1, 7, 0, 65536), (2, 8, 0, 4)],
    "enc_change_same": [(0, -3, 0, 96), (1, 7, 0, 4), (2, 8, 0, 4), (3, 9, 0, 4)],
    "enc_rekey": [(0, -3, 0, 96), (1, 7, 0, 4), (2, 8, 0, 4), (3, 9, 0, 4)],
    "enc_then_plain": [(1, 7, 0, 4), (2, 8, 0, 4), (3, 9, 0, 4)],
}


def frame_prefix(data: bytes):
    """First frame's size and header when the file starts with a valid frame."""
    if len(data) < MIN_SIZE:
        return None
    size = struct.unpack_from("<I", data, 0)[0]
    if size < MIN_SIZE or size > len(data):
        return None
    return size


def is_encrypted(data: bytes) -> bool:
    size = frame_prefix(data)
    return size is not None and struct.unpack_from("<i", data, 12)[0] == SERVICE_AES_CTR_ENCRYPTION


def common_prefix(left: bytes, right: bytes) -> int:
    limit = min(len(left), len(right))
    index = 0
    while index < limit and left[index] == right[index]:
        index += 1
    return index


def tl_string(data: bytes, offset: int):
    """One TL string: length prefix, payload, zero padding. Returns (value, next)."""
    first = data[offset]
    if first < 254:
        length, prefix = first, 1
    elif first == 254:
        length = data[offset + 1] | data[offset + 2] << 8 | data[offset + 3] << 16
        prefix = 4
    else:
        length = int.from_bytes(data[offset + 1 : offset + 6], "little")
        prefix = 8
    start = offset + prefix
    end = start + length
    padded = end + (4 - end % 4) % 4
    return data[start:end], padded


def decoder_lines(exe: Path, path: Path, env) -> tuple[int, list[str]]:
    """`binlog_dump` narrates through LOG(PLAIN) on stderr, `binlog_head` on stdout."""
    proc = subprocess.run([str(exe), str(path)], capture_output=True, env=env)
    text = proc.stdout.decode("utf-8", "replace") + "\n" + proc.stderr.decode("utf-8", "replace")
    return proc.returncode, [line for line in text.splitlines() if line.strip()]


def event_rows(lines: list[str]):
    rows = []
    for line in lines:
        match = EVENT_RE.search(line)
        if match:
            rows.append((int(match.group(1), 16), int(match.group(2)), int(match.group(3)), int(match.group(4))))
    return rows


def mask_header(lines: list[str]) -> list[str]:
    """Hide the one legitimately random line: the header event's salt/iv/hash.

    Everything else a decoder prints is plaintext and must match byte for byte.
    The header payload itself is judged by check_encryption_header and by td
    accepting the file at all (a wrong key makes the decoder fail).
    """
    masked = []
    for line in lines:
        match = EVENT_RE.search(line)
        if match and int(match.group(1), 16) == 0 and int(match.group(2)) == SERVICE_AES_CTR_ENCRYPTION:
            head, _, _ = line.partition("[data:")
            line = head + "[data:<random salt|iv|key_hash>]"
        masked.append(line)
    return masked


def check_encryption_header(name: str, data: bytes, key: bytes):
    """Third opinion: replay the header layout and the key derivation in Python.

    Returns the derived key as hex, or None if any check failed.
    """
    ok = True

    def want(condition: bool, message: str) -> bool:
        nonlocal ok
        if not condition:
            print(f"SELFTEST FAIL: {name}: {message}")
            ok = False
        return condition

    size = frame_prefix(data)
    if not want(size is not None and is_encrypted(data), "the file must start with a type -3 frame"):
        return None
    size = int(size)
    event_id, event_type, flags, extra = struct.unpack_from("<QiiQ", data, 4)
    want(size == 128, f"header frame is 128 bytes, got {size}")
    want(
        (event_id, event_type, flags, extra) == (0, SERVICE_AES_CTR_ENCRYPTION, 0, 0),
        f"header id/type/flags/extra = {event_id}/{event_type}/{flags}/{extra}",
    )
    want(
        struct.unpack_from("<I", data, size - TAIL_SIZE)[0] == zlib.crc32(data[: size - TAIL_SIZE]),
        "header frame crc32",
    )
    payload = data[HEADER_SIZE : size - TAIL_SIZE]
    want(payload[:4] == b"\x00\x00\x00\x00", "END_STORE_FLAGS writes one zeroed u32")
    offset = 4
    salt, offset = tl_string(payload, offset)
    iv, offset = tl_string(payload, offset)
    stored_hash, offset = tl_string(payload, offset)
    want((len(salt), len(iv), len(stored_hash)) == (32, 16, 32), f"salt/iv/hash sizes {len(salt)}/{len(iv)}/{len(stored_hash)}")
    want(offset == len(payload), f"header payload is exactly four fields, {len(payload)} bytes")
    derived = hashlib.pbkdf2_hmac("sha256", key, salt, 2, dklen=32)
    want(
        hmac.new(derived, KEY_CHECK, "sha256").digest() == stored_hash,
        f"key_hash mismatch for key {key!r}: {hmac.new(derived, KEY_CHECK, 'sha256').hexdigest()} != {stored_hash.hex()}",
    )
    return derived.hex() if ok else None


def encryption_salt(data: bytes):
    """The `-3` header's (key_salt, iv), or (None, None)."""
    size = frame_prefix(data)
    if size is None or not is_encrypted(data):
        return None, None
    payload = data[HEADER_SIZE : size - TAIL_SIZE]
    salt, offset = tl_string(payload, HEADER_FLAGS_SIZE)
    iv, offset = tl_string(payload, offset)
    return salt, iv


def script_text(cases) -> str:
    lines = []
    for case in cases:
        name, body = case[0], case[-1]
        lines.append(f"# case {name}")
        lines.extend(body)
    return "\n".join(lines) + "\n"


def case_text(body) -> str:
    return "\n".join(body) + "\n"


def run(
    exe: Path,
    script: Path,
    out: Path,
    env: dict,
    key: str = "empty",
    keep: bool = False,
    old_key: str | None = None,
):
    args = [str(exe), "--key", key]
    if old_key is not None:
        args += ["--old-key", old_key]
    args += (["--keep"] if keep else []) + [str(script), str(out)]
    proc = subprocess.run(args, capture_output=True, env=env)
    return proc.returncode, proc.stdout.decode("utf-8", "replace").splitlines()


def window(data: bytes, offset: int, span: int = 24) -> str:
    low = max(0, offset - span)
    return data[low : offset + span].hex() or "-"


def compare_files(name: str, cpp: bytes, rs: bytes) -> bool:
    if cpp == rs:
        return True
    if len(cpp) != len(rs):
        print(f"DIFF {name} size: oracle={len(cpp)} rust={len(rs)}")
    offset = next((i for i in range(min(len(cpp), len(rs))) if cpp[i] != rs[i]), min(len(cpp), len(rs)))
    print(
        f"DIFF {name} offset={offset} "
        f"oracle={window(cpp, offset)} rust={window(rs, offset)}"
    )
    return False


def compare_lines(name: str, cpp, rs) -> bool:
    if cpp == rs:
        return True
    for index in range(max(len(cpp), len(rs))):
        left = cpp[index] if index < len(cpp) else None
        right = rs[index] if index < len(rs) else None
        if left != right:
            print(f"DIFF {name} line {index + 1}: oracle={left!r} rust={right!r}")
            return False
    return True


def compare_expected(name: str, expected, actual) -> bool:
    """Same as compare_lines for checks where both sides are one implementation:
    a derived expectation against an observed narration, not oracle against Rust."""
    if expected == actual:
        return True
    for index in range(max(len(expected), len(actual))):
        left = expected[index] if index < len(expected) else None
        right = actual[index] if index < len(actual) else None
        if left != right:
            print(f"DIFF {name} line {index + 1}: expected={left!r} actual={right!r}")
            return False
    return True


def frames(data: bytes):
    offset = 0
    rows = []
    while offset + 4 <= len(data):
        size = struct.unpack_from("<I", data, offset)[0]
        if size < MIN_SIZE or offset + size > len(data):
            break
        event_id, event_type, flags, extra = struct.unpack_from("<QiiQ", data, offset + 4)
        crc = struct.unpack_from("<I", data, offset + size - TAIL_SIZE)[0]
        rows.append(
            {
                "offset": offset,
                "size": size,
                "id": event_id,
                "type": event_type,
                "flags": flags,
                "extra": extra,
                "data": data[offset + HEADER_SIZE : offset + size - TAIL_SIZE],
                "crc": crc,
            }
        )
        offset += size
    return rows, offset


def selftest(cpp_files: dict[str, bytes]) -> bool:
    def want(condition: bool, message: str) -> bool:
        if not condition:
            print(f"SELFTEST FAIL: {message}")
        return condition

    ok = True

    # 1. hand-computed frame geometry: add 7 41424344 -> 32 header + 4 data
    single = cpp_files["single"]
    ok &= want(len(single) == 36, f"single must be 36 bytes, got {len(single)}")
    rows, consumed = frames(single)
    ok &= want(len(rows) == 1 and consumed == 36, "single must hold exactly one frame")
    row = rows[0]
    ok &= want(row["size"] == 36, f"first frame size must be 36, got {row['size']}")
    ok &= want(struct.unpack_from("<I", single, 0)[0] == 36, "size field is the first u32")
    ok &= want(row["id"] == 1, f"first add takes id 1, got {row['id']}")
    ok &= want(row["type"] == 7 and row["flags"] == 0 and row["extra"] == 0, "type/flags/extra of a plain add")
    ok &= want(row["data"] == bytes.fromhex("41424344"), "the payload sits right after the 24-byte header")
    # 2. third opinion: crc32 over size-4 bytes, recomputed with zlib
    expected_crc = zlib.crc32(single[: row["size"] - TAIL_SIZE])
    ok &= want(
        row["crc"] == expected_crc,
        f"crc32 over the first {row['size'] - TAIL_SIZE} bytes: file={row['crc']:08x} zlib={expected_crc:08x}",
    )
    ok &= want(
        struct.unpack_from("<I", single, 32)[0] == expected_crc,
        "the crc is the last 4 bytes and equals zlib's crc32 of the frame minus them",
    )
    # recorded once from the oracle, so the check does not rest on zlib alone
    ok &= want(row["crc"] == 0x48903662, f"the single frame's crc is 0x48903662, got {row['crc']:08x}")

    # 3. an empty payload still writes a 32-byte frame
    zero = cpp_files["zerodata"]
    zero_rows, _ = frames(zero)
    ok &= want(len(zero_rows) == 2, "zerodata has two frames")
    ok &= want(zero_rows[0]["size"] == 32 and zero_rows[0]["data"] == b"", "an empty add is a 32-byte frame")
    ok &= want(zero_rows[0]["type"] == 42, "the empty add keeps its type")
    ok &= want(
        zero_rows[0]["crc"] == zlib.crc32(zero[:28]), f"empty-frame crc {zero_rows[0]['crc']:08x} != zlib"
    )

    # 4. the TL string padding rule: 1-byte payload -> 01 41 00 00
    one_rows, _ = frames(cpp_files["onebyte"])
    ok &= want(len(one_rows) == 1, "onebyte writes a single frame (the raw 1-byte add is refused)")
    ok &= want(
        one_rows[0]["data"] == bytes.fromhex("01410000"),
        f"TL string(1 byte) is 01410000, got {one_rows[0]['data'].hex()}",
    )

    # 5. the empty file has the well-known sha256 of nothing
    ok &= want(cpp_files["emptyscript"] == b"", "an empty script leaves a 0-byte binlog")
    ok &= want(
        hashlib.sha256(cpp_files["emptyscript"]).hexdigest()
        == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "sha256 of the empty binlog",
    )

    # 6. flush boundaries never change the bytes
    ok &= want(
        cpp_files["flushmany"] == cpp_files["flushonce"],
        "three flushes and one flush must produce identical files",
    )

    # 7. the dead-ratio rule really compacted: append-only would be ~54 KiB
    compact = cpp_files["compact"]
    compact_rows, compact_consumed = frames(compact)
    ok &= want(len(compact) == 4104, f"compact must shrink to 4104 bytes, got {len(compact)}")
    ok &= want(compact_consumed == len(compact), "compact has no partial frame")
    ok &= want(len(compact_rows) == 114, f"compact keeps 114 frames, got {len(compact_rows)}")
    ok &= want(
        all(row["size"] == 36 for row in compact_rows),
        "every surviving frame is a 36-byte rewrite",
    )

    # 8. one flipped byte must be caught by the same comparator
    corrupted = bytearray(cpp_files["single"])
    corrupted[16] ^= 0x01  # the `extra` field
    captured = io.StringIO()
    with redirect_stdout(captured):
        caught = not compare_files("single", bytes(corrupted), cpp_files["single"])
    ok &= want(caught, "the comparator must catch a flipped `extra` byte")
    ok &= want("offset=16" in captured.getvalue(), f"the diff must name offset 16: {captured.getvalue()!r}")

    # 9. the §4 reindex really fired: append-only would be 267836 bytes, the file
    #    is the live set only -- 200 frames, 199 of them rewrites
    reindex = cpp_files["reindex_plain"]
    reindex_rows, reindex_consumed = frames(reindex)
    ok &= want(
        len(reindex) == REINDEX_LIVE,
        f"reindex_plain must shrink to the live {REINDEX_LIVE} bytes, got {len(reindex)}",
    )
    ok &= want(reindex_consumed == len(reindex), "reindex_plain has no partial frame")
    ok &= want(
        len(reindex_rows) == REINDEX_EVENTS + 1,
        f"reindex_plain keeps {REINDEX_EVENTS + 1} frames, got {len(reindex_rows)}",
    )
    ok &= want(
        sum(row["size"] for row in reindex_rows) == REINDEX_LIVE,
        "the surviving frames sum to the file length",
    )
    ok &= want(
        [row["flags"] for row in reindex_rows] == [1] * REINDEX_EVENTS + [0],
        "the reindex keeps every rewrite frame's Flags::Rewrite and the tail id's 0",
    )

    return ok


def plaintext_block(args, env) -> tuple[int, int]:
    """Both sides write every case; compare the files and the narration."""
    cpp_files: dict[str, bytes] = {}
    total_bytes = 0
    for name, body in CASES:
        script = WORK / "scripts" / f"{name}.txt"
        script.write_text(case_text(body))
        cpp_out = WORK / "cpp" / f"{name}.binlog"
        rs_out = WORK / "rs" / f"{name}.binlog"
        cpp_rc, cpp_lines = run(Path(args.cpp), script, cpp_out, env)
        rs_rc, rs_lines = run(Path(args.rs), script, rs_out, env)
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc}")
            return 1
        if cpp_rc != 0:
            print(f"FAIL {name}: both sides exited {cpp_rc}")
            return -1, 0
        cpp_bytes = cpp_out.read_bytes()
        rs_bytes = rs_out.read_bytes()
        cpp_files[name] = cpp_bytes
        total_bytes += len(cpp_bytes) + len(rs_bytes)
        if not compare_files(name, cpp_bytes, rs_bytes):
            return -1, 0
        if not compare_lines(name, cpp_lines, rs_lines):
            return -1, 0

        # FLOOR: the oracle must produce the same file twice
        floor_out = WORK / "cpp" / f"{name}.floor.binlog"
        floor_rc, floor_lines = run(Path(args.cpp), script, floor_out, env)
        if floor_rc != cpp_rc or floor_lines != cpp_lines or floor_out.read_bytes() != cpp_bytes:
            print(f"FLOOR FAIL: the oracle is not deterministic on {name}")
            return -1, 0
        floor_out.unlink()

    if args.selftest:
        if not selftest(cpp_files):
            return -1, 0
        print(
            "SELFTEST OK: frame geometry, zlib crc32, empty payload, TL string padding, "
            "flush equivalence, reindex collapse"
        )
    return len(CASES), total_bytes


def encrypted_block(args, env) -> tuple[int, int, dict]:
    """AES-256-CTR cases: structure, cross-reads, randomness locality, Python key."""
    # The decoders may regenerate the file they are given (binlog_dump opens with
    # the default `cucumber` key and reindexes a file that is not encrypted that
    # way), so they always read throwaway copies.
    read_dir = WORK / "read"
    shutil.rmtree(read_dir, ignore_errors=True)
    read_dir.mkdir(parents=True, exist_ok=True)

    total_bytes = 0
    measurements = {"frame0": 0, "first_diff": [], "keys": []}
    for name, final_key, body in ENCRYPTED_CASES:
        script = WORK / "scripts" / f"{name}.txt"
        script.write_text(case_text(body))
        cpp_out = WORK / "cpp" / f"{name}.binlog"
        cpp_second = WORK / "cpp" / f"{name}.2.binlog"
        rs_out = WORK / "rs" / f"{name}.binlog"
        cpp_rc, cpp_lines = run(Path(args.cpp), script, cpp_out, env, key="raw")
        second_rc, second_lines = run(Path(args.cpp), script, cpp_second, env, key="raw")
        rs_rc, rs_lines = run(Path(args.rs), script, rs_out, env, key="raw")
        if cpp_rc != rs_rc:
            print(f"DIFF {name} exit code: oracle={cpp_rc} rust={rs_rc}")
            return -1, 0, measurements
        if cpp_rc != 0:
            print(f"FAIL {name}: both sides exited {cpp_rc}")
            return -1, 0, measurements
        if second_rc != 0:
            print(f"FLOOR FAIL: the oracle exited {second_rc} on the second run of {name}")
            return -1, 0, measurements
        cpp = cpp_out.read_bytes()
        again = cpp_second.read_bytes()
        rust = rs_out.read_bytes()
        total_bytes += len(cpp) + len(again) + len(rust)

        # the narration carries no salt/iv/hash, so it must match exactly
        if not compare_lines(f"{name} narration", cpp_lines, rs_lines):
            return -1, 0, measurements
        if second_lines != cpp_lines:
            print(f"FLOOR FAIL: the oracle narration changed on the second run of {name}")
            return -1, 0, measurements

        # 1. two independent decoders read both implementations' output; the
        #    decrypted frame sequence must be the one the script asked for
        cpp_copy = read_dir / f"{name}.cpp.binlog"
        rust_copy = read_dir / f"{name}.rs.binlog"
        second_copy = read_dir / f"{name}.second.binlog"
        for tool, label in ((DUMP, "binlog_dump"), (HEAD, "binlog_head")):
            if not Path(tool).exists():
                print(f"MISSING {tool}")
                return -1, 0, measurements
            # fresh copies per tool: binlog_dump reindexes (and therefore rewrites)
            # a file that is not encrypted with the key it opens with
            cpp_copy.write_bytes(cpp)
            rust_copy.write_bytes(rust)
            second_copy.write_bytes(again)
            cpp_status, cpp_view = decoder_lines(Path(tool), cpp_copy, env)
            rust_status, rust_view = decoder_lines(Path(tool), rust_copy, env)
            _, second_view = decoder_lines(Path(tool), second_copy, env)
            if cpp_status != 0 or rust_status != 0:
                detail = rust_view[-1] if rust_view else ""
                print(
                    f"DIFF {name} {label} exit: oracle={cpp_status} rust={rust_status} "
                    f"last={detail[:160]!r}"
                )
                return -1, 0, measurements
            cpp_view = mask_header(cpp_view)
            rust_view = mask_header(rust_view)
            second_view = mask_header(second_view)
            if not compare_lines(f"{name} {label} cpp-vs-rust", cpp_view, rust_view):
                return -1, 0, measurements
            if not compare_lines(f"{name} {label} cpp-vs-second", cpp_view, second_view):
                return -1, 0, measurements
            rows = event_rows(cpp_view)
            decoded_size = sum(row[3] + MIN_SIZE for row in rows)
            if decoded_size != len(cpp):
                print(f"DIFF {name} {label} structure: decoded {decoded_size} bytes, file has {len(cpp)}")
                return -1, 0, measurements
            if label == "binlog_dump":
                # identical per-frame size sequence on both implementations
                rust_rows = event_rows(rust_view)
                if [row[3] for row in rows] != [row[3] for row in rust_rows]:
                    print(f"DIFF {name} frame size sequence: {[row[3] for row in rows]} != {[row[3] for row in rust_rows]}")
                    return -1, 0, measurements
                if rows != EXPECTED_EVENTS[name]:
                    print(f"DIFF {name} plaintext: decoded {rows} != expected {EXPECTED_EVENTS[name]}")
                    return -1, 0, measurements

        if not is_encrypted(cpp):
            # `change_key empty` dropped encryption: back to full byte equality
            if not compare_files(name, cpp, rust) or cpp != again:
                return -1, 0, measurements
            continue

        # 2. structure: same total size and same first-frame header
        if len(cpp) != len(rust) or len(cpp) != len(again):
            print(f"DIFF {name} size: oracle={len(cpp)} second={len(again)} rust={len(rust)}")
            return -1, 0, measurements
        if cpp[:HEADER_SIZE] != rust[:HEADER_SIZE] or cpp[:HEADER_SIZE] != again[:HEADER_SIZE]:
            print(
                f"DIFF {name} header offset=4 "
                f"oracle={cpp[4:HEADER_SIZE].hex()} rust={rust[4:HEADER_SIZE].hex()}"
            )
            return -1, 0, measurements

        # 3. randomness locality: identical up to the salt, then random
        divergence = common_prefix(cpp, again)
        measurements["first_diff"].append(divergence)
        measurements["frame0"] = frame_prefix(cpp) or 0
        if divergence < HEADER_SIZE + HEADER_FLAGS_SIZE:
            print(f"DIFF {name} randomness leaked: two oracle runs share only {divergence} bytes")
            return -1, 0, measurements
        if cpp == again:
            print(f"DIFF {name} randomness: two oracle runs are byte identical")
            return -1, 0, measurements

        # 4. Python: header layout, PBKDF2 key and HMAC key_hash from the file's salt
        if final_key is None:
            print(f"SELFTEST FAIL: {name}: an encrypted file cannot have a null final key")
            return -1, 0, measurements
        derived = check_encryption_header(name, cpp, final_key)
        if derived is None:
            return -1, 0, measurements
        if check_encryption_header(f"{name} rust", rust, final_key) is None:
            return -1, 0, measurements
        measurements["keys"].append(derived)

    return len(ENCRYPTED_CASES), total_bytes, measurements


REPLAY_RE = re.compile(r"replay id=(\d+) type=(-?\d+) flags=(\d+) datalen=(\d+) data=(\S+)")

# `reopen_key` run 1: a plaintext corpus whose live set is one rewritten event
# (id 1, 40-byte rewrite frame) and one untouched one (id 3, 36-byte addtl), so
# the regenerated file has to be exactly 128 + 76 bytes. Runs 2 and 3 open the
# same path with `--keep` and only observe it.
REOPEN_WRITE = [
    "add 7 41424344",
    "add 8 45464748",
    "addtl 9 0102",
    "rewrite 1 7 0102030405060708",
    "erase 2",
    "close",
    "reopen",
    "close",
]
REOPEN_IDLE = ["nextid", "close"]
REOPEN_LIVE = 40 + 36
REOPEN_REWRITTEN = {1}

# The `change_key` migration corpus (§4, docs/facts.md F330/F331). One small
# event set, so the live bytes are 76: a 40-byte rewrite frame (id 1, 8-byte
# payload) and a 36-byte TL-string frame (id 3, `0102` padded to 4 bytes); id 2
# is erased and gone. A regeneration therefore writes 128 + 76 = 204 bytes under
# a key, or exactly 76 as plaintext. `rewrite` lands on id 1, so after a
# regeneration the replay reports flags=1 for id 1 alone (F327's rule).
MIGRATE_WRITE = [
    "add 7 41424344",
    "add 8 45464748",
    "addtl 9 0102",
    "rewrite 1 7 0102030405060708",
    "erase 2",
    "close",
]
MIGRATE_IDLE = ["nextid", "close"]
MIGRATE_KEY = b"migration-key-B"
MIGRATE_SPEC = "raw:" + MIGRATE_KEY.hex()
MIGRATE_REWRITTEN = {1}
MIGRATE_LIVE = 40 + 36
# `Binlog::Error::WrongPassword` (Binlog.h:48): the code `Binlog::init` puts in
# the Status, and the line both probes narrate (exit code normalised to 3).
WRONG_PASSWORD_CODE = -1037284
WRONG_PASSWORD_LINE = f"init failed code={WRONG_PASSWORD_CODE} message=Wrong password"


def replay_blocks(lines: list[str]) -> list[list[str]]:
    """The `replay …` lines grouped by open: one block per init/reopen."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.startswith("replay "):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def expect_after_reindex(before: list[str], rewritten: set[int]) -> list[str]:
    """The replay block a regenerated file must print, derived from the previous one.

    `do_reindex` re-emits every live frame with the bytes it was written with, so
    a surviving `rewrite` still carries Flags::Rewrite. The regenerated file
    lists each id once, ascending, so on the next load no frame has a predecessor
    with a bigger `id * 2 + deleted`, nothing folds the flag away, and the replay
    reports flags=1 for exactly the ids the script rewrote. Measured on the
    oracle: 199 of the 200 lines of the reindex corpus change and they change in
    that field alone, so F326's "replay 恒等" holds only for the ids that were
    never rewritten; this is the exact form that replaces it.
    """
    expected = []
    for line in before:
        match = REPLAY_RE.match(line)
        if match is None:
            return []
        flags = 1 if int(match.group(1)) in rewritten else int(match.group(3))
        expected.append(
            f"replay id={match.group(1)} type={match.group(2)} flags={flags} "
            f"datalen={match.group(4)} data={match.group(5)}"
        )
    return expected


def live_frames(data: bytes) -> list[dict]:
    """The live set a plaintext file replays, folded the way the processor does.

    Third opinion for the `reopen_key` size formula, independent of both writers:
    a rewrite replaces the entry in place (first-add order is kept), an Empty
    service frame deletes it, and every other negative type is written but never
    replayed. The frame dicts keep the *stored* bytes, so a rewrite still shows
    flags=1 -- which is what the decoders print for a regenerated file.
    """
    order: list[int] = []
    live: dict[int, dict] = {}
    for row in frames(data)[0]:
        if row["type"] == -2:
            live.pop(row["id"], None)
        elif row["type"] < 0:
            continue
        else:
            if row["id"] not in live:
                order.append(row["id"])
            live[row["id"]] = row
    return [live[event_id] for event_id in order if event_id in live]


def decoder_view(tool: Path, data: bytes, name: str, env) -> tuple[int, list[str], list[tuple]]:
    """One fs-level read of `data` by `tool`: (exit, masked lines, event rows).

    The copy is per call: `binlog_dump` reindexes a file that is not encrypted
    with the key it opens with, so no decoder may be handed the live path.
    """
    copy = WORK / "read" / f"{name}.{Path(tool).stem}.binlog"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(data)
    status, lines = decoder_lines(Path(tool), copy, env)
    masked = mask_header(lines)
    return status, masked, event_rows(masked)


def reindex_enc_case(args, env) -> tuple[bool, int]:
    """storage §4 reindex under `--key raw`: same corpus, no byte comparison."""
    script = WORK / "scripts" / "reindex_enc.txt"
    script.write_text(case_text(reindex_script()))

    # Plaintext reference: the same script under DbKey::empty() ends on the same
    # live frames, so the encrypted file's size and frame rows are measured here
    # rather than restated.
    plain_out = WORK / "cpp" / "reindex_enc.plain.binlog"
    plain_rc, plain_lines = run(Path(args.cpp), script, plain_out, env)
    if plain_rc != 0:
        print(f"FAIL reindex_enc: the plaintext reference exited {plain_rc}")
        return False, 0
    plain = plain_out.read_bytes()
    plain_rows, consumed = frames(plain)
    live = sum(row["size"] for row in plain_rows)
    if consumed != len(plain) or len(plain) != live or live != REINDEX_LIVE:
        print(
            f"DIFF reindex_enc plaintext reference: size={len(plain)} consumed={consumed} "
            f"frames={len(plain_rows)} live={live} expected={REINDEX_LIVE}"
        )
        return False, 0
    spent = len(plain)

    cpp_out = WORK / "cpp" / "reindex_enc.binlog"
    again_out = WORK / "cpp" / "reindex_enc.2.binlog"
    rs_out = WORK / "rs" / "reindex_enc.binlog"
    cpp_rc, cpp_lines = run(Path(args.cpp), script, cpp_out, env, key="raw")
    again_rc, again_lines = run(Path(args.cpp), script, again_out, env, key="raw")
    rs_rc, rs_lines = run(Path(args.rs), script, rs_out, env, key="raw")
    if cpp_rc != rs_rc or cpp_rc != again_rc:
        print(f"DIFF reindex_enc exit code: oracle={cpp_rc} oracle2={again_rc} rust={rs_rc}")
        return False, spent
    if cpp_rc != 0:
        print(f"FAIL reindex_enc: both sides exited {cpp_rc}")
        return False, spent
    cpp = cpp_out.read_bytes()
    again = again_out.read_bytes()
    rust = rs_out.read_bytes()
    spent += len(cpp) + len(again) + len(rust)

    # 1. narration: no random bytes are narrated, so it matches exactly -- and it
    #    is the plaintext run's narration apart from the summary line, because
    #    the reindex collapses to the same live set under either key
    if not compare_lines("reindex_enc narration", cpp_lines, rs_lines):
        return False, spent
    if again_lines != cpp_lines:
        print("FLOOR FAIL: the oracle narration changed on the second run of reindex_enc")
        return False, spent
    if not compare_expected("reindex_enc plain-vs-enc narration", plain_lines[:-1], cpp_lines[:-1]):
        return False, spent

    # 2. size: 128-byte header + the live frame sum, identical on all three files
    if len(cpp) != REINDEX_HEADER + live:
        print(f"DIFF reindex_enc size: {len(cpp)} != header {REINDEX_HEADER} + live {live}")
        return False, spent
    if len(rust) != len(cpp) or len(again) != len(cpp):
        print(f"DIFF reindex_enc size: oracle={len(cpp)} second={len(again)} rust={len(rust)}")
        return False, spent
    if not is_encrypted(cpp) or not is_encrypted(rust):
        print("DIFF reindex_enc: the file must start with a type -3 frame")
        return False, spent

    # 3. replay: the block after the reindex is the block before it with the
    #    rewritten ids at flags=1, and the plaintext run says the same thing
    encrypted_blocks = replay_blocks(cpp_lines)
    plain_blocks = replay_blocks(plain_lines)
    if len(encrypted_blocks) != 2 or len(plain_blocks) != 2:
        print(
            f"DIFF reindex_enc replay blocks: encrypted={len(encrypted_blocks)} "
            f"plain={len(plain_blocks)} (two opens expected)"
        )
        return False, spent
    want_after = expect_after_reindex(encrypted_blocks[0], reindexed_ids())
    if not compare_expected("reindex_enc replay after reindex", want_after, encrypted_blocks[1]):
        return False, spent
    if not compare_expected("reindex_enc replay plain-vs-enc", plain_blocks[1], encrypted_blocks[1]):
        return False, spent

    # 4. randomness stays local: two oracle runs diverge inside the salt only
    divergence = common_prefix(cpp, again)
    if divergence < HEADER_SIZE + HEADER_FLAGS_SIZE:
        print(f"DIFF reindex_enc randomness leaked: two oracle runs share only {divergence} bytes")
        return False, spent
    if cpp == again:
        print("DIFF reindex_enc randomness: two oracle runs are byte identical")
        return False, spent

    # 5. two decoders read both implementations' files (the C++ binlog_dump reads
    #    the Rust file and the Rust binlog_head reads the C++ file: that is the
    #    bidirectional cross-read) and must print the plaintext frame sequence
    expected_rows = [(0, SERVICE_AES_CTR_ENCRYPTION, 0, REINDEX_HEADER - MIN_SIZE)] + [
        (row["id"], row["type"], row["flags"], len(row["data"])) for row in plain_rows
    ]
    for tool in (DUMP, HEAD):
        if not Path(tool).exists():
            print(f"MISSING {tool}")
            return False, spent
        label = Path(tool).stem
        cpp_status, cpp_view, cpp_rows = decoder_view(Path(tool), cpp, "reindex_enc.cpp", env)
        rust_status, rust_view, _ = decoder_view(Path(tool), rust, "reindex_enc.rs", env)
        if cpp_status != 0 or rust_status != 0:
            detail = rust_view[-1] if rust_view else ""
            print(f"DIFF reindex_enc {label} exit: oracle={cpp_status} rust={rust_status} last={detail[:160]!r}")
            return False, spent
        if not compare_lines(f"reindex_enc {label} cpp-vs-rust", cpp_view, rust_view):
            return False, spent
        if cpp_rows != expected_rows:
            index = next(
                (i for i in range(min(len(cpp_rows), len(expected_rows))) if cpp_rows[i] != expected_rows[i]),
                min(len(cpp_rows), len(expected_rows)),
            )
            print(
                f"DIFF reindex_enc {label} frame {index}: decoded="
                f"{cpp_rows[index] if index < len(cpp_rows) else None} expected="
                f"{expected_rows[index] if index < len(expected_rows) else None} "
                f"(rows={len(cpp_rows)} expected={len(expected_rows)})"
            )
            return False, spent
        decoded = sum(row[3] + MIN_SIZE for row in cpp_rows)
        if decoded != len(cpp):
            print(f"DIFF reindex_enc {label} structure: decoded {decoded} bytes, file has {len(cpp)}")
            return False, spent

    # 6. Python: header layout, PBKDF2 key and HMAC key_hash from the file's salt
    if check_encryption_header("reindex_enc", cpp, DEFAULT_KEY) is None:
        return False, spent
    if check_encryption_header("reindex_enc rust", rust, DEFAULT_KEY) is None:
        return False, spent
    return True, spent


def reindex_salt_case(args, env) -> tuple[bool, int]:
    """§4: the automatic reindex keeps the header salt and draws a fresh iv."""
    pre_script = WORK / "scripts" / "reindex_salt_pre.txt"
    pre_script.write_text(case_text(reindex_script(REINDEX_REWRITES - 1)))
    last_id = (REINDEX_REWRITES - 1) % REINDEX_EVENTS + 1
    go_script = WORK / "scripts" / "reindex_salt_go.txt"
    go_script.write_text(case_text([f"rewrite {last_id} 7 {hexed(REINDEX_PAYLOAD)}", "close"]))

    spent = 0
    results = {}
    for side, exe in (("oracle", args.cpp), ("rust", args.rs)):
        out = WORK / ("cpp" if side == "oracle" else "rs") / "reindex_salt.binlog"
        rc, lines = run(Path(exe), pre_script, out, env, key="raw")
        if rc != 0:
            print(f"FAIL reindex_salt {side} pre: exited {rc}")
            return False, spent
        pre = out.read_bytes()
        spent += len(pre)
        rc, go_lines = run(Path(exe), go_script, out, env, key="raw", keep=True)
        if rc != 0:
            print(f"FAIL reindex_salt {side} go: exited {rc}")
            return False, spent
        post = out.read_bytes()
        spent += len(post)
        results[side] = (lines, pre, go_lines, post)

    for phase, index in (("pre", 0), ("go", 2)):
        if not compare_lines(f"reindex_salt {phase} narration", results["oracle"][index], results["rust"][index]):
            return False, spent

    for side in ("oracle", "rust"):
        _, pre, _, post = results[side]
        if len(pre) != REINDEX_SALT_PRE_SIZE:
            print(f"DIFF reindex_salt {side} pre size: {len(pre)} != {REINDEX_SALT_PRE_SIZE}")
            return False, spent
        if len(post) != REINDEX_SALT_POST_SIZE:
            print(f"DIFF reindex_salt {side} post size: {len(post)} != {REINDEX_SALT_POST_SIZE}")
            return False, spent
        pre_salt, pre_iv = encryption_salt(pre)
        post_salt, post_iv = encryption_salt(post)
        if pre_salt is None or post_salt is None:
            print(f"DIFF reindex_salt {side}: a file does not start with a -3 header")
            return False, spent
        if check_encryption_header(f"reindex_salt {side} pre", pre, DEFAULT_KEY) is None:
            return False, spent
        if check_encryption_header(f"reindex_salt {side} post", post, DEFAULT_KEY) is None:
            return False, spent
        if pre_salt != post_salt:
            print(f"DIFF reindex_salt {side}: the reindex changed the salt")
            return False, spent
        if pre_iv == post_iv:
            print(f"DIFF reindex_salt {side}: the reindex reused the iv")
            return False, spent
    return True, spent


def reopen_key_case(args, env) -> tuple[bool, int]:
    """storage §4: a plaintext file reopened with a key, then idempotently again."""
    write_script = WORK / "scripts" / "reopen_key_write.txt"
    write_script.write_text(case_text(REOPEN_WRITE))
    idle_script = WORK / "scripts" / "reopen_key_idle.txt"
    idle_script.write_text(case_text(REOPEN_IDLE))

    sides = (("oracle", Path(args.cpp)), ("rust", Path(args.rs)))
    paths = {"oracle": WORK / "cpp" / "reopen_key.binlog", "rust": WORK / "rs" / "reopen_key.binlog"}
    files: dict[str, list[bytes]] = {}
    runs: dict[str, list[list[str]]] = {}
    spent = 0
    for label, exe in sides:
        path = paths[label]
        for leftover in (path, Path(str(path) + ".new")):
            leftover.unlink(missing_ok=True)
        rc, lines = run(exe, write_script, path, env)
        if rc != 0:
            print(f"FAIL reopen_key run1 {label}: exited {rc}")
            return False, spent
        files[label] = [path.read_bytes()]
        runs[label] = [lines]
        for index in (2, 3):
            rc, lines = run(exe, idle_script, path, env, key="raw", keep=True)
            if rc != 0:
                print(f"FAIL reopen_key run{index} {label}: exited {rc}")
                return False, spent
            files[label].append(path.read_bytes())
            runs[label].append(lines)
        spent += sum(len(data) for data in files[label])

    # 1. run 1 is plaintext: byte equality, narration equality, one replay block
    if not compare_files("reopen_key run1", files["oracle"][0], files["rust"][0]):
        return False, spent
    for index in (0, 1, 2):
        if not compare_lines(f"reopen_key run{index + 1} narration", runs["oracle"][index], runs["rust"][index]):
            return False, spent

    # 2. run 2 regenerated the file: 128-byte header + the live frame sum, which
    #    Python folds out of run 1's own bytes (40-byte rewrite + 36-byte addtl)
    live = live_frames(files["oracle"][0])
    live_bytes = sum(row["size"] for row in live)
    if live_bytes != REOPEN_LIVE or [row["id"] for row in live] != [1, 3]:
        print(f"DIFF reopen_key live set: {[(row['id'], row['size']) for row in live]} != ids [1, 3] / {REOPEN_LIVE} bytes")
        return False, spent
    for label in ("oracle", "rust"):
        if len(files[label][1]) != REINDEX_HEADER + live_bytes:
            print(
                f"DIFF reopen_key run2 size {label}: {len(files[label][1])} != "
                f"header {REINDEX_HEADER} + live {live_bytes}"
            )
            return False, spent
        if not is_encrypted(files[label][1]):
            print(f"DIFF reopen_key run2 {label}: the regenerated file must start with a type -3 frame")
            return False, spent
    if len(files["oracle"][1]) != len(files["rust"][1]):
        print(f"DIFF reopen_key run2 size: oracle={len(files['oracle'][1])} rust={len(files['rust'][1])}")
        return False, spent

    # 3. run 3 is a no-op: init finds db_key_used_ and writes nothing at all
    for label in ("oracle", "rust"):
        if files[label][2] != files[label][1]:
            print(f"DIFF reopen_key run3 {label}: reopening an encrypted file rewrote it")
            return False, spent
    if len(files["oracle"][2]) != len(files["rust"][2]):
        print(f"DIFF reopen_key run3 size: oracle={len(files['oracle'][2])} rust={len(files['rust'][2])}")
        return False, spent

    # 4. replay: run 2 replays the plaintext live set unchanged (its reindex runs
    #    after the load), run 3 replays the regenerated bytes, where the surviving
    #    rewrite reports flags=1
    blocks = {label: [replay_blocks(runs[label][index]) for index in (0, 1, 2)] for label, _ in sides}
    for label in ("oracle", "rust"):
        if any(len(block) != 1 for block in blocks[label]):
            print(f"DIFF reopen_key {label} replay blocks: {[len(block) for block in blocks[label]]} (one per run)")
            return False, spent
    before = blocks["oracle"][0][0]
    want_after = expect_after_reindex(before, REOPEN_REWRITTEN)
    if not compare_expected("reopen_key run2 replay", before, blocks["oracle"][1][0]):
        return False, spent
    if not compare_expected("reopen_key run3 replay", want_after, blocks["oracle"][2][0]):
        return False, spent
    for index in (0, 1, 2):
        if not compare_lines(f"reopen_key run{index + 1} replay cpp-vs-rust", blocks["oracle"][index][0], blocks["rust"][index][0]):
            return False, spent

    # 5. decoders read both sides' regenerated files and must see exactly the
    #    folded live set of run 1, header included
    expected_rows = [(0, SERVICE_AES_CTR_ENCRYPTION, 0, REINDEX_HEADER - MIN_SIZE)] + [
        (row["id"], row["type"], row["flags"], len(row["data"])) for row in live
    ]
    for tool in (DUMP, HEAD):
        if not Path(tool).exists():
            print(f"MISSING {tool}")
            return False, spent
        label = Path(tool).stem
        views = {}
        for side in ("oracle", "rust"):
            status, view, rows = decoder_view(Path(tool), files[side][1], f"reopen_key.{side}", env)
            if status != 0:
                detail = view[-1] if view else ""
                print(f"DIFF reopen_key {label} exit on the {side} file: {status} last={detail[:160]!r}")
                return False, spent
            views[side] = (view, rows)
        if not compare_lines(f"reopen_key {label} cpp-vs-rust", views["oracle"][0], views["rust"][0]):
            return False, spent
        if views["oracle"][1] != expected_rows:
            print(f"DIFF reopen_key {label} frames: {views['oracle'][1]} != expected {expected_rows}")
            return False, spent

    # 6. key_hash recomputed from each regenerated file's own salt
    for side in ("oracle", "rust"):
        if check_encryption_header(f"reopen_key {side}", files[side][1], DEFAULT_KEY) is None:
            return False, spent
    return True, spent


def run_steps(case: str, steps, args, env) -> tuple[dict, int]:
    """Drive one multi-run case on both sides, snapshotting the file after each run.

    `steps` is (label, --key spec, --old-key spec or None, --keep, script body).
    Both probes get the same script file and their own output path; `--keep`
    leaves the previous run's file in place, which is the only way to reach
    `Binlog::init`'s reload branches. Returns {label: {side: (rc, lines, bytes)}}
    and the bytes spent (every snapshot counted once).
    """
    exes = {"oracle": Path(args.cpp), "rust": Path(args.rs)}
    paths = {"oracle": WORK / "cpp" / f"{case}.binlog", "rust": WORK / "rs" / f"{case}.binlog"}
    results: dict[str, dict[str, tuple]] = {}
    spent = 0
    for label, key, old_key, keep, body in steps:
        script = WORK / "scripts" / f"{case}.{label}.txt"
        script.write_text(case_text(body))
        results[label] = {}
        for side, exe in exes.items():
            path = paths[side]
            if not keep:
                for leftover in (path, Path(str(path) + ".new")):
                    leftover.unlink(missing_ok=True)
            rc, lines = run(exe, script, path, env, key=key, old_key=old_key, keep=keep)
            data = path.read_bytes() if path.exists() else b""
            results[label][side] = (rc, lines, data)
            spent += len(data)
    return results, spent


def migration_enc_case(args, env) -> tuple[bool, int]:
    """§4 `change_key` A -> B: the old key is read once and the file is re-keyed."""
    steps = [
        ("write", "raw", None, False, MIGRATE_WRITE),
        ("migrate", MIGRATE_SPEC, "raw", True, MIGRATE_IDLE),
        ("reopen", MIGRATE_SPEC, None, True, MIGRATE_IDLE),
    ]
    results, spent = run_steps("migrate_enc", steps, args, env)
    for label, *_ in steps:
        for side in ("oracle", "rust"):
            rc = results[label][side][0]
            if rc != 0:
                print(f"FAIL migrate_enc {label} {side}: exited {rc}")
                return False, spent
        if not compare_lines(
            f"migrate_enc {label} narration", results[label]["oracle"][1], results[label]["rust"][1]
        ):
            return False, spent

    # 1. the migration run replays the *old* generation (decrypted with the old
    #    key), the reopen replays the regenerated one, and that must be the same
    #    block with the rewritten ids at flags=1 (F327's rule)
    before_blocks = replay_blocks(results["migrate"]["oracle"][1])
    after_blocks = replay_blocks(results["reopen"]["oracle"][1])
    if len(before_blocks) != 1 or len(after_blocks) != 1:
        print(f"DIFF migrate_enc replay blocks: {len(before_blocks)}/{len(after_blocks)} (one open each)")
        return False, spent
    want_after = expect_after_reindex(before_blocks[0], MIGRATE_REWRITTEN)
    if not compare_expected("migrate_enc reopen replay", want_after, after_blocks[0]):
        return False, spent
    rust_blocks = replay_blocks(results["reopen"]["rust"][1])
    if len(rust_blocks) != 1 or not compare_lines("migrate_enc reopen replay cpp-vs-rust", after_blocks[0], rust_blocks[0]):
        return False, spent

    # 2. size: 128-byte header + the live frames the reopen replays, on both
    #    generations and on both implementations; the summary line says so too
    live = 0
    for line in after_blocks[0]:
        match = REPLAY_RE.match(line)
        if match is None:
            print(f"DIFF migrate_enc reopen replay line: {line!r}")
            return False, spent
        live += MIN_SIZE + int(match.group(4))
    if live != MIGRATE_LIVE:
        print(f"DIFF migrate_enc live bytes: {live} != {MIGRATE_LIVE}")
        return False, spent
    expected_size = REINDEX_HEADER + live
    for label in ("migrate", "reopen"):
        for side in ("oracle", "rust"):
            data = results[label][side][2]
            if len(data) != expected_size:
                print(f"DIFF migrate_enc {label} {side} size: {len(data)} != {expected_size}")
                return False, spent
            if not is_encrypted(data):
                print(f"DIFF migrate_enc {label} {side}: the file must start with a type -3 frame")
                return False, spent
        summary = f"summary encrypted size={expected_size}"
        if results[label]["oracle"][1][-1] != summary:
            print(f"DIFF migrate_enc {label} summary: {results[label]['oracle'][1][-1]!r} != {summary!r}")
            return False, spent

    # 3. the regenerated file is keyed by B: Python derives the key and key_hash
    #    from each file's own salt, and the reopen above proves A is not needed
    for label in ("migrate", "reopen"):
        for side in ("oracle", "rust"):
            if check_encryption_header(f"migrate_enc {label} {side}", results[label][side][2], MIGRATE_KEY) is None:
                return False, spent

    # 4. bidirectional cross-read with B alone: each side's reopen file is handed
    #    to the other probe, which must narrate it exactly as the writer did
    idle_script = WORK / "scripts" / "migrate_enc.reopen.txt"
    cross_dir = WORK / "read"
    cross_dir.mkdir(parents=True, exist_ok=True)
    for writer, reader in (("oracle", "rust"), ("rust", "oracle")):
        exe = Path(args.rs if reader == "rust" else args.cpp)
        copy = cross_dir / f"migrate_enc.cross.{writer}.binlog"
        copy.write_bytes(results["reopen"][writer][2])
        rc, lines = run(exe, idle_script, copy, env, key=MIGRATE_SPEC, keep=True)
        spent += copy.stat().st_size
        if rc != 0:
            print(f"FAIL migrate_enc cross-read {writer}->{reader}: exited {rc}")
            return False, spent
        if not compare_lines(f"migrate_enc cross-read {writer}->{reader}", results["reopen"][writer][1], lines):
            return False, spent
    return True, spent


def migration_plain_case(args, env) -> tuple[bool, int]:
    """§4 `change_key` to plaintext: the migrated file is compared byte for byte."""
    steps = [
        ("write", "raw", None, False, MIGRATE_WRITE),
        ("migrate", "empty", "raw", True, MIGRATE_IDLE),
        ("reopen", "empty", None, True, MIGRATE_IDLE),
    ]
    results, spent = run_steps("migrate_plain", steps, args, env)
    for label, *_ in steps:
        for side in ("oracle", "rust"):
            rc = results[label][side][0]
            if rc != 0:
                print(f"FAIL migrate_plain {label} {side}: exited {rc}")
                return False, spent
        if not compare_lines(
            f"migrate_plain {label} narration", results[label]["oracle"][1], results[label]["rust"][1]
        ):
            return False, spent

    # 1. encrypted in, plaintext out, and the two implementations agree on every
    #    byte of the result (F330 ③)
    if not is_encrypted(results["write"]["oracle"][2]) or not is_encrypted(results["write"]["rust"][2]):
        print("DIFF migrate_plain write: the input file must start with a type -3 frame")
        return False, spent
    cpp = results["migrate"]["oracle"][2]
    rust = results["migrate"]["rust"][2]
    if is_encrypted(cpp) or is_encrypted(rust):
        print("DIFF migrate_plain migrate: the migrated file must be plaintext")
        return False, spent
    if not compare_files("migrate_plain migrate", cpp, rust):
        return False, spent

    # 2. the plaintext file is the live set only: Python walks its frames and
    #    matches them against the replay the reopen printed, frame for frame
    rows, consumed = frames(cpp)
    if consumed != len(cpp):
        print(f"DIFF migrate_plain leftover: {len(cpp) - consumed} bytes after {len(rows)} frames")
        return False, spent
    if sum(row["size"] for row in rows) != MIGRATE_LIVE:
        print(f"DIFF migrate_plain size: {len(cpp)} != live {MIGRATE_LIVE}")
        return False, spent
    before_blocks = replay_blocks(results["migrate"]["oracle"][1])
    after_blocks = replay_blocks(results["reopen"]["oracle"][1])
    if len(before_blocks) != 1 or len(after_blocks) != 1:
        print(f"DIFF migrate_plain replay blocks: {len(before_blocks)}/{len(after_blocks)} (one open each)")
        return False, spent
    after_rows = []
    for line in after_blocks[0]:
        match = REPLAY_RE.match(line)
        if match is None:
            print(f"DIFF migrate_plain reopen replay line: {line!r}")
            return False, spent
        after_rows.append((int(match.group(1)), int(match.group(2)), int(match.group(3)), int(match.group(4))))
    if [(row["id"], row["type"], row["flags"], len(row["data"])) for row in rows] != after_rows:
        print("DIFF migrate_plain frames: the file's frames are not the replay's live set")
        return False, spent

    # 3. the summary is a plaintext one over the file the reindex just wrote
    summary = (
        f"summary frames={len(rows)} size={len(cpp)} "
        f"sha256={hashlib.sha256(cpp).hexdigest()} leftover=0"
    )
    if results["migrate"]["oracle"][1][-1] != summary:
        print(f"DIFF migrate_plain summary: {results['migrate']['oracle'][1][-1]!r} != {summary!r}")
        return False, spent

    # 4. reopening the plaintext file without a key writes nothing, and the
    #    replay follows F327's rule (flags=1 exactly for the rewritten ids)
    want_after = expect_after_reindex(before_blocks[0], MIGRATE_REWRITTEN)
    if not compare_expected("migrate_plain reopen replay", want_after, after_blocks[0]):
        return False, spent
    for side in ("oracle", "rust"):
        if results["reopen"][side][2] != results["migrate"][side][2]:
            print(f"DIFF migrate_plain reopen {side}: reopening the plaintext file rewrote it")
            return False, spent
    return True, spent


def wrong_key_case(args, env) -> tuple[bool, int]:
    """§4: the new key without the old one is `Wrong password` and writes nothing."""
    steps = [
        ("write", "raw", None, False, MIGRATE_WRITE),
        ("wrong", MIGRATE_SPEC, None, True, MIGRATE_IDLE),
    ]
    results, spent = run_steps("wrong_key", steps, args, env)
    rc = results["write"]["oracle"][0]
    if rc != 0 or results["write"]["rust"][0] != 0:
        print(f"FAIL wrong_key write: exited {rc}/{results['write']['rust'][0]}")
        return False, spent
    for side in ("oracle", "rust"):
        rc, lines, data = results["wrong"][side]
        if rc != 3:
            print(f"DIFF wrong_key {side} exit: {rc} != 3")
            return False, spent
        if not compare_expected(f"wrong_key {side} narration", [WRONG_PASSWORD_LINE], lines):
            return False, spent
        if data != results["write"][side][2]:
            print(f"DIFF wrong_key {side}: the failed open rewrote the file")
            return False, spent
    if not compare_lines("wrong_key narration", results["wrong"]["oracle"][1], results["wrong"]["rust"][1]):
        return False, spent
    return True, spent


def same_key_reopen_case(args, env) -> tuple[bool, int]:
    """§4 ④: the same key sets `db_key_used_`, so init leaves the file untouched."""
    steps = [
        ("write", MIGRATE_SPEC, None, False, MIGRATE_WRITE),
        ("reopen", MIGRATE_SPEC, None, True, MIGRATE_IDLE),
    ]
    results, spent = run_steps("same_key_reopen", steps, args, env)
    for label, *_ in steps:
        for side in ("oracle", "rust"):
            rc = results[label][side][0]
            if rc != 0:
                print(f"FAIL same_key_reopen {label} {side}: exited {rc}")
                return False, spent
        if not compare_lines(
            f"same_key_reopen {label} narration", results[label]["oracle"][1], results[label]["rust"][1]
        ):
            return False, spent

    for side in ("oracle", "rust"):
        write = results["write"][side][2]
        if not is_encrypted(write):
            print(f"DIFF same_key_reopen write {side}: the file must start with a type -3 frame")
            return False, spent
        if results["reopen"][side][2] != write:
            print(f"DIFF same_key_reopen reopen {side}: reopening with the same key rewrote the file")
            return False, spent
        if check_encryption_header(f"same_key_reopen {side}", write, MIGRATE_KEY) is None:
            return False, spent
    if len(results["write"]["oracle"][2]) != len(results["write"]["rust"][2]):
        print(
            f"DIFF same_key_reopen size: oracle={len(results['write']['oracle'][2])} "
            f"rust={len(results['write']['rust'][2])}"
        )
        return False, spent

    blocks = replay_blocks(results["reopen"]["oracle"][1])
    ids = [[REPLAY_RE.match(line).group(1) for line in block] for block in blocks]
    if ids != [["1", "3"]]:
        print(f"DIFF same_key_reopen replay: {ids} != [['1', '3']]")
        return False, spent
    return True, spent


def migration_block(args, env) -> tuple[int, int]:
    """The `old_db_key` migration branch of §4, four cases."""
    cases = (
        ("migrate_enc", migration_enc_case),
        ("migrate_plain", migration_plain_case),
        ("wrong_key", wrong_key_case),
        ("same_key_reopen", same_key_reopen_case),
    )
    spent = 0
    for name, case in cases:
        ok, bytes_used = case(args, env)
        spent += bytes_used
        if not ok:
            print(f"FAIL {name}: see the DIFF above")
            return -1, 0
    return len(cases), spent


def spec4_block(args, env) -> tuple[int, int]:
    """The storage §4 items that this lane had never driven."""
    spent = 0
    for name, case in (
        ("reindex_enc", reindex_enc_case),
        ("reindex_salt", reindex_salt_case),
        ("reopen_key", reopen_key_case),
    ):
        ok, bytes_used = case(args, env)
        spent += bytes_used
        if not ok:
            print(f"FAIL {name}: see the DIFF above")
            return -1, 0
    return 3, spent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--encrypted", action="store_true", help="run only the AES-256-CTR corpus")
    args = parser.parse_args()

    for path in (args.cpp, args.rs):
        if not Path(path).exists():
            print(f"MISSING {path}")
            return 2

    text = script_text(CASES) + script_text(ENCRYPTED_CASES)
    digest = hashlib.md5(text.encode()).hexdigest()
    print(f"corpus md5={digest} lines={len(text.splitlines())}")

    for sub in ("scripts", "cpp", "rs"):
        shutil.rmtree(WORK / sub, ignore_errors=True)
        (WORK / sub).mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    started = time.time()
    cases = 0
    total_bytes = 0
    if not args.encrypted:
        plain_cases, plain_bytes = plaintext_block(args, env)
        if plain_cases < 0:
            return 1
        cases += plain_cases
        total_bytes += plain_bytes
    enc_cases, enc_bytes, measurements = encrypted_block(args, env)
    if enc_cases < 0:
        return 1
    cases += enc_cases
    total_bytes += enc_bytes
    if args.selftest and measurements["first_diff"]:
        print(
            f"SELFTEST ENC: cases={enc_cases} header={measurements['frame0']}B "
            f"first_diff={measurements['first_diff']} key[0]={measurements['keys'][0] if measurements['keys'] else '-'}"
        )

    spec_cases, spec_bytes = spec4_block(args, env)
    if spec_cases < 0:
        return 1
    cases += spec_cases
    total_bytes += spec_bytes

    migration_cases, migration_bytes = migration_block(args, env)
    if migration_cases < 0:
        return 1
    cases += migration_cases
    total_bytes += migration_bytes
    if args.selftest:
        print(f"SELFTEST MIGRATION: cases={migration_cases} bytes={migration_bytes}")

    elapsed = time.time() - started
    print(f"PASS cases={cases} bytes={total_bytes} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
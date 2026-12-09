"""Judge the `AiComposeToneExample` / `AiComposeTone` / `AiComposeTones` wires: C++ vs Rust.

    uv run python tools/ai_compose_tone_wires_diff.py
    uv run python tools/ai_compose_tone_wires_diff.py --selftest
    uv run python tools/ai_compose_tone_wires_diff.py --dump

The oracle is `tools/fixtures/ai_compose_tone_wires_probe.cpp` over
`libtdcore.a` (no `Td`, no actor). The judged face is the three `store`/`parse`
template pairs in `td/telegram/AiComposeToneExample.hpp:16-27` and
`td/telegram/AiComposeTone.hpp:16-117`:

  * `AiComposeToneExample`: a zero-bit flag word (any set bit records an error
    at 4 and parsing continues) and two `FormattedText` values -- the TL string,
    the `vector<MessageEntity>` count and the elements, with
    `remove_empty_entities` on parse only. `is_empty()` ANDs two
    `FormattedText::is_empty()`, which is only `text.empty()`, so entities on an
    empty text do not count; the default object is 20 bytes.
  * `AiComposeTone`: an eight-bit flag word -- bit0 `is_creator_` as-is, bits
    1..7 derived from `custom_emoji_id`/`id`/`access_hash`/`install_count`/
    `author_user_id` being non-zero, the prompt non-empty and the example
    non-empty -- then the raw `int32` of the private `Type` enum, the slug, the
    optional int64 emoji, the title, and the optional int64 id/access hash,
    int32 install count, int64 author id (`UserId::parse` takes the 8-byte
    branch), prompt and example. The default object is 16 bytes; `store`
    recomputes the derived bits, so a non-canonical parsed bit is dropped on
    restore. Unknown bits above bit 7 record an error at 4 and parsing
    continues on zeros.
  * `AiComposeTones`: the same zero-bit flag word, the `vector<AiComposeTone>`
    (an int32 count written even when empty, the guard compares it with the
    remaining byte count) and the trailing int64 `hash_`. The default container
    is 16 bytes.

Criteria:

  (a) narration line by line over one fixed case: eight `e` shapes, seven `ep`
      wires, seven `t` shapes, thirteen `tp` wires, five `ts` shapes and ten
      `tps` wires;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: none of the three templates has a `CHECK`/`UNREACHABLE`
      path;
  (d) `--selftest`: hand-pinned cells plus seven derived predictions over every
      row -- each `e`/`t`/`ts` byte string equals the Python-built wire, `ok` iff
      `errpos == -1` with nothing left over, every `ep`/`tp` restore equals the
      store model of its printed fields, every `tps` restore equals the
      container model of its printed tones and hash, `ep`'s `empty` is the AND
      of the two printed texts, and the default example/tone/container are
      exactly 20/16/16 zero bytes.

Unmeasured (printed below): the `telegram_api`/`td_api` constructors, the object
getters and `operator==` -- covered by the `ai_compose_tone` and
`ai_compose_tone_example` object lanes; the `Td`-taking `AiComposeTones`
constructor and its object getters need a live `Td`.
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
DEFAULT_CPP = "C:/projects/td/.td-probe/ai_compose_tone_wires_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/ai_compose_tone_wires_probe.exe"
WORK = REPO / "work" / "ai_compose_tone_wires"


def le32(value: int) -> bytes:
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def le64(value: int) -> bytes:
    return (value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")


def hexs(data: bytes) -> str:
    return data.hex() if data else "-"


def tl_string(data: bytes) -> bytes:
    size = len(data)
    if size < 254:
        prefix = bytes([size])
        stored = 1 + size
    elif size < (1 << 24):
        prefix = bytes([254, size & 255, (size >> 8) & 255, (size >> 16) & 255])
        stored = 4 + size
    else:
        assert size < (1 << 32)
        prefix = bytes([255]) + size.to_bytes(4, "little") + b"\x00\x00\x00"
        stored = 8 + size
    return prefix + data + b"\x00" * (-stored % 4)


def entity_wire(entity) -> bytes:
    type_, offset, length = entity[:3]
    data = le32(type_) + le32(offset) + le32(length)
    if type_ in (9, 10):
        data += tl_string(entity[3])
    elif type_ in (11, 20):
        data += le64(entity[3])
    elif type_ == 18:
        data += le32(entity[3])
    elif type_ == 22:
        data += le32(entity[3]) + le32(entity[4])
    return data


def formatted_text_wire(value) -> bytes:
    text, entities = value
    return tl_string(text) + le32(len(entities)) + b"".join(entity_wire(entity) for entity in entities)


def example_wire(value) -> bytes:
    from_text, to_text = value
    return le32(0) + formatted_text_wire(from_text) + formatted_text_wire(to_text)


def example_is_empty(value) -> bool:
    return not value[0][0] and not value[1][0]


def tone_wire(tone) -> bytes:
    has_custom_emoji = tone["emoji"] != 0
    has_id = tone["id"] != 0
    has_access = tone["access"] != 0
    has_installs = tone["inst"] != 0
    has_author = tone["author"] != 0
    has_prompt = bool(tone["prompt"])
    has_example = not example_is_empty(tone["example"])
    flags = (
        (tone["creator"] & 1)
        | (int(has_custom_emoji) << 1)
        | (int(has_id) << 2)
        | (int(has_access) << 3)
        | (int(has_installs) << 4)
        | (int(has_author) << 5)
        | (int(has_prompt) << 6)
        | (int(has_example) << 7)
    )
    data = le32(flags) + le32(tone["type"]) + tl_string(tone["slug"])
    if has_custom_emoji:
        data += le64(tone["emoji"])
    data += tl_string(tone["title"])
    if has_id:
        data += le64(tone["id"])
    if has_access:
        data += le64(tone["access"])
    if has_installs:
        data += le32(tone["inst"])
    if has_author:
        data += le64(tone["author"])
    if has_prompt:
        data += tl_string(tone["prompt"])
    if has_example:
        data += example_wire(tone["example"])
    return data


def tones_wire(tones: list, hash_: int) -> bytes:
    return le32(0) + le32(len(tones)) + b"".join(tone_wire(tone) for tone in tones) + le64(hash_)


def entity_token(entity) -> str:
    type_, offset, length = entity[:3]
    out = f"{type_}:{offset}:{length}"
    if type_ in (9, 10):
        out += ":" + hexs(entity[3])
    elif type_ in (11, 20):
        out += f":{entity[3]}"
    elif type_ == 18:
        out += f":{entity[3]}"
    elif type_ == 22:
        out += f":{entity[3]}:{entity[4]}"
    return out


def formatted_text_token(value) -> str:
    text, entities = value
    ents = "-" if not entities else ",".join(entity_token(entity) for entity in entities)
    return f"{hexs(text)}|{ents}"


def name_token(data: bytes) -> str:
    # `script_tokens::parse_name`: `-` empty, `hex-<bytes>`, or plain text.
    return "-" if not data else "hex-" + data.hex()


def tone_fields(tone) -> list[str]:
    return [
        str(tone["type"]),
        name_token(tone["slug"]),
        str(tone["emoji"]),
        name_token(tone["title"]),
        str(tone["creator"]),
        str(tone["id"]),
        str(tone["access"]),
        str(tone["inst"]),
        str(tone["author"]),
        name_token(tone["prompt"]),
        formatted_text_token(tone["example"][0]),
        formatted_text_token(tone["example"][1]),
    ]


def tone_spec(tone) -> str:
    return "/".join(tone_fields(tone))


def make_tone(**overrides):
    tone = {
        "type": 0,
        "slug": b"",
        "emoji": 0,
        "title": b"",
        "creator": 0,
        "id": 0,
        "access": 0,
        "inst": 0,
        "author": 0,
        "prompt": b"",
        "example": ((b"", []), (b"", [])),
    }
    tone.update(overrides)
    return tone


EMPTY_TEXT = (b"", [])

DEFAULT_TONE = make_tone()
ALL_FIELDS_TONE = make_tone(
    type=1, slug=b"s", emoji=77, title=b"t", creator=1, id=5, access=6, inst=7, author=8, prompt=b"p",
    example=((b"hi", []), (b"yo", [])),
)
EXAMPLE_TONE = make_tone(type=2, slug=b"style-a", example=((b"hi", []), (b"yo", [])))
NEGATIVE_TONE = make_tone(type=-1, emoji=-1, id=-1, access=-2, inst=-3, author=-4, prompt=b"x")
CREATOR_TONE = make_tone(creator=1)
ID_TONE = make_tone(type=7, id=1 << 40, access=-(1 << 63))

E_SPECS = [
    ((b"", []), (b"", [])),
    ((b"hi", []), (b"", [])),
    ((b"a", [(5, 0, 2)]), (b"b", [])),
    ((b"", [(20, 0, 1, 0)]), (b"", [])),
    ((b"a", [(9, 0, 2, b"zz")]), (b"", [])),
    ((b"a", [(22, 0, 1, 5, 24)]), (b"b", [])),
    ((b"\x00\xff", []), (b"\r", [])),
    ((b"long" * 80, []), (b"", [])),
]

T_SPECS = [DEFAULT_TONE, ALL_FIELDS_TONE, EXAMPLE_TONE, NEGATIVE_TONE, CREATOR_TONE, ID_TONE]

TS_SPECS = [
    [],
    [DEFAULT_TONE],
    [ALL_FIELDS_TONE],
    [DEFAULT_TONE, EXAMPLE_TONE],
    [NEGATIVE_TONE],
]

FULL_EXAMPLE = example_wire(((b"a", [(5, 0, 1)]), (b"b", [])))

EP_WIRES = [
    b"",
    b"\x00" * 20,
    le32(0),
    le32(1) + b"\x00" * 16,
    example_wire(((b"a", [(20, 0, 1, 0)]), (b"", []))),
    FULL_EXAMPLE[:-1],
    le32(3) + FULL_EXAMPLE,
]

TP_WIRES = [
    b"",
    b"\x00" * 16,
    le32(0),
    b"\x00" * 8,
    b"\x00" * 12,
    le32(4) + le32(0) + tl_string(b"") + tl_string(b"") + le64(0),
    le32(0x100),
    le32(4) + le32(0) + tl_string(b"") + tl_string(b""),
    le32(0x40) + le32(0) + tl_string(b"") + tl_string(b""),
    le32(0x20) + le32(0) + tl_string(b"") + tl_string(b"") + le32(0),
    tone_wire(ALL_FIELDS_TONE),
    tone_wire(ID_TONE),
    le32(0x101) + le32(0) + tl_string(b"") + tl_string(b""),
]

TPS_WIRES = [
    b"",
    b"\x00" * 16,
    le32(0),
    le32(1) + b"\x00" * 12,
    le32(0) + le32(1),
    le32(0) + le32(2) + tone_wire(DEFAULT_TONE),
    le32(0) + le32(0xFFFFFFFF),
    le32(0) + le32(1) + tone_wire(ALL_FIELDS_TONE) + b"\x00",
    le32(0) + le32(0) + le64(-5),
    le32(0) + le32(1) + tone_wire(EXAMPLE_TONE),
]


def case_body() -> list[str]:
    lines = ["# e"]
    for from_text, to_text in E_SPECS:
        lines.append(f"e {formatted_text_token(from_text)} {formatted_text_token(to_text)}")
    lines.append("# ep")
    lines.extend(f"ep {hexs(data)}" for data in EP_WIRES)
    lines.append("# t")
    lines.extend("t " + " ".join(tone_fields(tone)) for tone in T_SPECS)
    lines.append("# tp")
    lines.extend(f"tp {hexs(data)}" for data in TP_WIRES)
    lines.append("# ts")
    lines.extend("ts " + ("-" if not tones else ";".join(tone_spec(tone) for tone in tones)) for tones in TS_SPECS)
    lines.append("# tps")
    lines.extend(f"tps {hexs(data)}" for data in TPS_WIRES)
    return lines


CASES = [("wire", case_body())]

CHECK_CASES = []

SELFTEST_CELLS = [
    ("wire", 0, "e len=20 bytes=" + "00" * 20),
    (
        "wire",
        len(E_SPECS) + len(EP_WIRES),
        "t len=16 bytes=" + "00" * 16,
    ),
    (
        "wire",
        len(E_SPECS) + len(EP_WIRES) + len(T_SPECS) + len(TP_WIRES),
        "ts len=16 bytes=" + "00" * 16,
    ),
    (
        "wire",
        len(E_SPECS) + len(EP_WIRES) + 1,
        "t len=76 bytes=ff00000001000000017300004d0000000000000001740000050000000000000006000000000000000700000008000000000000000170000000000000026869000000000002796f0000000000",
    ),
    (
        "wire",
        len(E_SPECS) + len(EP_WIRES) + len(T_SPECS) + 5,
        "tp ok=1 errpos=-1 left=0 type=0 slug=- emoji=0 title=- creator=0 id=0 access=0 inst=0 author=0 prompt=- "
        "ftext=- fents=- ttext=- tents=- restore=" + "00" * 16,
    ),
    (
        "wire",
        len(E_SPECS) + len(EP_WIRES) + len(T_SPECS) + len(TP_WIRES) + len(TS_SPECS) + 4,
        "tps ok=0 errpos=8 left=0 n=0 hash=0 tones=- restore=" + "00" * 16,
    ),
]

EXPECTED_ROWS = {
    "wire": len(E_SPECS) + len(EP_WIRES) + len(T_SPECS) + len(TP_WIRES) + len(TS_SPECS) + len(TPS_WIRES)
}

DERIVED_CELLS = 7

UNMEASURED = [
    "object face: the telegram_api/td_api constructors, the object getters and operator== live in the "
    "ai_compose_tone / ai_compose_tone_example lanes; the Td-taking AiComposeTones constructor needs a live Td",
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


def parse_text(token: str) -> bytes:
    return b"" if token == "-" else bytes.fromhex(token)


def parse_entity(token: str):
    parts = token.split(":")
    type_ = int(parts[0])
    offset = int(parts[1])
    length = int(parts[2])
    if type_ in (9, 10):
        return (type_, offset, length, parse_text(parts[3]))
    if type_ in (11, 20, 18):
        return (type_, offset, length, int(parts[3]))
    if type_ == 22:
        return (type_, offset, length, int(parts[3]), int(parts[4]))
    return (type_, offset, length)


def parse_entities(token: str) -> list:
    return [] if token == "-" else [parse_entity(part) for part in token.split(",")]


def parse_formatted_text(token: str):
    text, ents = token.split("|")
    return (parse_text(text), parse_entities(ents))


def parse_tone_fields(fields: list[str]) -> dict:
    return {
        "type": int(fields[0]),
        "slug": parse_text(fields[1]),
        "emoji": int(fields[2]),
        "title": parse_text(fields[3]),
        "creator": int(fields[4]),
        "id": int(fields[5]),
        "access": int(fields[6]),
        "inst": int(fields[7]),
        "author": int(fields[8]),
        "prompt": parse_text(fields[9]),
        "example": (parse_formatted_text(fields[10]), parse_formatted_text(fields[11])),
    }


def tone_from_print(row: str) -> dict:
    return {
        "type": int(field(row, "type")),
        "slug": parse_text(field(row, "slug")),
        "emoji": int(field(row, "emoji")),
        "title": parse_text(field(row, "title")),
        "creator": int(field(row, "creator")),
        "id": int(field(row, "id")),
        "access": int(field(row, "access")),
        "inst": int(field(row, "inst")),
        "author": int(field(row, "author")),
        "prompt": parse_text(field(row, "prompt")),
        "example": (
            (parse_text(field(row, "ftext")), parse_entities(field(row, "fents"))),
            (parse_text(field(row, "ttext")), parse_entities(field(row, "tents"))),
        ),
    }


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

    # Prediction 1: every `e` row equals the Python-built example wire.
    for index, spec in enumerate(E_SPECS):
        expected = hexs(example_wire(spec))
        if field(rows[index], "bytes") != expected:
            print(f"CHECK FAIL wire[{index}]: e bytes disagree with the model {rows[index]!r} != {expected!r}")
            ok = False

    # Prediction 2: every `t` row equals the Python-built tone wire.
    t_base = len(E_SPECS) + len(EP_WIRES)
    for index, tone in enumerate(T_SPECS):
        expected = hexs(tone_wire(tone))
        if field(rows[t_base + index], "bytes") != expected:
            print(f"CHECK FAIL wire[{t_base + index}]: t bytes disagree with the model {rows[t_base + index]!r} != {expected!r}")
            ok = False

    # Prediction 3: every `ts` row equals the Python-built container wire.
    ts_base = t_base + len(T_SPECS) + len(TP_WIRES)
    for index, tones in enumerate(TS_SPECS):
        # The store command carries no hash; the probe leaves it 0.
        expected = hexs(tones_wire(tones, 0))
        if field(rows[ts_base + index], "bytes") != expected:
            print(f"CHECK FAIL wire[{ts_base + index}]: ts bytes disagree with the model {rows[ts_base + index]!r} != {expected!r}")
            ok = False

    # Prediction 4: `ok` is exactly `errpos == -1` with nothing left over.
    for index, row in enumerate(rows):
        if row.startswith(("ep ", "tp ", "tps ")):
            if (field(row, "errpos") == "-1") != (field(row, "ok") == "1"):
                print(f"CHECK FAIL wire[{index}]: errpos disagrees with ok {row!r}")
                ok = False
            if field(row, "left") != "0":
                print(f"CHECK FAIL wire[{index}]: fetch_end left bytes behind {row!r}")
                ok = False

    # Prediction 5: every `ep` restore equals the model of its printed fields,
    # and `empty` is the AND of the two printed texts.
    ep_base = len(E_SPECS)
    for index, row in enumerate(rows[ep_base : ep_base + len(EP_WIRES)]):
        value = (
            (parse_text(field(row, "ftext")), parse_entities(field(row, "fents"))),
            (parse_text(field(row, "ttext")), parse_entities(field(row, "tents"))),
        )
        expected = hexs(example_wire(value))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{ep_base + index}]: ep restore disagrees with the model {row!r} != {expected!r}")
            ok = False
        if field(row, "empty") != str(int(example_is_empty(value))):
            print(f"CHECK FAIL wire[{ep_base + index}]: empty disagrees with the printed texts {row!r}")
            ok = False

    # Prediction 6: every `tp` restore equals the store model of its fields.
    tp_base = t_base + len(T_SPECS)
    for index, row in enumerate(rows[tp_base : tp_base + len(TP_WIRES)]):
        expected = hexs(tone_wire(tone_from_print(row)))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{tp_base + index}]: tp restore disagrees with the model {row!r} != {expected!r}")
            ok = False

    # Prediction 7: every `tps` restore equals the container model of the
    # printed tones and hash (the printed tone list joins twelve fields with '/'
    # and the tones with ';').
    tps_base = ts_base + len(TS_SPECS)
    for index, row in enumerate(rows[tps_base : tps_base + len(TPS_WIRES)]):
        tokens = field(row, "tones")
        tones = [] if tokens == "-" else [parse_tone_fields(part.split("/")) for part in tokens.split(";")]
        expected = hexs(tones_wire(tones, int(field(row, "hash"))))
        if field(row, "restore") != expected:
            print(f"CHECK FAIL wire[{tps_base + index}]: tps restore disagrees with the model {row!r} != {expected!r}")
            ok = False
        if field(row, "n") != str(len(tones)):
            print(f"CHECK FAIL wire[{tps_base + index}]: n disagrees with the printed tones {row!r}")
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

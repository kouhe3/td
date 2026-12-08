"""Judge `td/telegram/AiComposeTone.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/ai_compose_tone_diff.py
    uv run python tools/ai_compose_tone_diff.py --selftest
    uv run python tools/ai_compose_tone_diff.py --fuzz --seeds 7,99,2026 --rows 2000

The oracle is `tools/fixtures/ai_compose_tone_probe.cpp` over `libtdcore.a` (no
`Td`, no actor, no clock). The face is `td::AiComposeTone` plus the two empty
container getters of `td::AiComposeTones`:

  1. the constructor switches on the dynamic id: `aiComposeTone` ->
     `Type::Custom` and all eleven server fields, `aiComposeToneDefault` ->
     `Type::Default` and only `tone_`/`emoji_id_`/`title_`; a nullptr is
     `CHECK(tone_ptr != nullptr)` (`AiComposeTone.cpp:20`);
  2. the two clamps at the end of the constructor: `UserId::is_valid()` is
     `0 < id <= 2^40 - 1` (`UserId.h:36`), so `-1`, `2^40`, `2^62` and
     `INT64_MIN` are cleared while `2^30` and `2^31` are kept -- `2^31` is a
     legal user id; `CustomEmojiId::is_valid()` is only `id != 0`
     (`CustomEmojiId.h:28`), so its clamp is dead code and `-1`, `2^47` are
     kept;
  3. `has_name(name)` is `name == slug_` (`AiComposeTone.h:47`) -- the title
     never enters it -- and `has_id(id)` is `type_ == Custom && id_ == id`
     (`:51`), so a Default tone answers false for every id, its own 0 included;
  4. `get_input_ai_compose_tone()` is `inputAiComposeToneDefault(slug_)` for
     Default and `inputAiComposeToneID(id_, access_hash_)` for Custom
     (`AiComposeTone.cpp:65-75`): a custom tone's slug, title, prompt,
     installs, author and example are dropped, and an empty custom slug still
     sends the ID;
  5. `operator==` compares all eleven members **including** `type_`
     (`AiComposeTone.cpp:81-88`), so the `eqm` pair -- one Custom and one Default
     agreeing on every other field -- is unequal. This is the positive cell for
     `type_` participating (`--selftest` pins it; the pre-registered "`==`
     ignores `type_`" was wrong);
  6. `AiComposeTones::get_input_ai_compose_tone(name)` over an empty container
     is the name rule alone (`AiComposeTone.cpp:104-118`): empty -> nullptr,
     every character a base64url character (`A-Za-z0-9-_`, `base64.cpp:20`,
     no length and no padding constraint) -> `inputAiComposeToneSlug(name)`,
     anything else -> 400 "Style not found";
  7. `get_tone_name(id)` over an empty container is always empty, and
     `AiComposeTones() == AiComposeTones()` is `hash_ == hash_ && tones_ ==
     tones_` -> true with hash 0.

Criteria:

  (a) narration line by line: `tone …`, `eq=… ne=…`, `ti …`, `tn …`,
      `teq=… hash=…` for the corpus below -- constructor field pass-through for
      both arms, the two clamp families through `eqc`, the eleven-member
      `operator==` (each member changed once, plus the `eqm` type_-only pair),
      `has_name`/`has_id` shapes, the base64url name rule (including `+`, `/`,
      `=`, space, `é`, NUL and 253/254/260-byte names) and the id lookups;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) one abort pair: `--check null` builds an `AiComposeTone` from a null
      `object_ptr`, the constructor's `CHECK`; both sides must refuse, compared
      by exit status and pre-abort stdout only;
  (d) `--selftest`: hand-computed cells pinning the empty tone, both input
      forms with their constructor ids, the clamp results (`-1` cleared,
      `2^31` kept, emoji `-1` kept), the `eqm` type_ cell, an entity-only
      difference, the three `ti` arms and the long-name arm, plus derived
      predictions (every `tone` row's `ctor` is one of the two input ids and
      matches its `in=` prefix; every `eq=` row has `eq + ne == 1`);
  (e) `--fuzz [--seeds a,b,...] [--rows N]`: the deterministic random corpus in
      place of the fixed cases; each seed builds one `--rows`-line script from
      `random.Random(seed)` through `rng.random()` alone, and
      `tools/fuzz_corpus.run_differential` runs the oracle twice (A/A floor)
      and Rust once; the answers must agree line by line.

Not covered, and why (each needs a live `Td` or a private accessor):

  * `get_text_composition_style_object(Td *)` -- dereferences
    `td->user_manager_` for the author id;
  * `AiComposeTones(Td *, aicompose_tones &&)` and
    `get_update_text_composition_styles_object(Td *)` -- the constructor calls
    `user_manager_->on_get_users`, the update getter calls
    `get_user_id_object`; both construct through `G()`/`Td`, so without a live
    `Td` every row would abort at `LOG_CHECK` rather than measure the face;
  * `add_dependencies(Dependencies &)` -- `Dependencies::user_ids` has no public
    accessor, so the only observable would be an internal field;
  * `store`/`parse` (templates reached only through the binlog).

The `english_example_` half is judged by the sibling lane
`ai_compose_tone_example_diff.py`; here it exists only to make `==` observable.
Entity-bearing rows keep the text valid UTF-8, free of control characters and
of leading/trailing spaces or newlines, with entities already in
`sort_entities` order -- the shape in which `fix_entities` is a no-op, which is
the part this side mirrors. A row outside that shape would surface as an
`eq`/`ne` mismatch against the oracle, never be papered over. `LOG(ERROR)`'s
stderr text (the clamp notices) is not part of the criteria.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fuzz_corpus

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
DEFAULT_CPP = "C:/projects/td/.td-probe/ai_compose_tone_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/ai_compose_tone_probe.exe"
WORK = REPO / "work" / "ai_compose_tone"

INPUT_DEFAULT_ID = 535407039  # telegram_api::inputAiComposeToneDefault::ID
INPUT_ID_ID = 125026432  # telegram_api::inputAiComposeToneID::ID

MAX_USER_ID = (1 << 40) - 1


def custom(author, emoji, slug, title, creator, tone_id, access_hash, installs, prompt, source, fents, result, tents):
    """The thirteen-field `custom` spec, in the oracle's order."""
    return " ".join(
        str(value)
        for value in (author, emoji, slug, title, creator, tone_id, access_hash, installs, prompt, source, fents,
                      result, tents))


BASE = custom(11, 5368324170671202286, "slug1", "Title1", 1, 123, 456, 7, "prompt1", "text1", "-", "text2", "-")


def changed(**fields):
    """`BASE` with the named field of `custom` replaced."""
    values = dict(
        author=11, emoji=5368324170671202286, slug="slug1", title="Title1", creator=1, tone_id=123, access_hash=456,
        installs=7, prompt="prompt1", source="text1", fents="-", result="text2", tents="-")
    values.update(fields)
    return custom(*values.values())


CASES = [
    ("constructors", [
        "empty",
        "def hello 5368324170671202286 Hello",
        "def - 0 -",
        "def hex-68656c6c6f 0 hello",
        "custom %s" % custom(11, 5368324170671202286, "slug1", "Title1", 1, 123, 456, 7, "prompt1", "text1",
                             "bold:0:2", "text2", "italic:0:3"),
        "custom %s" % custom(0, 0, "-", "T", 0, 0, 0, 0, "-", "-", "-", "-", "-"),
    ]),
    # The author clamp: `-1`, `2^40`, `2^62` and INT64_MIN are cleared (equal to
    # 0), `2^30`, `2^31` and `2^40 - 1` are kept. The emoji clamp is dead: only
    # 0 is the default, so `-1` and `2^47` survive.
    ("clamps", [
        "eqc %s %s" % (BASE, BASE),
        "eqc %s %s" % (changed(author=-1), changed(author=0)),
        "eqc %s %s" % (changed(author=1 << 31), changed(author=0)),
        "eqc %s %s" % (changed(author=1 << 40), changed(author=0)),
        "eqc %s %s" % (changed(author=1 << 62), changed(author=0)),
        "eqc %s %s" % (changed(author=-9223372036854775808), changed(author=0)),
        "eqc %s %s" % (changed(author=MAX_USER_ID), changed(author=0)),
        "eqc %s %s" % (changed(emoji=-1), changed(emoji=0)),
        "eqc %s %s" % (changed(emoji=1 << 47), changed(emoji=0)),
    ]),
    # Eleven members, one change each; `fents`/`tents` move an entity length so
    # the entity *contents* are what differs, not the count.
    ("fields", [
        "eqc %s %s" % (BASE, BASE),
        "eqc %s %s" % (changed(author=12), BASE),
        "eqc %s %s" % (changed(emoji=5), BASE),
        "eqc %s %s" % (changed(slug="slug2"), BASE),
        "eqc %s %s" % (changed(title="Title2"), BASE),
        "eqc %s %s" % (changed(creator=0), BASE),
        "eqc %s %s" % (changed(tone_id=124), BASE),
        "eqc %s %s" % (changed(access_hash=457), BASE),
        "eqc %s %s" % (changed(installs=8), BASE),
        "eqc %s %s" % (changed(prompt="prompt2"), BASE),
        "eqc %s %s" % (changed(source="text1b"), BASE),
        "eqc %s %s" % (changed(fents="bold:0:3"), changed(fents="bold:0:2")),
        "eqc %s %s" % (changed(result="text2b"), BASE),
        "eqc %s %s" % (changed(tents="italic:0:1"), changed(tents="italic:0:3")),
    ]),
    # `eqm`: a Custom against the Default built from the same slug/emoji/title.
    # Row 0 leaves every other member at its Default value, so `type_` is the
    # only difference -- `eq=0 ne=1` is the cell saying `==` compares `type_`.
    ("eqm", [
        "eqm %s" % custom(0, 0, "slug1", "Title1", 0, 0, 0, 0, "-", "-", "-", "-", "-"),
        "eqm %s" % custom(0, 0, "slug1", "Title1", 1, 0, 0, 0, "-", "-", "-", "-", "-"),
        "eqm %s" % custom(0, 5, "slug1", "Title1", 0, 0, 0, 0, "-", "-", "-", "-", "-"),
    ]),
    ("eqd", [
        "eqd abc 0 abc abc 0 abc",
        "eqd abc 0 abc abd 0 abc",
        "eqd abc 0 abc abc 5 abc",
    ]),
    ("names_ids", [
        "def abc 0 abcd",
        "def abc 0 abc",
        "def - 0 -",
        "custom %s" % custom(0, 0, "-", "T", 0, 0, 0, 0, "-", "-", "-", "-", "-"),
        "custom %s" % custom(0, 0, "abc", "T", 0, -1, 0, 0, "-", "-", "-", "-", "-"),
        "def hex-616263 0 ABC",
    ]),
    ("tones_input", [
        "tones_input -",
        "tones_input abcDEF012-_",
        "tones_input 0",
        "tones_input hex-2d",
        "tones_input hex-2b",
        "tones_input hex-2f",
        "tones_input hex-3d",
        "tones_input hex-20",
        "tones_input hex-c3a9",
        "tones_input hex-00",
        "tones_input %s" % ("a" * 253),
        "tones_input %s" % ("a" * 254),
        "tones_input %s" % ("a" * 260),
        "tones_input tele_gram-0",
    ]),
    ("tones_name", [
        "tones_name 0",
        "tones_name 1",
        "tones_name -1",
        "tones_name -9223372036854775808",
        "tones_name 9223372036854775807",
    ]),
    ("tones_eq", [
        "tones_eq",
    ]),
]

CHECK_CASES = ["null"]

# Hand-computed cells: (case, 0-based line index, expected text). Derived from
# the C++ source and the generated constructor ids, not from an oracle run.
LONG_NAME = "a" * 253
SELFTEST_CELLS = [
    # `empty` is Default + empty slug: `has_name("")` and `has_name(title_="")`
    # are both true, `has_id` is false for a Default.
    ("constructors", 0, "tone default slug=- name_slug=1 name_title=1 has_own=0 has_plus=0 name=- "
                        "in=default:- ctor=1fe9a9bf"),
    ("constructors", 1, "tone default slug=68656c6c6f name_slug=1 name_title=0 has_own=0 has_plus=0 "
                        "name=68656c6c6f in=default:68656c6c6f ctor=1fe9a9bf"),
    ("constructors", 4, "tone custom slug=736c756731 name_slug=1 name_title=0 has_own=1 has_plus=0 "
                        "name=736c756731 in=id:123:456 ctor=0773c080"),
    # An empty custom slug still sends the ID pair.
    ("constructors", 5, "tone custom slug=- name_slug=1 name_title=0 has_own=1 has_plus=0 name=- "
                        "in=id:0:0 ctor=0773c080"),
    # -1 is not a user id -> cleared -> equal to the 0 row.
    ("clamps", 1, "eq=1 ne=0"),
    # 2^31 IS a legal user id (0 < id <= 2^40 - 1) -> kept -> unequal.
    ("clamps", 2, "eq=0 ne=1"),
    # 2^40 is past MAX_USER_ID -> cleared.
    ("clamps", 3, "eq=1 ne=0"),
    # CustomEmojiId::is_valid is `id != 0`: -1 has no range check -> kept.
    ("clamps", 7, "eq=0 ne=1"),
    # An entity length alone makes two otherwise equal tones unequal.
    ("fields", 11, "eq=0 ne=1"),
    # Only `type_` differs -> `==` compares it.
    ("eqm", 0, "eq=0 ne=1"),
    # has_name compares slug_ only; has_id needs Custom.
    ("names_ids", 1, "tone default slug=616263 name_slug=1 name_title=1 has_own=0 has_plus=0 name=616263 "
                     "in=default:616263 ctor=1fe9a9bf"),
    ("names_ids", 3, "tone custom slug=- name_slug=1 name_title=0 has_own=1 has_plus=0 name=- in=id:0:0 "
                     "ctor=0773c080"),
    # The three `ti` arms.
    ("tones_input", 0, "ti null"),
    ("tones_input", 1, "ti slug=6162634445463031322d5f ctor=1fa01357"),
    ("tones_input", 4, "ti error code=400 msg=Style not found"),
    ("tones_input", 10, "ti slug=%s ctor=1fa01357" % ("61" * 253)),
    ("tones_name", 0, "tn -"),
    ("tones_name", 3, "tn -"),
    ("tones_eq", 0, "teq=1 hash=0"),
]

DERIVED_CELLS = 2


def script_text(lines) -> str:
    return "\n".join(lines) + "\n"


def disable_error_dialogs() -> None:
    """Abort cases must die at once: a WerFault dialog keeps the exe locked."""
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

    # Derived: each `tone` row's ctor matches its `in=` prefix and is one of the
    # two ids `AiComposeTone::get_input_ai_compose_tone` can return.
    for name, _ in CASES:
        for index, line in enumerate(cpp_lines.get(name, [])):
            if not line.startswith("tone "):
                continue
            ctor = field(line, "ctor")
            in_text = field(line, "in")
            if in_text.startswith("default:"):
                expected = INPUT_DEFAULT_ID
            elif in_text.startswith("id:"):
                expected = INPUT_ID_ID
            else:
                expected = None
            if expected is None or int(ctor, 16) != expected:
                print(f"CHECK FAIL {name}[{index}]: in= and ctor= disagree in {line!r}")
                ok = False
            elif line.split(" ")[1] == "default" and expected != INPUT_DEFAULT_ID:
                print(f"CHECK FAIL {name}[{index}]: a default tone sent the custom input {line!r}")
                ok = False
            elif line.split(" ")[1] == "custom" and expected != INPUT_ID_ID:
                print(f"CHECK FAIL {name}[{index}]: a custom tone sent the default input {line!r}")
                ok = False

    # Derived: `eq` and `ne` are complementary on every equality row.
    for name, _ in CASES:
        for index, line in enumerate(cpp_lines.get(name, [])):
            if not line.startswith("eq="):
                continue
            if int(field(line, "eq")) + int(field(line, "ne")) != 1:
                print(f"CHECK FAIL {name}[{index}]: eq/ne are not complementary in {line!r}")
                ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


# The fuzz name alphabet: base64url characters hit the slug arm, anything else
# the 400 arm.
FUZZ_BASE64URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
FUZZ_LETTERS = "abcXYZ019"
FUZZ_ARBITRARY = (
    b"\x00",
    b"\x01",
    b"\x09",
    b"\x0a",
    b" ",
    b"\r",
    b"\xe2\x80\xa8",  # U+2028, deleted
    b"\xe2\x80\x8b",  # U+200B, stripped by is_empty_string
    b"\xc2\xa0",  # NBSP
    b"\xef\xbb\xbf",  # BOM
    b"\xf0\x9f\x98\x80",  # 4-byte symbol
    b"\xff",  # invalid UTF-8
    b"\xc3\xa9",  # é
    b"+",
    b"/",
    b"=",
)
FUZZ_INTS = (
    "0",
    "1",
    "-1",
    "2",
    "123",
    "-9223372036854775808",
    "9223372036854775807",
    "1099511627775",  # 2^40 - 1, the last legal user id
    "1099511627776",  # 2^40, cleared
    "4611686018427387904",  # 2^62, cleared
    "1073741824",  # 2^30, kept
    "2147483648",  # 2^31, kept
    "140737488355328",  # 2^47, a legal emoji id
)
FUZZ_KINDS = ("bold", "italic", "underline", "strikethrough", "spoiler", "code")

_pick = fuzz_corpus.pick
_between = fuzz_corpus.between


def _fuzz_name(rng, arbitrary: bool) -> str:
    kind = rng.random()
    if kind < 0.12:
        return "-"
    if kind < 0.60:
        length = _between(rng, 1, 8)
        return "".join(_pick(rng, FUZZ_BASE64URL) for _ in range(length))
    if kind < 0.72 and arbitrary:
        return "hex-" + b"".join(_pick(rng, FUZZ_ARBITRARY) for _ in range(_between(rng, 1, 4))).hex()
    if kind < 0.80:
        # long base64url names: no length limit in is_base64url_characters
        length = _between(rng, 250, 262)
        return "".join(_pick(rng, FUZZ_BASE64URL) for _ in range(length))
    if kind < 0.90:
        return "hex-" + bytes(_pick(rng, (0x2B, 0x2F, 0x3D, 0x20, 0x00)) for _ in range(_between(rng, 1, 2))).hex()
    return "".join(_pick(rng, FUZZ_LETTERS) for _ in range(_between(rng, 1, 6)))


def _fuzz_text(rng, tame: bool) -> str:
    if tame:
        # letters only: no cleaning, no trimming, so an entity survives intact
        return "".join(_pick(rng, FUZZ_LETTERS) for _ in range(_between(rng, 1, 8))).encode()
    parts = []
    for _ in range(_between(rng, 0, 5)):
        if rng.random() < 0.5:
            parts.append(b"".join(_pick(rng, FUZZ_LETTERS).encode() for _ in range(_between(rng, 1, 4))))
        else:
            parts.append(_pick(rng, FUZZ_ARBITRARY))
    text = b"".join(parts)
    if rng.random() < 0.3:
        text = b" " * _between(rng, 1, 2) + text
    if rng.random() < 0.3:
        text += b"\n" * _between(rng, 1, 2)
    return text


def _token(text: bytes) -> str:
    return "hex-" + text.hex() if text else "-"


def _fuzz_entity(rng, text: bytes, tame: bool) -> str:
    """One in-bounds entity on a tame ASCII text: the identity shape."""
    if not tame or rng.random() < 0.3:
        return "-"
    offset = _between(rng, 0, len(text) - 1)
    return f"{_pick(rng, FUZZ_KINDS)}:{offset}:{_between(rng, 1, len(text) - offset)}"


def _fuzz_custom(rng) -> str:
    source_tame = rng.random() < 0.5
    result_tame = rng.random() < 0.5
    source = _fuzz_text(rng, tame=source_tame)
    result = _fuzz_text(rng, tame=result_tame)
    fents = _fuzz_entity(rng, source, source_tame)
    tents = _fuzz_entity(rng, result, result_tame)
    return custom(
        _pick(rng, FUZZ_INTS),
        _pick(rng, FUZZ_INTS),
        _fuzz_name(rng, arbitrary=True),
        _fuzz_name(rng, arbitrary=True),
        _pick(rng, ("0", "1")),
        _pick(rng, FUZZ_INTS),
        _pick(rng, FUZZ_INTS),
        _pick(rng, FUZZ_INTS),
        _fuzz_name(rng, arbitrary=True),
        _token(source),
        fents,
        _token(result),
        tents,
    )


def _fuzz_line(rng) -> str:
    kind = rng.random()
    if kind < 0.08:
        return "empty"
    if kind < 0.20:
        return f"def {_fuzz_name(rng, arbitrary=True)} {_pick(rng, FUZZ_INTS)} {_fuzz_name(rng, arbitrary=True)}"
    if kind < 0.50:
        return f"custom {_fuzz_custom(rng)}"
    if kind < 0.58:
        return f"eqd {_fuzz_name(rng, arbitrary=False)} {_pick(rng, FUZZ_INTS)} {_fuzz_name(rng, arbitrary=False)} " \
               f"{_fuzz_name(rng, arbitrary=False)} {_pick(rng, FUZZ_INTS)} {_fuzz_name(rng, arbitrary=False)}"
    if kind < 0.72:
        return f"eqc {_fuzz_custom(rng)} {_fuzz_custom(rng)}"
    if kind < 0.80:
        # `eqm`: the same slug/emoji/title on both sides, so only the other
        # members decide the answer
        slug = _fuzz_name(rng, arbitrary=True)
        title = _fuzz_name(rng, arbitrary=True)
        emoji = _pick(rng, FUZZ_INTS)
        return "eqm " + custom(_pick(rng, FUZZ_INTS), emoji, slug, title, _pick(rng, ("0", "1")),
                              _pick(rng, FUZZ_INTS), _pick(rng, FUZZ_INTS), _pick(rng, FUZZ_INTS),
                              _fuzz_name(rng, arbitrary=True), _fuzz_name(rng, arbitrary=True), "-",
                              _fuzz_name(rng, arbitrary=True), "-")
    if kind < 0.92:
        return f"tones_input {_fuzz_name(rng, arbitrary=True)}"
    if kind < 0.97:
        return f"tones_name {_pick(rng, FUZZ_INTS)}"
    return "tones_eq"


def run_fuzz(cpp: Path, rs: Path, seeds, rows: int) -> int:
    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    scripts_dir = WORK / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for stale in scripts_dir.glob("fuzz_*.txt"):
        stale.unlink()

    for seed in seeds:
        rng = random.Random(seed)
        lines = [_fuzz_line(rng) for _ in range(rows)]
        text = script_text([f"# fuzz seed={seed} rows={rows} from random.Random({seed})"] + lines)
        script = scripts_dir / f"fuzz_{seed}.txt"
        script.write_text(text, newline="\n")
        digest = fuzz_corpus.corpus_md5([text.encode()])

        expected, floor_index, mismatch = fuzz_corpus.run_differential(
            lambda item: run(cpp, item, env),
            lambda item: run(rs, item, env),
            [script],
            key=lambda answer: answer[:2],
        )
        if floor_index is not None:
            print(f"FLOOR FAIL fuzz seed={seed}: the oracle is not deterministic")
            return 1
        cpp_rc, cpp_out, cpp_err = expected[0]
        if mismatch is not None:
            _, _, (rs_rc, rs_out, rs_err) = mismatch
            if cpp_rc != 0 or rs_rc != 0:
                print(f"FAIL fuzz seed={seed}: oracle exit={cpp_rc} rust exit={rs_rc} {cpp_err!r} {rs_err!r}")
                return 1
            if len(cpp_out) != len(rs_out):
                print(f"DIFF fuzz seed={seed}: oracle lines={len(cpp_out)} rust lines={len(rs_out)}")
                return 1
            for index, (a, b) in enumerate(zip(cpp_out, rs_out)):
                if a != b:
                    print(f"DIFF fuzz seed={seed} line {index + 1}: oracle={a!r} rust={b!r}")
                    return 1
            print(f"DIFF fuzz seed={seed}: the oracle and Rust answers differ but no line does")
            return 1
        print(f"FUZZ seed={seed} rows={rows} md5={digest}")

    print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={rows} mismatches=0")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--fuzz", action="store_true",
                        help="run the deterministic random corpus instead of the fixed cases")
    parser.add_argument("--seeds", default="7,99,2026", help="comma-separated fuzz seeds")
    parser.add_argument("--rows", type=int, default=2000, help="generated script lines per fuzz seed")
    args = parser.parse_args()

    for path in (args.cpp, args.rs):
        if not Path(path).exists():
            print(f"MISSING {path}")
            return 2

    if args.fuzz:
        try:
            seeds = [int(seed) for seed in args.seeds.split(",") if seed.strip()]
        except ValueError:
            print(f"FAIL --seeds must be comma-separated integers, got {args.seeds!r}")
            return 2
        if not seeds or args.rows <= 0:
            print("FAIL --fuzz needs at least one seed in --seeds and --rows > 0")
            return 2
        return run_fuzz(Path(args.cpp), Path(args.rs), seeds, args.rows)

    text = script_text([f"# {name}" for name, _ in CASES] + [line for _, body in CASES for line in body])
    digest = hashlib.md5(text.encode()).hexdigest()
    print(f"corpus md5={digest} lines={len(text.splitlines())}")

    scripts_dir = WORK / "scripts"
    if scripts_dir.exists():
        for child in scripts_dir.iterdir():
            child.unlink()
    # `tones_input` names are thousands of bytes long, so keep them in a script
    # of their own under the same directory
    scripts_dir.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    started = time.time()
    total_lines = 0
    cpp_lines: dict[str, list[str]] = {}

    for name, body in CASES:
        script = scripts_dir / f"{name}.txt"
        script.write_text(script_text(body), newline="\n")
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

    disable_error_dialogs()
    if not check_abort_pair(args, env):
        return 1
    if args.selftest and not selftest(cpp_lines):
        return 1

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
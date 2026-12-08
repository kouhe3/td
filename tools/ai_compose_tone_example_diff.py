"""Judge `td/telegram/AiComposeToneExample.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/ai_compose_tone_example_diff.py
    uv run python tools/ai_compose_tone_example_diff.py --selftest
    uv run python tools/ai_compose_tone_example_diff.py --fuzz --seeds 1,2,3 --rows 2000

The oracle is `tools/fixtures/ai_compose_tone_example_probe.cpp` over
`libtdcore.a` (no `Td`, no actor, no clock). The face is the struct
`td::AiComposeToneExample`:

  1. the constructor runs `example->from_` and `example->to_` (both
     `object_ptr<textWithEntities>`) independently through
     `get_formatted_text(nullptr, ..., skip_media_timestamps = true,
     skip_trim = false, "AiComposeToneExample from"/"... to")`; a nullptr
     example leaves both `FormattedText`s default;
  2. `is_empty()` is `from_text_.is_empty() && to_text_.is_empty()` -- an AND,
     so `from` empty with `to` non-empty is NOT empty (the object is built with
     an empty source text), and `FormattedText::is_empty()` is only
     `text.empty()` (entities never enter it);
  3. `get_text_composition_style_example_object()` returns nullptr iff
     `is_empty()`, otherwise `td_api::textCompositionStyleExample(
     get_formatted_text_object(nullptr, from, true, -1), ...(to))`;
  4. `operator==` compares the two `FormattedText`s, and
     `FormattedText::operator==` compares the text bytes AND the entity
     vectors, so equal texts with different entities are unequal.

Criteria:

  (a) narration line by line: `ace <from> <fents> <to> <tents>`, `acenull` and
      `cmp <fromA> <fentsA> <toA> <tentsA> <fromB> <fentsB> <toB> <tentsB>`
      print either `ace empty=<0|1> obj=null`,
      `ace empty=0 obj=<int32 class id> from=<hex> fent=<n> to=<hex> tent=<n>`
      (read back through the returned object's two inner `formattedText`s), or
      `cmp eq=<0|1> ne=<0|1>`. The corpus covers both-empty (blank payloads,
      spaces, newlines, tabs, NUL/SOH, U+00A0 and U+200B), only-from,
      only-to (including a ltrim that an entity stops), both-present (NUL to
      space, non-ASCII), control-characters-only (control bytes, U+2028/9,
      U+0333/034A, a bare `\\r`), invalid UTF-8 (both sides, one side, a tail
      byte, a truncated 2-byte lead, an entity-carrying half), the entity
      pipeline (disjoint / same-type merge / intersecting `code` / nested
      splittable split / equal-range types / an out-of-range entity / a
      negative offset / a zero length / a surrogate-carrying pair that begins
      and ends mid-pair / the ltrim with an entity at offset 0 / the clamp of an
      entity ending past the trimmed text / a whitespace-only text with an
      entity / a rejected entity whose text keeps its NUL-to-space cleaning),
      `cmp` pairs (identical, text-differs, entity-type-differs,
      entity-length-differs, entity-offset-differs, to-differs, all-empty
      specimens, two NULs cleaning to the same text, a zero-length entity, a
      rejected entity, a cleaned-empty entity specimen), `acenull`, and
      comment/blank lines. Two `limit` rows measure the 35000-byte truncation
      (one text is cut, one sits exactly at the limit) and the entity filter
      that follows it;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) `--selftest`: 21 hand-computed cells (the two null routes, the AND on
      only-from/only-to, the byte-level text pipeline, the entity counts of the
      split/merge/error rows, the trimmed-text rows, and the `cmp` results),
      plus four derived predictions -- every present object's class id is always
      `-43329922` with `empty=0` and the hand-derived `from`/`to` bytes, every
      null row has `empty=1`, every `cmp` row has `eq + ne == 1`, and both
      `limit` rows keep exactly one entity through the truncation.

`--check` cases: **none**. The face has no CHECK/UNREACHABLE, and the one CHECK
inside `clean_input_string_with_entities` is only reachable when an entity
boundary falls more than one UTF-16 unit away from the text it should split --
the loop advances one unit at a time, so an entity boundary inside a surrogate
pair is a plain 400 error (measured by `entities` rows 9 and 10) and not an
abort. `LOG(ERROR)`'s stderr text is not part of the criteria.

(d) `--fuzz [--seeds a,b,...] [--rows N]`: the deterministic random corpus,
      in place of the fixed cases. Each seed generates one `--rows`-line script
      from `random.Random(seed)` through `rng.random()` alone (so the bytes do
      not depend on the interpreter version) and both probes run on it once;
      the two outputs must agree line by line, otherwise the first
      disagreement is printed and the exit status is 1. Between them a little
      over half the lines are `ace` narrations over a random pair of payloads
      and the rest are `cmp` pairs whose halves differ in exactly one place --
      one entity's kind, offset or length, or one appended text byte -- which
      is the only way this grammar can observe the entity *contents* instead of
      their count. The texts mix lowercase letters, whitespace, control bytes,
      `U+2028..U+202E`, runs of `U+200E` (the fold into `U+200C`), `U+200B`,
      NBSP, BOM, 4-byte symbols and invalid UTF-8; the entities are drawn from
      the six kinds with in-range, out-of-range, negative, zero and
      million-unit offsets/lengths, nested when the text is valid UTF-8, one
      unit inside a surrogate pair on purpose, and they land on invalid UTF-8
      too. The texts contain no digits and none of `. @ # / $ :`, so a row
      that takes the error fallback still has nothing for `find_entities` to
      recognise. Defaults: the repo's fuzz baseline seeds (7, 99, 2026,
      20261126; F088/F098) plus 1, 2, 3, and 4000 rows per seed.

Measurement notes: the entity *contents* are observable only through `cmp`
(`bold:0:2` vs `bold:0:3` vs `italic:0:2` are three unequal pairs), because the
narration line prints entity counts, which is exactly what the returned
`textCompositionStyleExample` exposes. The `limit` rows print 70 kB hex lines;
they are the only rows above a few bytes.

`get_formatted_text`'s `text_with_entities == nullptr` early return is not
reachable here: `from_`/`to_` are non-optional TL fields, and the probe builds
an empty `textWithEntities` for an empty payload instead of a nullptr. The
script's payload tokens are `-` (empty), `hex-<digits>` or a bare hex string.

UNMEASURED (and why), printed by this instrument on every run including
`--selftest`:

    unmeasured find_entities: get_formatted_text's error fallback re-scans the
    text with find_entities(text, true, true); the Rust side mirrors the scan
    for none of its recognisers

A rejected entity (or invalid UTF-8) sends `get_formatted_text` through that
fallback, which cleans the text and then calls the URL/mention/hashtag/phone/
bank-card/cashtag/Ton-address/bot-command/date recogniser. This lane does not
mirror any recogniser; its corpus keeps every fallback text free of every
pattern those scanners accept (`abc`, `ab`, `a b`, `hi`, `a<emoji>b`), so a
recognised entity would surface as a `fent`/`tent` mismatch against the Rust
side instead of being papered over. A rejected entity paired with a text that
*does* contain a recognisable pattern stays unmeasured.
"""

from __future__ import annotations

import argparse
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
DEFAULT_CPP = "C:/projects/td/.td-probe/ai_compose_tone_example_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/ai_compose_tone_example_probe.exe"
WORK = REPO / "work" / "ai_compose_tone_example"

OBJECT_CLASS_ID = -43329922  # td_api::textCompositionStyleExample::ID


def ace(from_hex: str, fents: str, to_hex: str, tents: str) -> str:
    return f"ace {from_hex} {fents} {to_hex} {tents}"


def cmp(from_a, fents_a, to_a, tents_a, from_b, fents_b, to_b, tents_b) -> str:
    return f"cmp {from_a} {fents_a} {to_a} {tents_a} {from_b} {fents_b} {to_b} {tents_b}"


# Row metadata: ("ace", <from hex>, <to hex>) for a present object,
# ("null",) for `acenull` or a row whose two halves both clean to nothing, and
# ("cmp",) for a comparison row. `CASES` is (name, script lines, rows).
CASES: list[tuple[str, list[str], list]] = []

# Both halves empty, so `is_empty()` is true and the object getter returns
# nullptr. Five routes to "empty": an absent payload, spaces/newlines, only
# whitespace before the trim, control bytes that become spaces, NUL/SOH, and
# the two characters `is_empty_string` strips (U+00A0, U+200B).
BOTH_EMPTY = [
    (ace("-", "-", "-", "-"), ("null",)),
    (ace("20", "-", "0a", "-"), ("null",)),
    (ace("0a20", "-", "2020", "-"), ("null",)),
    (ace("090909", "-", "0d", "-"), ("null",)),
    (ace("00", "-", "0001", "-"), ("null",)),
    (ace("c2a0", "-", "e2808b", "-"), ("null",)),
]
CASES.append(("both_empty", [row[0] for row in BOTH_EMPTY], [row[1] for row in BOTH_EMPTY]))

# Only the source text: the AND says this is not empty, so the object exists
# with an empty result text. Row 1 rtrims the trailing space, row 4 drops the
# carriage return and then ltrims the newline.
ONLY_FROM = [
    (ace("6869", "-", "-", "-"), ("ace", "6869", "")),
    (ace("6120", "-", "-", "-"), ("ace", "61", "")),
    (ace("6869", "bold:0:2", "-", "-"), ("ace", "6869", "")),
    (ace("e4bda0", "-", "-", "-"), ("ace", "e4bda0", "")),
    (ace("0d0a61", "-", "-", "-"), ("ace", "61", "")),
]
CASES.append(("only_from", [row[0] for row in ONLY_FROM], [row[1] for row in ONLY_FROM]))

# Only the result text: the mirror of the case above. Row 2 is the ltrim that
# an entity begins after -- the two leading spaces survive when an entity
# starts at offset 0 (that row is in `entities`), and are cut here.
ONLY_TO = [
    (ace("-", "-", "6869", "-"), ("ace", "", "6869")),
    (ace("-", "-", "6f6b", "italic:0:2"), ("ace", "", "6f6b")),
    (ace("-", "-", "2020616263", "italic:2:3"), ("ace", "", "616263")),
    (ace("-", "-", "0d0a62", "-"), ("ace", "", "62")),
]
CASES.append(("only_to", [row[0] for row in ONLY_TO], [row[1] for row in ONLY_TO]))

# Both halves present. Row 2's NUL becomes a space and stays inside the text
# (`remove_invalid_entities` only trims spaces and newlines at the ends), row 3
# loses its two leading spaces.
BOTH_PRESENT = [
    (ace("6869", "bold:0:2", "6f6b", "italic:0:2"), ("ace", "6869", "6f6b")),
    (ace("e4bda0e5a5bd", "-", "68656c6c6f", "-"), ("ace", "e4bda0e5a5bd", "68656c6c6f")),
    (ace("610062", "-", "612062", "-"), ("ace", "612062", "612062")),
    (ace("090961", "-", "62", "-"), ("ace", "61", "62")),
]
CASES.append(("both_present", [row[0] for row in BOTH_PRESENT], [row[1] for row in BOTH_PRESENT]))

# Control characters only: they become spaces, then the trim and
# `is_empty_string` leave nothing, so both halves are empty and no object is
# built. Rows 2 and 3 are the two deletion ranges (`clean_input_string`).
CONTROLS = [
    (ace("0001020304", "-", "050607", "-"), ("null",)),
    (ace("0b0c", "-", "0e0f20", "-"), ("null",)),
    (ace("e280a8e280a9", "-", "e280aa", "-"), ("null",)),
    (ace("ccb3cc8a", "-", "ccb3", "-"), ("null",)),
    (ace("0d", "-", "0a0d", "-"), ("null",)),
]
CASES.append(("controls", [row[0] for row in CONTROLS], [row[1] for row in CONTROLS]))

# Invalid UTF-8: `fix_formatted_text` fails, the fallback's `clean_input_string`
# fails too, the text is cleared and `find_entities("")` finds nothing. Row 1
# shows the halves are independent (one cleared, one intact), row 5 takes the
# entity path and still lands in the same fallback.
INVALID_UTF8 = [
    (ace("ff", "-", "fe", "-"), ("null",)),
    (ace("ff", "-", "6869", "-"), ("ace", "", "6869")),
    (ace("61ff", "-", "-", "-"), ("null",)),
    (ace("c3", "-", "c328", "-"), ("null",)),
    (ace("e4bda0ff", "-", "62", "-"), ("ace", "", "62")),
    (ace("ff", "bold:0:1", "-", "-"), ("null",)),
    (ace("61c320", "-", "62", "-"), ("ace", "", "62")),
]
CASES.append(("invalid_utf8", [row[0] for row in INVALID_UTF8], [row[1] for row in INVALID_UTF8]))

# The entity pipeline. Rows 0..4, 7..14, 17..19 keep the text and only vary the
# entity count; rows 5, 6, 9, 10, 16 are the error routes (an entity past the
# text, a negative offset, a boundary inside a surrogate pair twice, an entity
# that ends past a NUL-carrying text) where the text survives -- cleaned, in
# row 16 -- and every entity is dropped; row 15 is a whitespace-only text whose
# entity cannot rescue it from `allow_empty`.
ENTITIES = [
    # a single splittable entity: the fast path
    (ace("6162636465", "bold:0:2", "-", "-"), ("ace", "6162636465", "")),
    # same-type adjacency: `are_entities_valid` refuses, `split_entities` merges
    (ace("6162636465", "spoiler:0:1,spoiler:1:4", "-", "-"), ("ace", "6162636465", "")),
    # two intersecting `code` entities: `remove_intersecting_entities` keeps one
    (ace("6162636465", "code:0:4,code:2:2", "-", "-"), ("ace", "6162636465", "")),
    # a splittable entity nested in another: the parent is split into siblings
    (ace("6162636465", "italic:1:4,bold:2:2", "-", "-"), ("ace", "6162636465", "")),
    # two different types over the same range: both survive as siblings
    (ace("6162636465", "bold:0:5,italic:0:5", "-", "-"), ("ace", "6162636465", "")),
    # the entity ends past the text: a 400 error, the text stays
    (ace("616263", "bold:0:5", "-", "-"), ("ace", "616263", "")),
    # a negative offset: another 400 error before any cleaning
    (ace("616263", "bold:-1:2", "-", "-"), ("ace", "616263", "")),
    # a zero length: `remove_empty_entities` drops it
    (ace("6162636465", "bold:0:0", "-", "-"), ("ace", "6162636465", "")),
    # an entity spanning the surrogate pair is fine
    (ace("61f09f988062", "bold:1:2", "-", "-"), ("ace", "61f09f988062", "")),
    # ... but beginning inside it is a 400 error
    (ace("61f09f988062", "bold:2:1", "-", "-"), ("ace", "61f09f988062", "")),
    # ... and so is ending inside it
    (ace("61f09f988062", "bold:0:2", "-", "-"), ("ace", "61f09f988062", "")),
    # an entity at offset 0 blocks the ltrim: the leading spaces stay
    (ace("2020616263", "bold:0:3", "-", "-"), ("ace", "2020616263", "")),
    # an entity that begins after them lets the ltrim run and shifts the entity
    (ace("2020616263", "italic:2:3", "-", "-"), ("ace", "616263", "")),
    # the rtrim drops an entity that starts past the last non-whitespace byte
    (ace("70202020", "bold:1:1", "-", "-"), ("ace", "70", "")),
    # ... and clamps one that only reaches past it
    (ace("70202020", "bold:0:2", "-", "-"), ("ace", "70", "")),
    # a whitespace-only text with an entity is still empty (`allow_empty`)
    (ace("2020", "bold:0:2", "-", "-"), ("null",)),
    # a rejected entity: the fallback cleans the text, so the NUL becomes a space
    (ace("610062", "bold:0:9", "-", "-"), ("ace", "612062", "")),
    # `code` is a pre entity: the surrounding bold is cut into siblings
    (ace("6162636465", "code:1:2,bold:0:4", "-", "-"), ("ace", "6162636465", "")),
    # non-ASCII text measured in UTF-16 units
    (ace("e4bda0e5a5bd", "bold:0:1", "-", "-"), ("ace", "e4bda0e5a5bd", "")),
    # U+200E is kept (only runs are folded into U+200C, same byte length)
    (ace("61e2808e62", "bold:0:2", "-", "-"), ("ace", "61e2808e62", "")),
]
CASES.append(("entities", [row[0] for row in ENTITIES], [row[1] for row in ENTITIES]))

# `operator==` on the two `FormattedText`s. Rows 0/5/7/8/9/10/11 are the equal
# pairs (verbatim, both sides, two all-empty specimens, two NULs cleaning to
# the same text, a zero-length entity, a rejected entity, a cleaned-empty
# entity specimen); rows 1..4/6/12/13 differ in one place each -- entity type,
# entity length, entity offset, text, result text, result text again, and a
# pair where only the entities match.
SAME_TEXT_DIFF_ENTITIES = [
    (cmp("6869", "bold:0:2", "-", "-", "6869", "bold:0:2", "-", "-"), ("cmp",)),
    (cmp("6869", "bold:0:2", "-", "-", "6869", "italic:0:2", "-", "-"), ("cmp",)),
    (cmp("6869", "bold:0:2", "-", "-", "6869", "bold:0:1", "-", "-"), ("cmp",)),
    (cmp("6869", "bold:0:2", "-", "-", "6869", "bold:1:1", "-", "-"), ("cmp",)),
    (cmp("6869", "bold:0:2", "-", "-", "686a", "bold:0:2", "-", "-"), ("cmp",)),
    (cmp("6869", "-", "6f6b", "-", "6869", "-", "6f6b", "-"), ("cmp",)),
    (cmp("6869", "-", "6f6b", "-", "6869", "-", "6f6c", "-"), ("cmp",)),
    (cmp("-", "-", "-", "-", "-", "-", "-", "-"), ("cmp",)),
    (cmp("610062", "-", "-", "-", "612062", "-", "-", "-"), ("cmp",)),
    (cmp("6869", "-", "-", "-", "6869", "bold:0:0", "-", "-"), ("cmp",)),
    (cmp("6869", "bold:0:5", "-", "-", "6869", "-", "-", "-"), ("cmp",)),
    (cmp("2020", "bold:0:2", "-", "-", "-", "-", "-", "-"), ("cmp",)),
    (cmp("61", "-", "62", "-", "61", "-", "63", "-"), ("cmp",)),
    (cmp("6162", "bold:0:1", "-", "-", "6163", "bold:0:1", "-", "-"), ("cmp",)),
]
CASES.append(
    ("same_text_diff_entities", [row[0] for row in SAME_TEXT_DIFF_ENTITIES], [row[1] for row in SAME_TEXT_DIFF_ENTITIES])
)

# The default constructor: both `FormattedText`s default, so `is_empty()` holds
# and there is no object.
CASES.append(("null", ["acenull"], [("null",)]))

# Comments and blank/whitespace-only lines are skipped without disturbing the
# commands around them.
CASES.append(("skips", ["# comment", "", "   # indented comment", ace("6869", "-", "-", "-"), "", "acenull"],
              [("ace", "6869", ""), ("null",)]))

# The 35000-byte server limit: row 0 is 36000 bytes, so the text is cut at
# 35000 and the entity that reached past it (35500 + 400) is dropped while the
# head entity survives; row 1 sits exactly at the limit and keeps its entity.
LONG_TEXT = "61" * 35000
LIMIT = [
    (ace("61" * 36000, "bold:0:100,italic:35500:400", "-", "-"), ("ace", LONG_TEXT, "")),
    (ace("61" * 35000, "bold:34999:1", "-", "-"), ("ace", LONG_TEXT, "")),
]
CASES.append(("limit", [row[0] for row in LIMIT], [row[1] for row in LIMIT]))

# The face has no CHECK/UNREACHABLE: an invalid entity is a 400 error, not an
# abort, so there is no pair to compare.
CHECK_CASES: list[tuple[str, str]] = []

# Hand-computed cells: (case, 0-based line index, expected line). They pin the
# two null routes (everything clean to nothing versus a text that only exists on
# one side), the AND on the one-sided rows, the byte-level text pipeline, the
# entity counts of the split/merge/error rows and the `cmp` results.
SELFTEST_CELLS = [
    ("both_empty", 0, "ace empty=1 obj=null"),
    ("both_empty", 5, "ace empty=1 obj=null"),
    ("only_from", 0, "ace empty=0 obj=-43329922 from=6869 fent=0 to= tent=0"),
    ("only_from", 1, "ace empty=0 obj=-43329922 from=61 fent=0 to= tent=0"),
    ("only_to", 1, "ace empty=0 obj=-43329922 from= fent=0 to=6f6b tent=1"),
    ("both_present", 0, "ace empty=0 obj=-43329922 from=6869 fent=1 to=6f6b tent=1"),
    ("controls", 2, "ace empty=1 obj=null"),
    ("invalid_utf8", 0, "ace empty=1 obj=null"),
    ("invalid_utf8", 1, "ace empty=0 obj=-43329922 from= fent=0 to=6869 tent=0"),
    ("entities", 3, "ace empty=0 obj=-43329922 from=6162636465 fent=3 to= tent=0"),
    ("entities", 5, "ace empty=0 obj=-43329922 from=616263 fent=0 to= tent=0"),
    ("entities", 11, "ace empty=0 obj=-43329922 from=2020616263 fent=1 to= tent=0"),
    ("entities", 13, "ace empty=0 obj=-43329922 from=70 fent=0 to= tent=0"),
    ("entities", 14, "ace empty=0 obj=-43329922 from=70 fent=1 to= tent=0"),
    ("entities", 15, "ace empty=1 obj=null"),
    ("entities", 16, "ace empty=0 obj=-43329922 from=612062 fent=0 to= tent=0"),
    ("same_text_diff_entities", 0, "cmp eq=1 ne=0"),
    ("same_text_diff_entities", 1, "cmp eq=0 ne=1"),
    ("null", 0, "ace empty=1 obj=null"),
    ("skips", 0, "ace empty=0 obj=-43329922 from=6869 fent=0 to= tent=0"),
    ("skips", 1, "ace empty=1 obj=null"),
]

# Four derived predictions: the constant class id with `empty=0` and the
# hand-derived `from`/`to` on every present row, `empty=1` on every null row,
# `eq + ne == 1` on every `cmp` row, and one surviving entity on both `limit`
# rows.
DERIVED_CELLS = 4

EXPECTED_ROWS = {name: len(rows) for name, _, rows in CASES}

# --- `--fuzz`: the deterministic random corpus -----------------------------
#
# One `--rows`-line script per seed, generated from `random.Random(seed)`
# through `rng.random()` alone, so the corpus is stable across runs and across
# interpreter versions. `hex-` prefixes are not used: an empty payload is `-`
# and everything else is bare hex.
#
# The texts come from an alphabet that cannot spell a pattern `find_entities`
# recognises -- lowercase letters, whitespace and the pipeline specials -- and
# carry no digits, so a row that takes the error fallback lands in
# `find_entities` with nothing to find and stays measured.
FUZZ_KINDS = ("bold", "italic", "underline", "strikethrough", "spoiler", "code")
FUZZ_LETTERS = b"abcdefghijklmnoprstuwxyz"
FUZZ_SPECIALS = (
    b"\x00",  # NUL -> space, and the probe's TL payload is not sanitized
    b"\x01",  # control -> space
    b"\x05",
    b"\x09",  # tab -> space
    b"\x0b",
    b"\x0c",
    b"\x0f",
    b"\x1f",
    b"\x0a",  # newline survives
    b" ",
    b"\xe2\x80\xa8",  # U+2028, deleted (the round-88 `pos += 3`)
    b"\xe2\x80\xa9",  # U+2029
    b"\xe2\x80\xac",  # U+202C
    b"\xe2\x80\xae",  # U+202E
    b"\xe2\x80\x8b",  # U+200B, stripped by `is_empty_string`
    b"\xc2\xa0",  # NBSP, stripped by `is_empty_string`
    b"\xef\xbb\xbf",  # BOM
    b"\xf0\x9f\x98\x80",  # 4-byte symbol (one surrogate pair)
    b"\xf0\x9f\x8e\xa9",  # 4-byte symbol
    b"\xcc\xb3",  # U+0333, deleted (the round-88 `pos += 2`)
    b"\xcc\xbf",  # U+033F
    b"\xcc\x8a",  # U+030A -- the byte pair the deletion range names
    b"\xcc\xb4",  # U+0334, inside U+0333..U+034A but kept: not deleted
    b"\xcc\xba",  # U+033A
    b"\xcd\x8a",  # U+034A itself, kept
)
FUZZ_INVALID = (
    b"\xff",  # never a UTF-8 byte
    b"\xfe",
    b"\x80",  # lone continuation
    b"\xc3",  # truncated 2-byte lead
    b"\xe4\xbd",  # truncated 3-byte lead
    b"\xed\xa0\x80",  # a surrogate encoded as UTF-8
    b"\xf0\x9f",  # truncated 4-byte lead
)


_pick = fuzz_corpus.pick
_between = fuzz_corpus.between

def _fuzz_text(rng, allow_invalid: bool) -> bytes:
    parts = []
    for _ in range(_between(rng, 0, 7)):
        kind = rng.random()
        if kind < 0.30:
            parts.append(bytes(_pick(rng, FUZZ_LETTERS) for _ in range(_between(rng, 1, 4))))
        elif kind < 0.52:
            parts.append(_pick(rng, FUZZ_SPECIALS))
        elif kind < 0.60:
            parts.append(b"\xe2\x80\x8e" * _between(rng, 2, 4))  # a U+200E run
        elif kind < 0.68:
            parts.append(b"\r" * _between(rng, 1, 2))  # dropped, then trimmed
        elif kind < 0.76:
            parts.append(b" " * _between(rng, 1, 3))
        elif kind < 0.86:
            parts.append(_pick(rng, FUZZ_SPECIALS))
        elif allow_invalid and kind < 0.96:
            parts.append(_pick(rng, FUZZ_INVALID))
        else:
            parts.append(bytes(_pick(rng, FUZZ_LETTERS) for _ in range(1)))
    text = b"".join(parts)
    if rng.random() < 0.30:
        text = b" " * _between(rng, 1, 2) + text
    if rng.random() < 0.30:
        text += b" " * _between(rng, 1, 2)
    return text


def _utf16_layout(text: bytes):
    """(code-point boundaries, surrogate-pair boundaries) in UTF-16 units.

    The first list holds every code-point start plus the end; the second holds
    the start of every 4-byte symbol. Invalid UTF-8 has no layout at all, so it
    gets `None` and an empty list.
    """
    try:
        decoded = text.decode("utf-8")
    except UnicodeDecodeError:
        return None, []
    bounds = [0]
    pairs = []
    for char in decoded:
        width = 2 if ord(char) > 0xFFFF else 1
        if width == 2:
            pairs.append(bounds[-1])
        bounds.append(bounds[-1] + width)
    return bounds, pairs


def _fuzz_entities(rng, text: bytes):
    bounds, pairs = _utf16_layout(text)
    if rng.random() < 0.30:
        return []
    entities = []
    for _ in range(_between(rng, 1, 3)):
        if bounds is not None and len(bounds) > 1 and rng.random() < 0.72:
            # aligned with code-point starts: valid unless a deleted character
            # moves the boundary off a code point, which the loop reports
            begin = _between(rng, 0, len(bounds) - 2)
            end = _between(rng, begin + 1, len(bounds) - 1)
            entities.append((_pick(rng, FUZZ_KINDS), bounds[begin], bounds[end] - bounds[begin]))
        elif pairs and rng.random() < 0.40:
            # one unit inside a surrogate pair: the 400 the loop reports when a
            # boundary is not a code-point start
            start = _pick(rng, pairs)
            if rng.random() < 0.5:
                entities.append((_pick(rng, FUZZ_KINDS), start, 1))  # ends mid-pair
            else:
                entities.append((_pick(rng, FUZZ_KINDS), start + 1, _between(rng, 1, 2)))
        else:
            limit = 0 if bounds is None else bounds[-1]
            offset = _between(rng, -3, limit + 3)
            if rng.random() < 0.08:
                length = _pick(rng, (-1, 0, 1000000, 1000001))  # the bounds check
            else:
                length = _between(rng, -1, limit + 4)
            entities.append((_pick(rng, FUZZ_KINDS), offset, length))
    if bounds is not None and len(entities) > 1 and rng.random() < 0.5:
        # nest (or abut) the second entity inside the first, so the slow path
        # has something to split or merge
        _kind, offset, length = entities[0]
        begin = offset + _between(rng, 0, max(0, length // 2))
        entities[1] = (_pick(rng, FUZZ_KINDS), begin, _between(rng, 1, offset + length - begin))
    return entities


def _hex(text: bytes) -> str:
    return text.hex() if text else "-"


def _entity_spec(entities) -> str:
    return ",".join(f"{kind}:{offset}:{length}" for kind, offset, length in entities) or "-"


def _mutate_text(rng, text: bytes) -> bytes:
    return text + _pick(rng, (b"a", b"\x00", b"\xe2\x80\xa8", b"\x80", b"\xcc\xb3"))


def _mutate_entities(rng, entities):
    if not entities:
        return [(_pick(rng, FUZZ_KINDS), _between(rng, 0, 3), _between(rng, 1, 3))]
    mutated = list(entities)
    index = _between(rng, 0, len(mutated) - 1)
    kind, offset, length = mutated[index]
    field = _between(rng, 0, 2)
    if field == 0:
        kind = _pick(rng, tuple(other for other in FUZZ_KINDS if other != kind))
    elif field == 1:
        offset += _pick(rng, (-1, 1))
    else:
        length += _pick(rng, (-1, 1))
    mutated[index] = (kind, offset, length)
    return mutated


def _fuzz_line(rng) -> str:
    source = _fuzz_text(rng, True)
    source_entities = _fuzz_entities(rng, source)
    if rng.random() < 0.35:
        result, result_entities = b"", []
    else:
        result = _fuzz_text(rng, True)
        result_entities = _fuzz_entities(rng, result)
    if rng.random() < 0.55:
        return ace(_hex(source), _entity_spec(source_entities), _hex(result), _entity_spec(result_entities))
    # `cmp`: the same case with exactly one field perturbed, so the eq bit
    # answers "did the pipeline keep this entity's kind/offset/length?".
    fields = [source, source_entities, result, result_entities]
    which = _between(rng, 0, 3)
    if which % 2 == 0:
        fields[which] = _mutate_text(rng, fields[which])
    else:
        fields[which] = _mutate_entities(rng, fields[which])
    return cmp(
        _hex(source),
        _entity_spec(source_entities),
        _hex(result),
        _entity_spec(result_entities),
        _hex(fields[0]),
        _entity_spec(fields[1]),
        _hex(fields[2]),
        _entity_spec(fields[3]),
    )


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

    # Derived predictions over the whole corpus.
    for name, _, rows in CASES:
        lines = cpp_lines.get(name, [])
        for index, row in enumerate(rows):
            if index >= len(lines):
                print(f"CHECK FAIL {name}[{index}]: missing line")
                ok = False
                continue
            line = lines[index]
            if row[0] == "cmp":
                if int(field(line, "eq")) + int(field(line, "ne")) != 1:
                    print(f"CHECK FAIL {name}[{index}]: eq/ne are not complementary in {line!r}")
                    ok = False
            elif row[0] == "null":
                if field(line, "obj") != "null":
                    print(f"CHECK FAIL {name}[{index}]: expected no object, got {line!r}")
                    ok = False
                if field(line, "empty") != "1":
                    print(f"CHECK FAIL {name}[{index}]: a null row must be empty, got {line!r}")
                    ok = False
            else:
                if field(line, "obj") != str(OBJECT_CLASS_ID):
                    print(f"CHECK FAIL {name}[{index}]: wrong object {line!r}")
                    ok = False
                if field(line, "empty") != "0":
                    print(f"CHECK FAIL {name}[{index}]: a present object must not be empty, got {line!r}")
                    ok = False
                if field(line, "from") != row[1]:
                    print(f"CHECK FAIL {name}[{index}]: from changed in {line!r}")
                    ok = False
                if field(line, "to") != row[2]:
                    print(f"CHECK FAIL {name}[{index}]: to changed in {line!r}")
                    ok = False

    # The truncation filter keeps exactly the head entity on both `limit` rows.
    for index, line in enumerate(cpp_lines.get("limit", [])):
        try:
            fent, tent = field(line, "fent"), field(line, "tent")
        except KeyError:
            print(f"CHECK FAIL limit[{index}]: expected a present object, got {line!r}")
            ok = False
            continue
        if fent != "1" or tent != "0":
            print(f"CHECK FAIL limit[{index}]: expected one kept and zero dropped entities, got {line!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def run_fuzz(cpp: Path, rs: Path, seeds, rows: int) -> int:
    env = dict(os.environ)
    env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

    print(
        "unmeasured find_entities: the error fallback's scan is not mirrored, so a recognisable pattern paired "
        "with a rejected entity would surface as a fent/tent mismatch; the fuzz texts keep that fallback "
        "recogniser-free by construction (letters, whitespace and pipeline specials only -- no digits, none of "
        "`. @ # / $ :`)"
    )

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
    parser.add_argument("--seeds", default="7,99,2026,20261126,1,2,3", help="comma-separated fuzz seeds")
    parser.add_argument("--rows", type=int, default=4000, help="generated script lines per fuzz seed")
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

    text = script_text([f"# {name}" for name, _, _ in CASES] + [line for _, body, _ in CASES for line in body])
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

    for name, body, _rows in CASES:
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

    if args.selftest and not selftest(cpp_lines):
        return 1

    print(
        "unmeasured find_entities: get_formatted_text's error fallback re-scans the text with "
        "find_entities(text, true, true); the Rust side mirrors none of its recognisers"
    )

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks={len(CHECK_CASES)} lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
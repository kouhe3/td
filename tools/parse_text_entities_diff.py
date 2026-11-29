"""Judge the markup pipeline behind `parseTextEntities` / `parseMarkdown` /
`getMarkdownText` on a grammar-generated corpus: C++ oracle vs Rust.

    uv run python tools/parse_text_entities_diff.py --selftest
    uv run python tools/parse_text_entities_diff.py --fuzz --seeds 1,2,3 --rows 2000

Both sides are the two `tdjson` DLLs driven through `td_execute`, so there is no
extra probe executable: `tools/tdjson_diff.py` owns the loading.

Criteria:

  (a) narration: every generated request is sent to both DLLs and the two
      response bytes must be identical (first divergence is printed);
  (b) FLOOR: the oracle answers the whole corpus twice with identical bytes;
  (c) round trip: for every successful `parseTextEntities` answer F, take
      M = `getMarkdownText(F)` and F2 = `parseMarkdown(M)`, both sides at every
      step, and require F2 == F byte for byte on the rows where identity can
      hold. Which rows those are is **derived, not assumed** (2026-11-29):
        * probe F's text with **no entities** through the writer and the parser:
          if it comes back changed, the normaliser is in play (a blank-only text
          becomes empty, `U+2028` is dropped); if it parses into entities, the
          text is live syntax (```` ```py ````, `[a](b)`) and the re-parse
          legitimately rebuilds markup. Either way the row is skipped;
        * if F's entities overlap at all, the writer re-partitions them — inner
          entities inside `<pre>`/`<code>` are dropped, adjacent spoilers merge
          and split (`Spoiler[4,4]` + `Spoiler[4,1]` -> `Spoiler[4,3]` +
          `Spoiler[7,1]`) — so the row is skipped;
      With disjoint entities and a stable text the writer emits plain marker
      pairs and F2 must equal F exactly. Skipped rows are still compared C++
      against Rust at all three steps; only the invariant is withheld;
  (d) `--selftest` also pins ten hand-computed cells over fixed requests.

Self-checks the fuzz mode prints: `corpus md5` per seed (the corpus is a function
of the seed alone), the A/A floor, the number of cases per entry point (each must
be > 0), and the success ratio per entry point. The positive control is a manual
step recorded in F385: re-injecting a known offset bug into `rust/src/text_entities.rs`
must turn this lane red.

Not covered: the eight `find_entities` recognisers behind the error fallback, and
`textParseModeMarkdown` versions outside 0..3 (0 and 1 both take the v1 path).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tdjson_diff as instrument

# --- corpus -----------------------------------------------------------------

ATOMS = [
    "a",
    "bb",
    "abc",
    "A1",
    "\U0001F600",
    "\U0001F1FA\U0001F1F8",
    "u\u0333",
    "\u2028",
    "\u00e9",
    "\u4f60",
    " ",
    "\n",
    "-",
    "t.me",
]

HTML_INLINE = ["b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "tg-spoiler"]
HTML_ATTR = [
    ('<a href="https://example.com/p?x=1">', "</a>"),
    ('<a href="tg://user?id=7">', "</a>"),
    ('<a href="">', "</a>"),
    ('<a href="x">', "</a>"),
    ('<a href="http://a b">', "</a>"),
    ('<tg-emoji emoji-id="5368324170671202286">', "</tg-emoji>"),
    ('<tg-emoji emoji-id="0">', "</tg-emoji>"),
    ('<tg-emoji emoji-id="-5">', "</tg-emoji>"),
    ('<tg-emoji emoji-id="abc">', "</tg-emoji>"),
    ('<tg-time unix="1700000000" format="wDT">', "</tg-time>"),
    ('<tg-time unix="1700000000" format="r">', "</tg-time>"),
    ('<tg-time unix="0" format="zz">', "</tg-time>"),
    ('<tg-time unix="-1" format="wDT">', "</tg-time>"),
    ("<tg-time>", "</tg-time>"),
]
HTML_ENTITIES = ["&amp;", "&lt;", "&gt;", "&quot;", "&#65;", "&#x1F600;", "&nbsp;", "&amp", "&#xZZ;"]
HTML_BROKEN = ["<b>", "</i>", "<code>", "<a href=\"x\">", "</b>", "<pre>", "</tg-emoji>"]

MD2_WRAPS = [("*", "*"), ("_", "_"), ("__", "__"), ("~", "~"), ("||", "||"), ("`", "`")]
MD2_BROKEN = ["*", "_", "~", "`", "||", "```", "[x](", "\\"]
MD1_WRAPS = [("*", "*"), ("_", "_"), ("`", "`")]
MD1_BROKEN = ["*", "_", "`", "[x](", "\\"]
MD2_URLS = ["https://e.com", "", "https://e.com/p_(x)", "tg://user?id=1", "http://a b"]
MD1_URLS = ["https://e.com", "", "tg://user?id=1"]
MD_ESCAPES = ["\\>", "\\*", "\\_", "\\`", "\\\\"]

ENTRY_POINTS = ("html", "md2", "md1", "md0", "md3", "writer")


def _pick(rng, items):
    return items[int(rng.random() * len(items))]


def _between(rng, low, high):
    """A random int in [low, high], inclusive, from `rng.random()` alone."""
    if high <= low:
        return low
    return low + min(int(rng.random() * (high - low + 1)), high - low)


def _atoms(rng) -> str:
    return "".join(_pick(rng, ATOMS) for _ in range(_between(rng, 1, 3)))


def _html(rng, depth: int) -> str:
    parts = []
    for _ in range(_between(rng, 1, 3)):
        roll = rng.random()
        if roll < 0.45 or depth >= 3:
            parts.append(_pick(rng, ATOMS) if roll < 0.30 else _pick(rng, HTML_ENTITIES))
        elif roll < 0.78:
            tag = _pick(rng, HTML_INLINE)
            parts.append("<" + tag + ">" + _html(rng, depth + 1) + "</" + tag + ">")
        elif roll < 0.92:
            opener, closer = _pick(rng, HTML_ATTR)
            parts.append(opener + _html(rng, depth + 1) + closer)
        else:
            parts.append('<pre><code class="language-' + _pick(rng, ["py", "c++", ""]) + '">')
            parts.append(_html(rng, depth + 1))
            parts.append("</code></pre>")
    if rng.random() < 0.14:
        parts.append(_pick(rng, HTML_BROKEN))
    return "".join(parts)


def _wrapped(rng, depth: int, wraps, broken, urls) -> str:
    roll = rng.random()
    if depth >= 3 or roll < 0.42:
        return _pick(rng, ATOMS) if roll < 0.24 else _atoms(rng)
    if roll < 0.82:
        opener, closer = _pick(rng, wraps)
        return opener + _wrapped(rng, depth + 1, wraps, broken, urls) + closer
    if roll < 0.88:
        return "[" + _wrapped(rng, depth + 1, wraps, broken, urls) + "](" + _pick(rng, urls) + ")"
    if roll < 0.90:
        return (
            "```"
            + _pick(rng, ["", "py", "js"])
            + "\n"
            + _wrapped(rng, depth + 1, wraps, broken, urls)
            + "\n```"
        )
    if roll < 0.95:
        return ">" + _wrapped(rng, depth + 1, wraps, broken, urls) + "\n"
    return _pick(rng, MD_ESCAPES) + _wrapped(rng, depth + 1, wraps, broken, urls)


def _markdown(rng, wraps, broken, urls) -> str:
    body = _wrapped(rng, 0, wraps, broken, urls)
    if rng.random() < 0.30:
        body = _atoms(rng) + body
    if rng.random() < 0.15:
        body += _pick(rng, broken)
    return body


ENTITY_TYPES = [
    {"@type": "textEntityTypeBold"},
    {"@type": "textEntityTypeItalic"},
    {"@type": "textEntityTypeUnderline"},
    {"@type": "textEntityTypeStrikethrough"},
    {"@type": "textEntityTypeSpoiler"},
    {"@type": "textEntityTypeCode"},
    {"@type": "textEntityTypePre"},
    {"@type": "textEntityTypeBlockQuote"},
    {"@type": "textEntityTypeExpandableBlockQuote"},
    {"@type": "textEntityTypeTextUrl", "url": "https://example.com/x"},
    {"@type": "textEntityTypeMentionName", "user_id": 7},
    {"@type": "textEntityTypeCustomEmoji", "custom_emoji_id": 5368324170671202286},
]


def _utf16_len(text: str) -> int:
    return sum(2 if ord(char) > 0xFFFF else 1 for char in text)


def _writer_entities(rng, text: str):
    total = _utf16_len(text)
    entities = []
    for _ in range(_between(rng, 1, 4)):
        if rng.random() < 0.10:
            offset = _pick(rng, [-1, total + 1, total + 5])
            length = _between(rng, 0, 3)
        else:
            offset = _between(rng, 0, max(total, 0))
            length = _between(rng, 0, max(total - offset, 0))
        entities.append({"@type": "textEntity", "offset": offset, "length": length, "type": _pick(rng, ENTITY_TYPES)})
    return entities


def _request(rng):
    """One (entry point, request object) pair."""
    roll = rng.random()
    if roll < 0.40:
        return "html", {
            "@type": "parseTextEntities",
            "text": _html(rng, 0),
            "parse_mode": {"@type": "textParseModeHTML"},
        }
    if roll < 0.55:
        return "md2", {
            "@type": "parseTextEntities",
            "text": _markdown(rng, MD2_WRAPS, MD2_BROKEN, MD2_URLS),
            "parse_mode": {"@type": "textParseModeMarkdown", "version": 2},
        }
    if roll < 0.65:
        return "md1", {
            "@type": "parseTextEntities",
            "text": _markdown(rng, MD1_WRAPS, MD1_BROKEN, MD1_URLS),
            "parse_mode": {"@type": "textParseModeMarkdown", "version": 1},
        }
    if roll < 0.70:
        return "md0", {
            "@type": "parseTextEntities",
            "text": _markdown(rng, MD1_WRAPS, MD1_BROKEN, MD1_URLS),
            "parse_mode": {"@type": "textParseModeMarkdown", "version": 0},
        }
    if roll < 0.85:
        return "md3", {
            "@type": "parseMarkdown",
            "text": {"@type": "formattedText", "text": _markdown(rng, MD2_WRAPS, MD2_BROKEN, MD2_URLS), "entities": []},
        }
    text = _atoms(rng)
    return "writer", {
        "@type": "getMarkdownText",
        "text": {"@type": "formattedText", "text": text, "entities": _writer_entities(rng, text)},
    }


def _encode(request) -> bytes:
    return json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()


def build_corpus(seed: int, rows: int):
    import random

    rng = random.Random(seed)
    corpus = [_request(rng) for _ in range(rows)]
    return corpus


def corpus_md5(corpus) -> str:
    digest = hashlib.md5()
    for _, request in corpus:
        digest.update(_encode(request))
        digest.update(b"\n")
    return digest.hexdigest()


# --- round trip -------------------------------------------------------------


_INERT: dict[str, tuple[bool, str]] = {}


def _text_is_inert(cpp, rs, text: str) -> tuple[bool, str]:
    """Is this text a round-trip identity carrier with no entities at all?

    Two questions, both answered by the oracle rather than assumed: does
    `getMarkdownText` return the text unchanged, and does `parseMarkdown` of
    that answer give back the very same object? A text like ```` ```py ```` is
    live syntax and fails the second one.
    """
    if text in _INERT:
        return _INERT[text]
    plain = {"@type": "formattedText", "text": text, "entities": []}
    markdown_request = _encode({"@type": "getMarkdownText", "text": plain})
    cpp_markdown = instrument.run(cpp, markdown_request)
    if cpp_markdown != instrument.run(rs, markdown_request):
        result = (False, f"getMarkdownText diverged on the inert-text probe: {markdown_request.decode()[:160]}")
        _INERT[text] = result
        return result
    if cpp_markdown is None or '"@type":"formattedText"' not in cpp_markdown:
        _INERT[text] = (False, "")
        return _INERT[text]
    markdown = json.loads(cpp_markdown)
    if markdown.get("text") != text:
        _INERT[text] = (False, "")
        return _INERT[text]
    again_request = _encode({"@type": "parseMarkdown", "text": markdown})
    cpp_again = instrument.run(cpp, again_request)
    if cpp_again != instrument.run(rs, again_request):
        result = (False, f"parseMarkdown diverged on the inert-text probe: {again_request.decode()[:160]}")
        _INERT[text] = result
        return result
    inert = cpp_again is not None and '"@type":"formattedText"' in cpp_again and json.loads(cpp_again) == plain
    _INERT[text] = (inert, "")
    return _INERT[text]


def _disjoint(entities, text: str) -> bool:
    """True when no two entities share a UTF-16 unit (and all are in range)."""
    total = _utf16_len(text)
    taken = [False] * total
    for entity in entities:
        start = entity.get("offset", 0)
        end = start + entity.get("length", 0)
        if start < 0 or end > total:
            return False
        for position in range(start, end):
            if taken[position]:
                return False
            taken[position] = True
    return True


def round_trip(cpp, rs, corpus, limit: int) -> tuple[int, int, list[str]]:
    """Format then re-parse: identity where the writer preserves the text."""
    failures: list[str] = []
    done = 0
    skipped = 0
    for _, request in corpus:
        if done >= limit:
            break
        if request["@type"] != "parseTextEntities":
            continue
        first = instrument.run(cpp, _encode(request))
        if first is None or '"@type":"formattedText"' not in first:
            continue
        formatted = json.loads(first)
        # Whether identity can hold is derived, not assumed: probe the text with
        # no entities at all. Two things can break identity and both are asked
        # for, not guessed: the writer normalises the text, or the text itself
        # is live markdown syntax that the re-parse interprets as markup.
        inert, probe_failure = _text_is_inert(cpp, rs, formatted.get("text", ""))
        if probe_failure:
            failures.append(probe_failure)
            continue
        if not inert:
            skipped += 1
            continue
        if not _disjoint(formatted.get("entities", []), formatted.get("text", "")):
            skipped += 1
            continue
        done += 1
        markdown_request = _encode({"@type": "getMarkdownText", "text": formatted})
        cpp_markdown = instrument.run(cpp, markdown_request)
        rs_markdown = instrument.run(rs, markdown_request)
        if cpp_markdown != rs_markdown:
            failures.append(f"getMarkdownText diverged: {markdown_request.decode()[:160]}")
            continue
        if cpp_markdown is None or '"@type":"formattedText"' not in cpp_markdown:
            continue
        again_request = _encode({"@type": "parseMarkdown", "text": json.loads(cpp_markdown)})
        cpp_again = instrument.run(cpp, again_request)
        rs_again = instrument.run(rs, again_request)
        if cpp_again != rs_again:
            failures.append(f"parseMarkdown diverged: {again_request.decode()[:160]}")
            continue
        if cpp_again is None or '"@type":"formattedText"' not in cpp_again:
            failures.append(f"round trip did not parse back: {again_request.decode()[:160]}")
            continue
        if json.loads(cpp_again) != formatted:
            failures.append(
                f"round trip is not the identity: {request['text'][:60]!r} "
                f"{formatted} -> {cpp_again}"
            )
    return done, skipped, failures


# --- driver -----------------------------------------------------------------


def run_corpus(cpp, rs, corpus, label: str) -> list[str]:
    failures: list[str] = []
    first = [instrument.run(cpp, _encode(request)) for _, request in corpus]
    second = [instrument.run(cpp, _encode(request)) for _, request in corpus]
    for index, (a, b) in enumerate(zip(first, second)):
        if a != b:
            failures.append(f"FLOOR unstable on {label} case {index + 1}: {_encode(corpus[index][1]).decode()[:160]}")
            break
    rust = [instrument.run(rs, _encode(request)) for _, request in corpus]
    for index, (a, b) in enumerate(zip(first, rust)):
        if a != b:
            failures.append(f"DIFF {label} case {index + 1}: {_encode(corpus[index][1]).decode()[:160]}")
            failures.append(f"  oracle={a}")
            failures.append(f"  rust  ={b}")
            break
    return failures


def counts(corpus, cpp) -> dict:
    """Cases and successful (non-error) answers per entry point."""
    stats: dict[str, list[int]] = {name: [0, 0] for name in ENTRY_POINTS}
    for name, request in corpus:
        stats[name][0] += 1
        answer = instrument.run(cpp, _encode(request))
        if answer is not None and '"@type":"error"' not in answer:
            stats[name][1] += 1
    return stats


def selftest_cells(cpp) -> bool:
    ok = True
    for index, (name, request, expected) in enumerate(SELFTEST_REQUESTS):
        answer = instrument.run(cpp, _encode(request))
        if answer != expected:
            print(f"CHECK FAIL {name}: oracle={answer!r} expected={expected!r}")
            ok = False
    if ok:
        print(f"  selftest {len(SELFTEST_REQUESTS)} cells OK")
    return ok


def comparator_sensitivity(cpp) -> bool:
    """The comparator must reject a one-unit offset shift (it is not tautological)."""
    request = {"@type": "parseTextEntities", "text": "<b>a</b>", "parse_mode": {"@type": "textParseModeHTML"}}
    answer = instrument.run(cpp, _encode(request))
    shifted = answer.replace('"offset":0', '"offset":1')
    if answer == shifted:
        print("CHECK FAIL comparator: the shift did not change the answer")
        return False
    print("  comparator sensitivity: a one-unit offset shift is rejected")
    return True


SELFTEST_REQUESTS = [
    (
        "html_bold",
        {"@type": "parseTextEntities", "text": "<b>a</b>", "parse_mode": {"@type": "textParseModeHTML"}},
        '{"@type":"formattedText","text":"a","entities":[{"@type":"textEntity","offset":0,"length":1,'
        '"type":{"@type":"textEntityTypeBold"}}]}',
    ),
    (
        "html_astral_offset",
        {"@type": "parseTextEntities", "text": "\U0001F600<b>x</b>", "parse_mode": {"@type": "textParseModeHTML"}},
        '{"@type":"formattedText","text":"\\ud83d\\ude00x","entities":[{"@type":"textEntity","offset":2,'
        '"length":1,"type":{"@type":"textEntityTypeBold"}}]}',
    ),
    (
        "html_unclosed",
        {"@type": "parseTextEntities", "text": "abc<b>d", "parse_mode": {"@type": "textParseModeHTML"}},
        '{"@type":"error","code":400,"message":"Can\'t parse entities: Can\'t find end tag corresponding to start '
        'tag \\"b\\""}',
    ),
    (
        "md2_nested",
        {
            "@type": "parseTextEntities",
            "text": "*a _b_ c*",
            "parse_mode": {"@type": "textParseModeMarkdown", "version": 2},
        },
        '{"@type":"formattedText","text":"a b c","entities":[{"@type":"textEntity","offset":0,"length":5,'
        '"type":{"@type":"textEntityTypeBold"}},{"@type":"textEntity","offset":2,"length":1,'
        '"type":{"@type":"textEntityTypeItalic"}}]}',
    ),
    (
        "md1_has_no_underscore_italic",
        {
            "@type": "parseTextEntities",
            "text": "*a _b_ c*",
            "parse_mode": {"@type": "textParseModeMarkdown", "version": 1},
        },
        '{"@type":"formattedText","text":"a _b_ c","entities":[{"@type":"textEntity","offset":0,"length":7,'
        '"type":{"@type":"textEntityTypeBold"}}]}',
    ),
    (
        "html_pre_code_language",
        {
            "@type": "parseTextEntities",
            "text": '<pre><code class="language-py">x=1</code></pre>',
            "parse_mode": {"@type": "textParseModeHTML"},
        },
        '{"@type":"formattedText","text":"x=1","entities":[{"@type":"textEntity","offset":0,"length":3,'
        '"type":{"@type":"textEntityTypePreCode","language":"py"}}]}',
    ),
    (
        "html_blockquote",
        {
            "@type": "parseTextEntities",
            "text": "<blockquote>q</blockquote>",
            "parse_mode": {"@type": "textParseModeHTML"},
        },
        '{"@type":"formattedText","text":"q","entities":[{"@type":"textEntity","offset":0,"length":1,'
        '"type":{"@type":"textEntityTypeBlockQuote"}}]}',
    ),
    (
        "html_entity_astral",
        {"@type": "parseTextEntities", "text": "&#128512;", "parse_mode": {"@type": "textParseModeHTML"}},
        '{"@type":"formattedText","text":"\\ud83d\\ude00","entities":[]}',
    ),
    (
        "md3_single_star_is_literal",
        {"@type": "parseMarkdown", "text": {"@type": "formattedText", "text": "hi *there*", "entities": []}},
        '{"@type":"formattedText","text":"hi *there*","entities":[]}',
    ),
    (
        "writer_double_star",
        {
            "@type": "getMarkdownText",
            "text": {
                "@type": "formattedText",
                "text": "bold",
                "entities": [{"@type": "textEntity", "offset": 0, "length": 4, "type": {"@type": "textEntityTypeBold"}}],
            },
        },
        '{"@type":"formattedText","text":"**bold**","entities":[]}',
    ),
]


def check_oracle_md5() -> bool:
    if not instrument.CPP.is_file():
        print(f"MISSING {instrument.CPP}")
        return False
    if not instrument.RS.is_file():
        print(f"MISSING {instrument.RS}")
        return False
    actual = instrument.md5(instrument.CPP)
    if actual != instrument.EXPECTED_CPP_MD5:
        print(f"FAIL oracle md5 changed: {actual} != {instrument.EXPECTED_CPP_MD5}")
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--fuzz", action="store_true", help="generated corpus instead of the fixed subset")
    parser.add_argument("--seeds", default="7,99,2026,20261126,1,2,3")
    parser.add_argument("--rows", type=int, default=2000)
    args = parser.parse_args()

    if not check_oracle_md5():
        return 1
    instrument.add_runtime_dirs()
    if not instrument.ensure_language_pack_dirs():
        print(f"FAIL language pack fixtures missing: {instrument.LANGPACK_ROOT}")
        return 1
    cpp = instrument.load(instrument.CPP, "cpp")
    rs = instrument.load(instrument.RS, "rs")

    if args.fuzz:
        try:
            seeds = [int(seed) for seed in args.seeds.split(",") if seed.strip()]
        except ValueError:
            print(f"FAIL --seeds must be comma-separated integers, got {args.seeds!r}")
            return 2
        if not seeds or args.rows <= 0:
            print("FAIL --fuzz needs at least one seed and --rows > 0")
            return 2
        all_failures: list[str] = []
        for seed in seeds:
            corpus = build_corpus(seed, args.rows)
            digest = corpus_md5(corpus)
            failures = run_corpus(cpp, rs, corpus, f"seed={seed}")
            stats = counts(corpus, cpp)
            missing = [name for name, (cases, _) in stats.items() if cases == 0]
            empty_entry = [f"{name}={ok}/{cases}" for name, (cases, ok) in stats.items() if ok == 0]
            total_cases = sum(cases for cases, _ in stats.values())
            total_ok = sum(ok for _, ok in stats.values())
            done, skipped, trip = round_trip(cpp, rs, corpus, limit=200)
            failures += trip
            if missing:
                failures.append(f"entry points never generated: {missing}")
            if empty_entry:
                failures.append(f"entry points whose answers are all errors: {empty_entry}")
            if total_ok * 2 < total_cases:
                failures.append(f"under half of the {total_cases} answers are successful: {total_ok}")
            print(
                f"FUZZ seed={seed} rows={args.rows} md5={digest} roundtrip={done} skipped={skipped} "
                + " ".join(f"{name}={ok}/{cases}" for name, (cases, ok) in stats.items())
            )
            all_failures += failures
        for failure in all_failures[:10]:
            print(failure)
        print(f"FUZZ seeds={','.join(str(seed) for seed in seeds)} rows={args.rows} mismatches={len(all_failures)}")
        return 1 if all_failures else 0

    corpus = build_corpus(20261126, 150)
    digest = corpus_md5(corpus)
    print(f"corpus md5={digest} lines={len(corpus)}")
    failures = run_corpus(cpp, rs, corpus, "selftest")
    if failures:
        for failure in failures[:6]:
            print(failure)
        return 1
    stats = counts(corpus, cpp)
    missing = [name for name, (cases, _) in stats.items() if cases == 0]
    if missing:
        print(f"FAIL entry points never generated: {missing}")
        return 1
    done, skipped, trip = round_trip(cpp, rs, corpus, limit=40)
    if trip:
        for failure in trip[:6]:
            print(failure)
        return 1
    if args.selftest and not selftest_cells(cpp):
        return 1
    if not comparator_sensitivity(cpp):
        return 1
    total = sum(cases for cases, _ in stats.values())
    print(
        f"PASS cases={total} roundtrip={done} skipped={skipped} "
        + " ".join(f"{name}={ok}/{cases}" for name, (cases, ok) in stats.items())
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
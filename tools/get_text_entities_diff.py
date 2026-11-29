"""Judge `getTextEntities` on a grammar-generated corpus: C++ oracle vs Rust.

    uv run python tools/get_text_entities_diff.py --selftest
    uv run python tools/get_text_entities_diff.py --fuzz --seeds 1,2,3 --rows 2000

Both sides are the two `tdjson` DLLs driven through `td_execute`; the loader and
the runtime directories come from `tools/tdjson_diff.py`, and the seeded
sampling / digest / A/A loop from `tools/fuzz_corpus.py`. This is the third
consumer of that scaffolding.

Criteria:

  (a) narration: every generated request is sent to both DLLs and the two
      response bytes must be identical (first divergence is printed);
  (b) FLOOR: `fuzz_corpus.run_differential` answers the whole corpus twice on
      the oracle side;
  (c) `--selftest`: ten hand-computed cells over fixed texts — the eight
      recognisers plus two offset facts (an astral symbol counts as two UTF-16
      units, and a mention shorter than 4 characters is dropped);
  (d) per-entry case counts are printed and must all be positive.

What this lane adds over `tdjson_diff`'s fixed cells is **composition and
offsets**: which recogniser wins where two triggers touch, what a trigger
preceded by a combining mark or an astral symbol reports as its offset, and
whether a trigger inside a longer word is rejected. The recognisers' own
tables (the 1448 TLDs, the card-number prefixes, the emoji list) are judged by
their own lanes, so this corpus stays on hosts and numbers those lanes proved.

Not covered: the eight `find_entities` paths reached only through
`get_formatted_text`'s error fallback (F372 notes the same gap from the
`AiComposeToneExample` side).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fuzz_corpus
import tdjson_diff as instrument

ENTRY_POINTS = ("plain", "mixed", "boundary", "pairs", "chars", "triples")

NEUTRAL = ["a", "ab", "abc", "abc def", "\U0001F600", "\u4f60", "x-y", ".", " ", "  ", "\n"]

HOSTS = ["e.com", "example.org", "a.net", "b.io", "e.co", "e.museum", "e.ru", "e.zz"]
HOST_NEAR_MISSES = ["not.a.tld", "e.e", "..e.com", "e.com.", "www.", "www.e", "https://", "http://"]
USERS = ["abcd", "abcde", "a", "ab", "abc", "x" * 20, "a_b", "A1"]
HASHTAGS = ["tag", "abc", "a", "\u6807\u7b7e", "x" * 40]
CASHTAGS = ["USD", "BTC", "A", "1INCH", "ABCDEFGH", "usd", "Usd", "ABCDEFGHI"]
COMMANDS = ["start", "a", "b_c", "1", "start@bot", "x" * 40]
CARDS = ["4111111111111111", "5555555555554444", "4276380012345678", "4111111111111112"]
TIMES = [
    "01:23",
    "0:00",
    "99:99",
    "1:2",
    "1:59",
    "1:60",
    "23:60",
    "12:34:56",
    "1:60:00",
    "99:59:59",
    "1:59:59",
    "23:60:00",
    "1:2:3",
    "1234:56",
    "12345:56",
    "-1:23",
]
TONS = [
    "EQAAAQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHx2j",
    "UQAAAQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eH0Bm",
]


def _mention(rng):
    return "@" + fuzz_corpus.pick(rng, USERS)


def _hashtag(rng):
    return "#" + fuzz_corpus.pick(rng, HASHTAGS)


def _cashtag(rng):
    return "$" + fuzz_corpus.pick(rng, CASHTAGS)


def _command(rng):
    return "/" + fuzz_corpus.pick(rng, COMMANDS)


def _url(rng):
    roll = rng.random()
    if roll < 0.45:
        return "https://" + fuzz_corpus.pick(rng, HOSTS) + fuzz_corpus.pick(rng, ["", "/", "/p", "/p?q=1", "/" + "x" * 30])
    if roll < 0.75:
        return "www." + fuzz_corpus.pick(rng, HOSTS)
    return fuzz_corpus.pick(
        rng,
        [
            "tg://resolve?domain=durov",
            "tg://resolve?domain=a",
            "tg://user?id=1",
            "tg://join?invite=abc",
            "tg://a",
            "tg://",
            "tg://?",
        ],
    )


def _email(rng):
    if rng.random() < 0.30:
        return fuzz_corpus.pick(rng, ["a@b", "@b.com", "a@b.c", "a@@b.com"])
    return fuzz_corpus.pick(rng, ["a", "user", "a.b", "x" * 20]) + "@" + fuzz_corpus.pick(rng, HOSTS)


def _phone(rng):
    """Phone-shaped text: `getTextEntities` produces no phone entity (probed)."""
    return fuzz_corpus.pick(
        rng, ["+12345678901", "+44 20 7946 0958", "+7 999 123-45-67", "+12", "tel:+12345678901"]
    )


def _adjacent(rng):
    """Two triggers glued together: the trailing-character rule decides who wins."""
    return fuzz_corpus.pick(
        rng,
        ["@#abcd", "#@abcd", "$#x", "#$x", "@$x", "/@x", "#/x", "$USD$EUR", "$USD$x", "@abcd@efgh", "#abcd#efgh"],
    )


def _bare_host(rng):
    return fuzz_corpus.pick(rng, HOST_NEAR_MISSES)


def _card(rng):
    return fuzz_corpus.pick(rng, CARDS)


def _time(rng):
    return fuzz_corpus.pick(rng, TIMES)


def _ton(rng):
    return fuzz_corpus.pick(rng, TONS)


PAIR_TOKENS = [
    "$",
    "#",
    "@",
    "/",
    "$$USD",
    "##tag",
    "$USD@ab",
    "$USD@abc",
    "$USD@a",
    "$USD@abc@def",
    "1INCH@",
    "#tag@ab",
    "$USD",
    "$a",
    "$1INCH",
    "@abcd",
    "@a",
    "#tag",
    "#a",
    "/cmd",
    "/a",
    "https://e.com",
    "www.e.com",
    "a@b.com",
    "01:23",
    "4111111111111111",
    "x",
    ".",
]
PAIR_SEPARATORS = ["", " ", "\n", "-"]
CHAR_ALPHABET = list("$#@/:. -_0123456789") + list("abcABCZ") + ["1INCH", "e.com", "www.", "https://", "tg://"]


RECOGNISERS = [
    _mention,
    _hashtag,
    _cashtag,
    _command,
    _url,
    _email,
    _card,
    _time,
    _ton,
    _phone,
    _adjacent,
    _bare_host,
]


def _request(text: str):
    return {"@type": "getTextEntities", "text": text}


def _encode(request) -> bytes:
    return json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()


def _plain(rng) -> str:
    return "".join(
        fuzz_corpus.pick(rng, NEUTRAL) for _ in range(fuzz_corpus.between(rng, 1, 4))
    ).strip() or "a"


def _mixed(rng) -> str:
    parts = []
    for _ in range(fuzz_corpus.between(rng, 1, 4)):
        if rng.random() < 0.55:
            parts.append(fuzz_corpus.pick(rng, RECOGNISERS)(rng))
        else:
            parts.append(fuzz_corpus.pick(rng, NEUTRAL))
    separator = fuzz_corpus.pick(rng, [" ", "", " ", "  ", "\n", " - "])
    return separator.join(parts)


def _boundary(rng) -> str:
    """A trigger glued to a UTF-16 stressor on either side."""
    trigger = fuzz_corpus.pick(rng, RECOGNISERS)(rng)
    stressor = fuzz_corpus.pick(rng, ["\U0001F600", "\U0001F1FA\U0001F1F8", "e\u0301", "\u2028", "\u4f60", " ", ""])
    side = rng.random()
    if side < 0.4:
        return stressor + trigger
    if side < 0.8:
        return trigger + stressor
    return stressor + trigger + stressor


def _pairs(rng) -> str:
    """Two triggers in either order, glued or separated — the trailing-rule class."""
    return (
        fuzz_corpus.pick(rng, PAIR_TOKENS)
        + fuzz_corpus.pick(rng, PAIR_SEPARATORS)
        + fuzz_corpus.pick(rng, PAIR_TOKENS)
    )


def _triples(rng) -> str:
    """Three triggers in random order with random separators — the pair sweep's successor."""
    return (
        fuzz_corpus.pick(rng, PAIR_TOKENS)
        + fuzz_corpus.pick(rng, PAIR_SEPARATORS)
        + fuzz_corpus.pick(rng, PAIR_TOKENS)
        + fuzz_corpus.pick(rng, PAIR_SEPARATORS)
        + fuzz_corpus.pick(rng, PAIR_TOKENS)
    )


def _chars(rng) -> str:
    """Character-level noise over the trigger alphabet."""
    return "".join(fuzz_corpus.pick(rng, CHAR_ALPHABET) for _ in range(fuzz_corpus.between(rng, 1, 8)))


def build_corpus(seed: int, rows: int):
    import random

    rng = random.Random(seed)
    corpus = []
    for _ in range(rows):
        roll = rng.random()
        if roll < 0.20:
            corpus.append(("plain", _plain(rng)))
        elif roll < 0.60:
            corpus.append(("mixed", _mixed(rng)))
        elif roll < 0.75:
            corpus.append(("boundary", _boundary(rng)))
        elif roll < 0.86:
            corpus.append(("pairs", _pairs(rng)))
        elif roll < 0.94:
            corpus.append(("triples", _triples(rng)))
        else:
            corpus.append(("chars", _chars(rng)))
    return corpus


def corpus_md5(corpus) -> str:
    return fuzz_corpus.corpus_md5(_encode(_request(text)) + b"\n" for _, text in corpus)


def run_corpus(cpp, rs, corpus, label: str) -> list[str]:
    payloads = [_encode(_request(text)) for _, text in corpus]
    _, floor_index, mismatch = fuzz_corpus.run_differential(
        lambda payload: instrument.run(cpp, payload),
        lambda payload: instrument.run(rs, payload),
        payloads,
    )
    failures: list[str] = []
    if floor_index is not None:
        failures.append(f"FLOOR unstable on {label} case {floor_index + 1}: {payloads[floor_index].decode()[:160]}")
    if mismatch is not None:
        index, want, got = mismatch
        failures.append(f"DIFF {label} case {index + 1}: {payloads[index].decode()[:160]}")
        failures.append(f"  oracle={want}")
        failures.append(f"  rust  ={got}")
    return failures


def counts(cpp, corpus) -> dict:
    stats: dict[str, int] = {name: 0 for name in ENTRY_POINTS}
    for name, text in corpus:
        answer = instrument.run(cpp, _encode(_request(text)))
        stats[name] += 1
        if answer is not None and '"entities":[]' not in answer:
            stats[name + "!"] = stats.get(name + "!", 0) + 1
    return stats


SELFTEST_CELLS = [
    ("@abcd", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":5,'
              '"type":{"@type":"textEntityTypeMention"}}]}'),
    ("@a", '{"@type":"textEntities","entities":[]}'),
    ("#tag", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":4,'
             '"type":{"@type":"textEntityTypeHashtag"}}]}'),
    ("$USD", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":4,'
             '"type":{"@type":"textEntityTypeCashtag"}}]}'),
    ("/start", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":6,'
               '"type":{"@type":"textEntityTypeBotCommand"}}]}'),
    ("https://e.com", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":13,'
                      '"type":{"@type":"textEntityTypeUrl"}}]}'),
    ("a@b.com", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":7,'
                '"type":{"@type":"textEntityTypeEmailAddress"}}]}'),
    ("4111111111111111", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":16,'
                         '"type":{"@type":"textEntityTypeBankCardNumber"}}]}'),
    ("01:23", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":0,"length":5,'
              '"type":{"@type":"textEntityTypeMediaTimestamp","media_timestamp":83}}]}'),
    ("\U0001F600@abcd", '{"@type":"textEntities","entities":[{"@type":"textEntity","offset":2,"length":5,'
                        '"type":{"@type":"textEntityTypeMention"}}]}'),
]


def selftest_cells(cpp) -> bool:
    ok = True
    for text, expected in SELFTEST_CELLS:
        answer = instrument.run(cpp, _encode(_request(text)))
        if answer != expected:
            print(f"CHECK FAIL {text!r}: oracle={answer!r} expected={expected!r}")
            ok = False
    if ok:
        print(f"  selftest {len(SELFTEST_CELLS)} cells OK")
    return ok


def comparator_sensitivity(cpp) -> bool:
    text = "@abcd"
    answer = instrument.run(cpp, _encode(_request(text)))
    shifted = answer.replace('"offset":0', '"offset":1')
    if answer == shifted:
        print("CHECK FAIL comparator: the shift did not change the answer")
        return False
    print("  comparator sensitivity: a one-unit offset shift is rejected")
    return True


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
            stats = counts(cpp, corpus)
            missing = [name for name in ENTRY_POINTS if stats[name] == 0]
            if missing:
                failures.append(f"entry points never generated: {missing}")
            print(
                f"FUZZ seed={seed} rows={args.rows} md5={digest} "
                + " ".join(f"{name}={stats[name]}+{stats.get(name + '!', 0)}" for name in ENTRY_POINTS)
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
    stats = counts(cpp, corpus)
    missing = [name for name in ENTRY_POINTS if stats[name] == 0]
    if missing:
        print(f"FAIL entry points never generated: {missing}")
        return 1
    if args.selftest and not selftest_cells(cpp):
        return 1
    if not comparator_sensitivity(cpp):
        return 1
    print(
        "PASS cases=" + str(len(corpus)) + " "
        + " ".join(f"{name}={stats[name]}+{stats.get(name + '!', 0)}" for name in ENTRY_POINTS)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
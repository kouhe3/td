"""Shared scaffolding for the `--fuzz` modes of the differential lanes.

The four self-checks the skill asks for a random corpus to carry are easy to
re-derive slightly differently per lane, so they live here:

  * the corpus is a function of the seed alone — `pick` and `between` sample
    from `rng.random()` only (never from `rng.choice`/`shuffle`, whose
    sequences have changed between Python versions), and `corpus_md5` prints a
    digest a reader can compare across runs;
  * the oracle's A/A floor and the first divergence against the implementation
    are found by one call, `run_differential`, which runs the oracle **twice**
    and the implementation once.

The module never prints and never exits: it returns indices and values, so each
lane keeps its own message format (and its own exit policy). The positive
control stays a manual step — re-inject a known bug and watch the lane go red.
"""

from __future__ import annotations

import hashlib


def pick(rng, items):
    return items[int(rng.random() * len(items))]


def between(rng, low, high):
    """A random int in [low, high], inclusive, from `rng.random()` alone."""
    if high <= low:
        return low
    return low + min(int(rng.random() * (high - low + 1)), high - low)


def corpus_md5(chunks) -> str:
    """The digest of the corpus bytes exactly as given, with nothing added."""
    digest = hashlib.md5()
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


def run_differential(oracle, implementation, corpus, key=None):
    """Run `oracle` twice and `implementation` once over `corpus`.

    Returns `(expected, floor_index, mismatch)`:
      * `expected[i]` is the oracle's first answer for `corpus[i]`;
      * `floor_index` is the first case whose second oracle answer differs, or
        None when the oracle is deterministic over this corpus;
      * `mismatch` is `(index, expected_value, actual_value)` for the first case
        the implementation answers differently, or None.
    An answer is whatever the callable returns — a bytes blob, a line list, a
    `(returncode, stdout, stderr)` tuple. Comparison is `!=`, so the floors are
    the same one the lanes print; pass `key` to compare only part of an answer
    (a lane whose answer carries a nondeterministic `stderr` compares `[:2]`).
    """
    if key is None:
        key = lambda answer: answer  # noqa: E731 - the identity, spelled out
    expected = [oracle(item) for item in corpus]
    floor_index = None
    for index, item in enumerate(corpus):
        if key(expected[index]) != key(oracle(item)):
            floor_index = index
            break

    mismatch = None
    for index, item in enumerate(corpus):
        actual = implementation(item)
        if key(expected[index]) != key(actual):
            mismatch = (index, expected[index], actual)
            break

    return expected, floor_index, mismatch
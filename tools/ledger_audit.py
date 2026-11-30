"""Audit the port ledger's citation gaps (round 112, reusable).

    python tools/ledger_audit.py            # every candidate: file, defs, gaps
    python tools/ledger_audit.py --strict   # only files whose every def has a call site

`port_ledger.py`'s "judged" bit is coarse: once a `.cpp` path appears in the
criteria text, *every* definition in that file whose name happens to be a word
in that text counts as judged. So writing a missing path also promotes
definitions the lanes never drove.

This script finds the files whose class name already appears in lane text (so a
lane exists) but whose `.cpp` path never does, and for each definition checks
whether any `tools/fixtures/*.cpp` has a call site (`name(`, `::name(`, `->name(`
or `.name(`). A file with no gaps is safe to cite; a file with gaps is not.

Round 112 used it to promote three files (FormattedDate, UserPrivacySetting,
PathView, +17 definitions) and to reject six others with recorded evidence --
DialogId (its peer/message getters are outside the lane), BusinessRecipients
(three object getters), SavedMessagesTopicId, BinlogEvent (`validate`),
MessageTtl's `is_empty`, SqliteConnectionSafe (`set`/`get`).

Usage notes:
  * `--strict` is a *mention* filter, not proof: a fixture may mention a name in
    a comment. Read the call site before citing a file.
  * the script only reads; it never edits the ledger or the fixtures.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import port_ledger  # noqa: E402

def fixture_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted((port_ledger.ROOT / "tools" / "fixtures").glob("*.cpp"))
    )


def called_names(text: str) -> set[str]:
    """Every identifier that is followed by `(` somewhere in the fixtures
    (`name(`, `::name(`, `->name(` and `.name(` all collapse to this)."""
    return set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", text))


def gaps(item: dict, called: set[str]) -> list[str]:
    return [
        f"{definition['name']}@{definition['start']}"
        for definition in item["definitions"]
        if definition["name"] not in called
    ]


def candidate_files(ledger: dict, words: set[str]) -> list[tuple[str, dict]]:
    found = []
    for name, item in ledger["files"].items():
        if item["cited"]:
            continue
        if Path(name).stem not in words:
            continue
        if not any(definition["name"] in words for definition in item["definitions"]):
            continue
        found.append((name, item))
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    ledger = port_ledger.build()
    called = called_names(fixture_text())
    words = set(port_ledger.NAME_RE.findall(port_ledger.judge_text()))

    rows = []
    for name, item in candidate_files(ledger, words):
        missing = gaps(item, called)
        rows.append((name, len(item["definitions"]), missing))

    rows.sort(key=lambda row: (len(row[2]) != 0, -row[1], row[0]))
    shown = [row for row in rows if not args.strict or not row[2]]
    print(f"candidates={len(rows)} shown={len(shown)}")
    for name, total, missing in shown:
        verdict = "CLEAN(mention)" if not missing else "gaps: " + ", ".join(missing)
        print(f"  {total:3d} defs  {name}  -> {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
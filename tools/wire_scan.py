"""Census the `store`/`parse` templates in `td/telegram/*.hpp` (F481).

    uv run python tools/wire_scan.py                  # the table
    uv run python tools/wire_scan.py --screen         # + one g++ per class
    uv run python tools/wire_scan.py --screen --limit 8 --jobs 2

Each definition is attributed to its **qualified class** (`MediaArea::GeoPointAddress`),
not to the file: 24 of the 108 headers that contain a `store`/`parse` template
define it for a class the file is not named after (`PhotoSize.hpp` carries
`PhotoSizeType`, and so on), so a file-level scan over-counts the drivable face.

`--screen` is the cheap decision procedure from F477: a TU that only includes the
header and explicitly instantiates

    template void Cls::store<td::TlStorerUnsafe>(td::TlStorerUnsafe &) const;
    template void Cls::parse<Shim>(Shim &);

with `struct Shim : td::TlParser { int32 version() const { return 1000; } }` is
compiled with `g++ -fsyntax-only`. It fails exactly when the instantiation graph
reaches `context()`/`G()` or a non-template storer/parser signature.

Statuses:
  ok         the template instantiates with a bare storer/parser
  context    the first error is `no member named 'context'` (F477 cause 1)
  other      anything else; the first error line is printed

`ok` says nothing about drivability: the class still needs a way to build inputs
without a live `Td` (that is what each lane's probe is for). The `hint` column
marks bodies that mention `context()`/`G()` directly — necessary, not sufficient,
because a nested type can drag `context()` in (this is how `ChatTheme` is blocked
while its own body looks clean).

`work/wire_scan/` holds the generated TUs; `/work/` is gitignored.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MSYS_BIN = "C:/msys64/ucrt64/bin"
GXX = Path(MSYS_BIN) / "g++.exe"
WORK = REPO / "work" / "wire_scan"

FLAGS = [
    "-std=c++17",
    "-fsyntax-only",
    "-fno-exceptions",
    "-fno-rtti",
    "-I",
    str(REPO),
    "-I",
    str(REPO / "td/generate/auto"),
    "-I",
    str(REPO / "tdutils"),
    "-I",
    str(REPO / "tdactor"),
    "-I",
    str(REPO / "tdnet"),
    "-I",
    str(REPO / "tddb"),
    "-I",
    str(REPO / "tdmtproto"),
    "-I",
    "C:/projects/td/.td-build/tdutils",
]

# `template <class T> <ret> Cls::store(T &)` / `Cls::parse(T &)`; the return type
# is skipped without swallowing a second statement.
DEF = re.compile(
    r"template\s*<\s*(?:class|typename)\s+(\w+)\s*>\s*"
    r"[^;{}()]{0,200}?\b([A-Za-z_]\w*(?:::[A-Za-z_]\w+)*)::(store|parse)\s*\(\s*\1\s*&"
)


def body_of(text: str, start: int) -> str:
    open_brace = text.find("{", start)
    if open_brace < 0:
        return ""
    depth = 0
    for index in range(open_brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace : index + 1]
    return text[open_brace:]


def census() -> dict[str, dict]:
    classes: dict[str, dict] = {}
    for path in sorted((REPO / "td/telegram").glob("*.hpp")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in DEF.finditer(text):
            name = match.group(2)
            kind = match.group(3)
            body = body_of(text, match.end())
            entry = classes.setdefault(
                name,
                {"class": name, "header": path.name, "store": 0, "parse": 0, "hint": False},
            )
            entry[kind] += len(body)
            if "context()" in body or "G()" in body:
                entry["hint"] = True
    return classes


def tu_text(entry: dict) -> str:
    cls = entry["class"]
    return (
        f'#include "td/telegram/{entry["header"]}"\n'
        '#include "td/utils/tl_helpers.h"\n'
        "struct Shim : td::TlParser { td::int32 version() const { return 1000; } };\n"
        f"template void td::{cls}::store<td::TlStorerUnsafe>(td::TlStorerUnsafe &) const;\n"
        f"template void td::{cls}::parse<Shim>(Shim &);\n"
    )


def screen_one(entry: dict, env: dict) -> tuple[str, str, str]:
    WORK.mkdir(parents=True, exist_ok=True)
    tu = WORK / (entry["class"].replace("::", "__") + ".cpp")
    tu.write_text(tu_text(entry), encoding="utf-8")
    # `subprocess` resolves the program through the *parent* PATH on Windows, so
    # the msys prefix in `env` is not enough to find `g++`.
    gxx = str(GXX) if GXX.exists() else "g++"
    try:
        proc = subprocess.run(
            [gxx, *FLAGS, str(tu)], capture_output=True, text=True, errors="replace", env=env, timeout=120
        )
    except subprocess.TimeoutExpired:
        return "timeout", "g++ did not finish in 120s", str(tu)
    if proc.returncode == 0:
        return "ok", "", ""
    first = next((line for line in proc.stderr.splitlines() if "error: " in line), proc.stderr.strip())
    status = "context" if "has no member named 'context'" in first else "other"
    message = first.split("error: ", 1)[-1]
    return status, message, str(tu)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--screen", action="store_true", help="compile one TU per class")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0, help="cap the number screened")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    classes = census()
    entries = [entry for entry in classes.values() if entry["store"] and entry["parse"]]
    entries.sort(key=lambda entry: entry["class"])

    results: dict[str, list[str]] = {}
    if args.screen:
        targets = entries[: args.limit] if args.limit else entries
        env = dict(os.environ)
        env["PATH"] = MSYS_BIN + ";" + env.get("PATH", "")

        def run(entry: dict) -> tuple[str, str, str, str]:
            status, message, tu = screen_one(entry, env)
            return entry["class"], status, message, tu

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for cls, status, message, _ in pool.map(run, targets):
                results[cls] = [status, message]

    if args.json:
        payload = [
            {**entry, "status": results.get(entry["class"], ["", ""])[0],
             "error": results.get(entry["class"], ["", ""])[1]}
            for entry in entries
        ]
        print(json.dumps(payload, indent=1))
        return 0

    print(f"{'status':8s} {'class':38s} {'header':30s} {'store':>6s} {'parse':>6s} hint")
    for entry in entries:
        status, message = results.get(entry["class"], ["-", ""])
        print(
            f"{status:8s} {entry['class']:38s} {entry['header']:30s} "
            f"{entry['store']:6d} {entry['parse']:6d} {'yes' if entry['hint'] else 'no'}"
            + (f"  {message}" if message else "")
        )
    if not args.screen:
        print(f"\n{len(entries)} classes; run --screen to instantiate them.")
    else:
        counts: dict[str, int] = {}
        for status, _ in results.values():
            counts[status] = counts.get(status, 0) + 1
        print(f"\n{len(results)} screened: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
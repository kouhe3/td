"""Judge `td/telegram/BusinessChatLink.{h,cpp}`: C++ oracle vs Rust.

    uv run python tools/business_chat_link_diff.py
    uv run python tools/business_chat_link_diff.py --selftest

The oracle is `tools/fixtures/business_chat_link_probe.cpp` over `libtdcore.a`
(no `Td`, no actor). Both classes of the file are judged:

  * `BusinessChatLink`: the constructor, `is_valid`, the object getter and
    `operator<<`;
  * `BusinessChatLinks`: the constructor's invalid-link filtering, the object
    getter and the generic vector printer.

Criteria:

  (a) narration line by line over four fixed cases: empty/non-empty links with
      every text shape (empty, whitespace-only, trailing space, six entity
      kinds, nested), `is_valid` edges, object ids and the entity-type mapping,
      and the list constructor's filtering with mixed valid/invalid entries;
  (b) FLOOR: a second oracle run prints the same lines;
  (c) no abort pair: no judged path has a `CHECK`/`UNREACHABLE`;
  (d) `--selftest`: hand-pinned cells plus three derived predictions over every
      row -- validity is `!link.empty()`, the printer is `[link title views]`
      with no text, and the list keeps exactly the valid links in order.

Unmeasured (printed below): a null wire pointer (UB), entity kinds outside the
six the shared grammar builds, and `get_message_text`'s `find_entities`
fallback (the shared gap, kept out of the corpus).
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
DEFAULT_CPP = "C:/projects/td/.td-probe/business_chat_link_probe.exe"
DEFAULT_RS = REPO / "rust/target/x86_64-pc-windows-gnu/release/business_chat_link_probe.exe"
WORK = REPO / "work" / "business_chat_link"

LINK_SPECS = [
    # (link, text, entities, title, views)
    ("68656c6c6f", "-", "-", "7469", "5"),
    ("-", "68656c6c6f", "-", "7469", "5"),
    ("-", "-", "-", "-", "0"),
    ("61", "-", "-", "-", "0"),
    ("68656c6c6f", "68656c6c6f", "bold:0:3", "7469", "0"),
    ("68656c6c6f", "68656c6c6f", "bold:0:3,italic:1:2", "7469", "-7"),
    ("68656c6c6f", "616263", "code:0:1,italic:1:2", "7469", "-2147483648"),
    ("68656c6c6f", "616263", "-", "7469", "2147483647"),
    ("68656c6c6f", "202020", "-", "7469", "1"),
    ("68656c6c6f", "686920", "-", "7469", "1"),
    ("68656c6c6f", "-", "bold:0:3", "-", "1"),
    ("00ff", "00ff", "-", "00ff", "1"),
]

LINKS_SPECS = [
    # comma-separated `l;t;e;ti;v` entries
    "68656c6c6f;68656c6c6f;bold:0:3;7469;5,-;78;-;-;2,646566;79;-;-;-3",
    "61;62;-;63;4,64;65;-;66;7",
    "-;-;-;-;1",
    "61;-;-;-;1",
    "61;-;-;-;1,-;-;-;-;2,62;-;-;-;3",
]

CASES = [
    ("link", ["link " + " ".join(spec) for spec in LINK_SPECS]),
    ("links", ["links " + spec for spec in LINKS_SPECS]),
    ("linksnull", ["linksnull"]),
    ("skips", ["# comment", "", "   # indented", "link 61 - - - 1", "", "linksnull"]),
]

EXPECTED_ROWS = {"link": 12, "links": 5, "linksnull": 1, "skips": 2}

# Three derived predictions over every row, not single cells.
DERIVED_CELLS = 3

SELFTEST_CELLS = [
    (
        "link",
        0,
        "link valid=1 print=5b68656c6c6f20746920355d obj=-1902539901 olink=68656c6c6f "
        "otext=- oent=0 otypes=- otitle=7469 oviews=5",
    ),
    (
        "link",
        1,
        "link valid=0 print=5b20746920355d obj=-1902539901 olink=- otext=68656c6c6f "
        "oent=0 otypes=- otitle=7469 oviews=5",
    ),
    (
        "link",
        5,
        "link valid=1 print=5b68656c6c6f207469202d375d obj=-1902539901 olink=68656c6c6f "
        "otext=68656c6c6f oent=3 otypes=-1128210000:0:1,-1128210000:1:2,-118253987:1:2 otitle=7469 oviews=-7",
    ),
    (
        "links",
        1,
        "links print=7b5b61206320345d2c205b64206620375d7d objn=2 olinks=61,64",
    ),
    ("linksnull", 0, "linksnull print=7b7d objn=0"),
]

UNMEASURED = [
    "wire_null: the constructors dereference the pointer (UB)",
    "entity_kinds: only the six the shared grammar builds",
    "find_entities_fallback: get_message_text's error fallback re-scans the text",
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


def expected_print(link: str, title: str, views: str) -> str:
    raw = b"[" + bytes.fromhex("" if link == "-" else link) + b" " + bytes.fromhex(
        "" if title == "-" else title
    ) + b" " + views.encode() + b"]"
    return "-" if not raw else raw.hex()


def entry_parts(entry: str):
    parts = entry.split(";")
    if len(parts) != 5:
        raise ValueError(entry)
    return parts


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

    # Prediction 1 + 2: validity is !link.empty() and the printer is
    # `[link title views]` with no text.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("link", []), LINK_SPECS)):
        link, text, _entities, title, views = spec
        if field(row, "valid") != ("0" if link == "-" else "1"):
            print(f"CHECK FAIL link[{index}]: validity is not !link.empty() {row!r}")
            ok = False
        if field(row, "print") != expected_print(link, title, views):
            print(f"CHECK FAIL link[{index}]: print is not [link title views] {row!r}")
            ok = False

    # Prediction 3: the list keeps exactly the valid links, in order.
    for index, (row, spec) in enumerate(zip(cpp_lines.get("links", []), LINKS_SPECS)):
        entries = [entry_parts(entry) for entry in spec.split(",")]
        valid = [entry for entry in entries if entry[0] != "-"]
        if field(row, "objn") != str(len(valid)):
            print(f"CHECK FAIL links[{index}]: objn is not the valid count {row!r}")
            ok = False
        if field(row, "olinks") != (",".join(entry[0] for entry in valid) or "-"):
            print(f"CHECK FAIL links[{index}]: olinks is not the valid links {row!r}")
            ok = False

    if ok:
        print(f"  selftest {len(SELFTEST_CELLS) + DERIVED_CELLS} cells OK")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=DEFAULT_CPP)
    parser.add_argument("--rs", default=str(DEFAULT_RS))
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()

    for path in (args.cpp, args.rs):
        if not Path(path).exists():
            print(f"MISSING {path}")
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

    elapsed = time.time() - started
    print(f"PASS cases={len(CASES)} checks=0 lines={total_lines} elapsed={elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
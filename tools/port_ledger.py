"""Ledger of TDLib's C++ definitions: which ones a lane already judges.

命令:
    python tools/port_ledger.py build            # 重写 docs/port-ledger.json 与 .md
    python tools/port_ledger.py check            # 与入库快照不一致就红（门禁用）
    python tools/port_ledger.py stats [--top N]  # 每个文件：定义数 / 已判 / 占比
    python tools/port_ledger.py where <name>     # 这个名字被谁判、哪个 fact 引用
    python tools/port_ledger.py unjudged [--pure] [--max-lines N] [--top N]

口径（写死在这里，改口径就是改这个文件）:
    **分母** = `td/`、`tddb/`、`tdutils/` 下 `.cpp` 里的**函数定义**（不含 `auto/` 与 vendored
    `sqlite/`）：自由函数 + 类外定义的成员函数。头文件里的 inline 定义不计（注释里说明）。
    **已判** = 该定义所在的 `.cpp` 路径出现在 `docs/facts.md`、`docs/coverage-domain.md` 或
    `tools/*.py`、`tools/fixtures/*.cpp` 里，**且**这个函数名在上述文本里以整词出现。
    这是**上界**：名字撞车（`get`、`is_valid`）会误判为已判，所以它只能说「最多这么多」。

    「纯面」= 同目录文件里不出现 `G()` / `Global.h` / `Td::Td`——可直接链接静态库驱动。

    **粒度**：文件一旦被引用，同文件里所有「名字在词表出现」的定义都算已判，哪怕本次并没有驱动它。
    所以补路径前必须逐个确认该文件的**每个**定义都被驱动过（round 112 的复核：48 个候选里只有三个
    可以诚实补，其余都带着未驱动的定义）。

    **改了 `docs/facts.md` 或 `docs/coverage-domain.md` 之后必须重跑 `build`**：这两份文档本身是判据来源，
    写进一条新事实就可能让某个定义从「未判」变「已判」（实测：round 97 的结清行把 `td/telegram/AiComposeTone.cpp`
    变成被引用文件，已判数 413 → 417）。`check` 会在门禁里抓到这个漂移。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER_MD = ROOT / "docs" / "port-ledger.md"

SOURCE_ROOTS = ["td", "tddb", "tdutils"]
SKIP_DIRS = {"auto", "sqlite", ".git", "test", "benchmark"}

# 判据来源：这些文本里出现「路径 + 名字」就算判过
JUDGE_TEXT_FILES = ["docs/facts.md", "docs/coverage-domain.md"]
JUDGE_TEXT_GLOBS = ["tools/*.py", "tools/fixtures/*.cpp"]

NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# 块头以这些词开头就不是函数定义（控制语句、其它块）
BLOCK_KEYWORDS = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "return",
    "sizeof",
    "throw",
    "do",
    "else",
    "try",
    "using",
    "typedef",
    "template",
    "static_assert",
    "namespace",
    "class",
    "struct",
    "union",
    "enum",
}
IDENT_TAIL = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*$")


def strip_noise(text: str) -> str:
    """把注释、字符串、字符字面量替换成空白，保持字节偏移与行号不变。"""
    out = list(text)
    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char == "/" and index + 1 < size and text[index + 1] == "/":
            while index < size and text[index] != "\n":
                out[index] = " "
                index += 1
        elif char == "/" and index + 1 < size and text[index + 1] == "*":
            out[index] = " "
            out[index + 1] = " "
            index += 2
            while index + 1 < size and not (text[index] == "*" and text[index + 1] == "/"):
                if text[index] != "\n":
                    out[index] = " "
                index += 1
            if index + 1 < size:
                out[index] = " "
                out[index + 1] = " "
                index += 2
        elif char in "\"'":
            quote = char
            out[index] = " "
            index += 1
            while index < size:
                if text[index] == "\\":
                    out[index] = " "
                    if index + 1 < size and text[index + 1] != "\n":
                        out[index + 1] = " "
                    index += 2
                    continue
                if text[index] == quote:
                    out[index] = " "
                    index += 1
                    break
                if text[index] != "\n":
                    out[index] = " "
                index += 1
        else:
            index += 1
    return "".join(out)


def classify_head(head: str) -> str:
    """块头是什么：namespace / class / other。"""
    head = head.strip()
    if re.search(r"\bnamespace\b", head):
        return "namespace"
    if re.search(r"\b(class|struct|union)\b\s*[\w:<>, ]*\s*$", head) or re.search(
        r"\b(class|struct|union)\b[^;]*$", head
    ):
        return "class"
    return "other"


def parse_head(head: str):
    """从一个块头里取出 (class, name)；不是函数定义就返回 None。"""
    head = head.strip()
    if not head or "(" not in head:
        return None
    # 丢掉模板参数与属性
    head = re.sub(r"\[\[[^\]]*\]\]", " ", head)
    head = re.sub(r"\b(?:static|inline|constexpr|virtual|explicit|extern|friend|TD_API|const|noexcept|override|final)\b", " ", head)
    open_paren = head.find("(")
    before = head[:open_paren]
    first_word = NAME_RE.search(head)
    if first_word is not None and first_word.group(0) in BLOCK_KEYWORDS:
        return None
    match = IDENT_TAIL.search(before)
    if match is None:
        return None
    name = match.group(1)
    prefix = before[: match.start()].rstrip()
    if prefix.endswith("::"):
        owner = IDENT_TAIL.search(prefix[:-2])
        return (owner.group(1) if owner else "", name)
    if prefix and (prefix[-1].isalnum() or prefix[-1] in "_>"):
        return ("", name)
    return None


def extract_definitions(path: Path):
    """返回该 .cpp 里所有函数定义：(owner, name, start_line, end_line)。"""
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = strip_noise(raw)
    definitions = []
    stack: list[str] = []
    head_start = 0
    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char == "{" or char == "}":
            if char == "}":
                if stack:
                    kind = stack.pop()
                    if kind == "function":
                        definitions[-1][3] = raw.count("\n", 0, index) + 1
            else:
                head = text[head_start:index]
                kind = classify_head(head)
                parsed = parse_head(head) if kind == "other" else None
                inner = [k for k in stack if k in ("function", "class")]
                if parsed is not None and not inner:
                    owner, name = parsed
                    lines_before = raw.count("\n", 0, index)
                    head_abs = head_start + (len(head) - len(head.lstrip()))
                    definitions.append([owner, name, raw.count("\n", 0, head_abs) + 1, lines_before + 1])
                    stack.append("function")
                else:
                    stack.append(kind)
            head_start = index + 1
        elif char == ";":
            head_start = index + 1
        index += 1
    return definitions


def iter_sources():
    for root_name in SOURCE_ROOTS:
        root = ROOT / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.cpp")):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            yield path


def judge_text() -> str:
    parts = []
    for name in JUDGE_TEXT_FILES:
        path = ROOT / name
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8", errors="replace"))
    for pattern in JUDGE_TEXT_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file():
                parts.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def is_pure(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return not ("G()" in text or "Global.h" in text or "Td::Td" in text)


def build() -> dict:
    judged_text = judge_text()
    cited_paths = set()
    for match in re.finditer(r"((?:td|tddb|tdutils|tdactor|tdnet)/[A-Za-z0-9_/]+\.cpp)", judged_text):
        cited_paths.add(match.group(1))
    words = set(NAME_RE.findall(judged_text))

    files = {}
    for path in iter_sources():
        relative = path.relative_to(ROOT).as_posix()
        definitions = extract_definitions(path)
        if not definitions:
            continue
        cited = relative in cited_paths
        entries = []
        for owner, name, start, end in definitions:
            judged = cited and name in words
            entries.append(
                {
                    "name": name,
                    "owner": owner,
                    "start": start,
                    "end": end,
                    "lines": end - start + 1,
                    "judged": judged,
                }
            )
        files[relative] = {
            "pure": is_pure(path),
            "cited": cited,
            "definitions": entries,
        }
    total = sum(len(item["definitions"]) for item in files.values())
    judged = sum(1 for item in files.values() for entry in item["definitions"] if entry["judged"])
    judged_lines = sum(entry["lines"] for item in files.values() for entry in item["definitions"] if entry["judged"])
    total_lines = sum(entry["lines"] for item in files.values() for entry in item["definitions"])
    return {
        "schema": 1,
        "source_roots": SOURCE_ROOTS,
        "files": files,
        "totals": {
            "files": len(files),
            "definitions": total,
            "judged": judged,
            "judged_lines": judged_lines,
            "definition_lines": total_lines,
        },
    }


def render_markdown(ledger: dict) -> str:
    totals = ledger["totals"]
    lines = [
        "# Port ledger — TDLib 的 C++ 定义与已判面",
        "",
        "> **由 `python tools/port_ledger.py build` 生成，不要手改。** `--check` 在门禁里重算一遍并与本文逐行比对。",
        "",
        "口径：分母是 `td/`、`tddb/`、`tdutils/` 下 `.cpp` 里的**函数定义**（去掉 `auto/` 与 vendored "
        "`sqlite/`；头文件里的 inline 定义不计）。「已判」= 所在 `.cpp` 被 facts/coverage/tools 引用，"
        "**且**函数名在同一批文本里以整词出现——这是**上界**，名字撞车（`get`、`is_valid`）会误算。",
        "",
        "## 总量",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 文件 | {totals['files']} |",
        f"| 函数定义 | {totals['definitions']} |",
        f"| 已判（上界） | {totals['judged']}（{percent(totals['judged'], totals['definitions'])}） |",
        f"| 定义行数 | {totals['definition_lines']} |",
        f"| 已判定义行数（上界） | {totals['judged_lines']}（{percent(totals['judged_lines'], totals['definition_lines'])}） |",
        "",
        "## 已判过的文件",
        "",
        "| 文件 | 定义 | 已判 | 占比 |",
        "|---|---:|---:|---:|",
    ]
    cited = [(name, item) for name, item in ledger["files"].items() if item["cited"]]
    cited.sort(key=lambda pair: (-len(pair[1]["definitions"]), pair[0]))
    for name, item in cited:
        done = sum(1 for entry in item["definitions"] if entry["judged"])
        lines.append(f"| `{name}` | {len(item['definitions'])} | {done} | {percent(done, len(item['definitions']))} |")
    lines += ["", "## 未判的文件（按定义数从多到少，纯面加 ☆）", "", "| 文件 | 定义 | 纯面 |", "|---|---:|---|"]
    unjudged = [(name, item) for name, item in ledger["files"].items() if not item["cited"]]
    unjudged.sort(key=lambda pair: (-len(pair[1]["definitions"]), pair[0]))
    for name, item in unjudged[:80]:
        lines.append(f"| `{name}` | {len(item['definitions'])} | {'☆' if item['pure'] else ''} |")
    if len(unjudged) > 80:
        lines.append(f"| … 另有 {len(unjudged) - 80} 个 | | |")
    lines += ["", f"未判文件共 {len(unjudged)} 个；已判文件 {len(cited)} 个。", ""]
    return "\n".join(lines)


def percent(part: int, whole: int) -> str:
    if whole == 0:
        return "—"
    return f"{part * 100.0 / whole:.1f}%"


def write_outputs(ledger: dict) -> None:
    LEDGER_MD.write_text(render_markdown(ledger), encoding="utf-8", newline="\n")


def check() -> int:
    if not LEDGER_MD.is_file():
        print(f"MISSING {LEDGER_MD.relative_to(ROOT)} — run `python tools/port_ledger.py build`")
        return 1
    ledger = build()
    fresh = render_markdown(ledger)
    committed = LEDGER_MD.read_text(encoding="utf-8")
    if fresh == committed:
        totals = ledger["totals"]
        print(
            f"PASS definitions={totals['definitions']} judged={totals['judged']} "
            f"files={totals['files']} ({percent(totals['judged'], totals['definitions'])})"
        )
        return 0
    old_lines = committed.splitlines()
    new_lines = fresh.splitlines()
    shown = 0
    for index in range(max(len(old_lines), len(new_lines))):
        old = old_lines[index] if index < len(old_lines) else "<missing>"
        new = new_lines[index] if index < len(new_lines) else "<missing>"
        if old == new:
            continue
        print(f"DRIFT line {index + 1}: committed={old!r} fresh={new!r}")
        shown += 1
        if shown >= 10:
            print("… more differences suppressed")
            break
    print("FAIL ledger is stale — run `python tools/port_ledger.py build`")
    return 1


def stats(top: int) -> int:
    ledger = build()
    totals = ledger["totals"]
    print(
        f"files={totals['files']} definitions={totals['definitions']} judged={totals['judged']} "
        f"({percent(totals['judged'], totals['definitions'])}) "
        f"lines={totals['definition_lines']} judged_lines={totals['judged_lines']}"
    )
    rows = sorted(ledger["files"].items(), key=lambda pair: -len(pair[1]["definitions"]))
    for name, item in rows[:top]:
        done = sum(1 for entry in item["definitions"] if entry["judged"])
        print(f"  {done:4d}/{len(item['definitions']):4d}  {'cite' if item['cited'] else '    '}  {name}")
    return 0


def where(name: str) -> int:
    ledger = build()
    hits = 0
    for file_name, item in ledger["files"].items():
        for entry in item["definitions"]:
            if entry["name"] != name:
                continue
            hits += 1
            owner = f"{entry['owner']}::" if entry["owner"] else ""
            print(
                f"{file_name}:{entry['start']}-{entry['end']}  {owner}{entry['name']}  "
                f"judged={'yes' if entry['judged'] else 'no'}  cited={'yes' if item['cited'] else 'no'}"
            )
    if hits == 0:
        print(f"No definition named {name!r} in the ledger")
        return 1
    return 0


def unjudged(pure_only: bool, max_lines: int, min_lines: int, top: int) -> int:
    ledger = build()
    rows = []
    for file_name, item in ledger["files"].items():
        if pure_only and not item["pure"]:
            continue
        for entry in item["definitions"]:
            if entry["judged"]:
                continue
            if entry["lines"] > max_lines or entry["lines"] < min_lines:
                continue
            owner = f"{entry['owner']}::" if entry["owner"] else ""
            rows.append((entry["lines"], file_name, entry["start"], f"{owner}{entry['name']}", item["pure"]))
    rows.sort()
    print(f"unjudged candidate definitions: {len(rows)} (pure={pure_only} lines={min_lines}..{max_lines})")
    for lines_count, file_name, start, symbol, is_pure_flag in rows[:top]:
        print(f"  {lines_count:4d} lines  {file_name}:{start}  {symbol}  {'☆' if is_pure_flag else ''}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build")
    sub.add_parser("check")
    stats_parser = sub.add_parser("stats")
    stats_parser.add_argument("--top", type=int, default=20)
    where_parser = sub.add_parser("where")
    where_parser.add_argument("name")
    unjudged_parser = sub.add_parser("unjudged")
    unjudged_parser.add_argument("--pure", action="store_true")
    unjudged_parser.add_argument("--max-lines", type=int, default=200)
    unjudged_parser.add_argument("--min-lines", type=int, default=5)
    unjudged_parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args(argv)

    if args.command == "build":
        ledger = build()
        write_outputs(ledger)
        totals = ledger["totals"]
        print(
            f"wrote docs/port-ledger.md: "
            f"definitions={totals['definitions']} judged={totals['judged']} "
            f"({percent(totals['judged'], totals['definitions'])}) files={totals['files']}"
        )
        return 0
    if args.command == "check":
        return check()
    if args.command == "stats":
        return stats(args.top)
    if args.command == "where":
        return where(args.name)
    if args.command == "unjudged":
        return unjudged(args.pure, args.max_lines, args.min_lines, args.top)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
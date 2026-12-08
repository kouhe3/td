"""Rebuild every `*_probe.exe` under `.td-probe/` with one canonical g++ command.

    uv run python tools/rebuild_probes.py            # build every required probe
    uv run python tools/rebuild_probes.py --jobs 8
    uv run python tools/rebuild_probes.py --only foo,bar_probe

The set of probes is the `C:/projects/td/.td-probe/*.exe` paths each
`tools/*_diff.py` expects; each maps to `tools/fixtures/<stem>.cpp`. Every probe
is one translation unit linked against the `tdjson` static libs in `.td-build`,
so a single canonical command covers all of them (the per-fixture header notes are
prose and have drifted: `<repo>` placeholders, bare `-o name`, missing include
dirs). Requires `C:/msys64/{ucrt64,usr}/bin` on PATH and a built `.td-build`.

Flags mirror the historical working line: `-fno-access-control` (probes touch
private fields), `-Wl,--allow-multiple-definition` (some probes pull duplicate
symbols from the static archives), `--start-group/--end-group` (order-free link).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tools" / "fixtures"
BUILD = REPO / ".td-build"
PROBE_DIR = REPO / ".td-probe"
GXX = "C:/msys64/ucrt64/bin/g++.exe"

INCLUDES = [
    "-I", ".",
    "-I", "td/generate/auto",
    "-I", "tdutils",
    "-I", "tdactor",
    "-I", "tdnet",
    "-I", "tddb",
    "-I", str(BUILD / "tdutils"),
]

LIBS = [
    BUILD / "libtdcore.a",
    BUILD / "libtdapi.a",
    BUILD / "libtdmtproto.a",
    BUILD / "tdnet/libtdnet.a",
    BUILD / "tdtl/libtdtl.a",
    BUILD / "tde2e/libtde2e.a",
    BUILD / "tddb/libtddb.a",
    BUILD / "sqlite/libtdsqlite.a",
    BUILD / "tdutils/libtdutils.a",
    BUILD / "tdactor/libtdactor.a",
    BUILD / "libtdjson_private.a",
    BUILD / "libtdclient.a",
]

SYSTEM_LIBS = [
    "-lssl", "-lcrypto", "-lz", "-lws2_32", "-lpsapi", "-lcrypt32", "-lsecur32",
    "-lmswsock", "-liphlpapi", "-ldnsapi",
]

EXE_RE = re.compile(r"C:/projects/td/\.td-probe/([A-Za-z0-9_]+\.exe)")


def required_exes() -> set[str]:
    exes: set[str] = set()
    for diff in sorted((REPO / "tools").glob("*_diff.py")):
        exes.update(EXE_RE.findall(diff.read_text(encoding="utf-8", errors="replace")))
    return exes


def build_one(exe: str, env: dict) -> tuple[str, int, str]:
    fixture = FIXTURES / (exe[: -len(".exe")] + ".cpp")
    if not fixture.is_file():
        return exe, 2, "missing fixture"
    command = [
        GXX, "-std=c++17", "-O2", "-fno-exceptions", "-fno-rtti", "-fno-access-control",
        *INCLUDES,
        str(fixture),
        "-Wl,--allow-multiple-definition", "-Wl,--start-group", *map(str, LIBS), "-Wl,--end-group",
        *SYSTEM_LIBS,
        "-o", str(PROBE_DIR / exe),
    ]
    proc = subprocess.run(command, cwd=REPO, env=env, capture_output=True, text=True, errors="replace")
    return exe, proc.returncode, (proc.stderr or proc.stdout).strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--only", default="")
    args = parser.parse_args()

    exes = sorted(required_exes())
    if args.only:
        wanted = {name if name.endswith(".exe") else name + ".exe" for name in args.only.split(",")}
        exes = [exe for exe in exes if exe in wanted]
    PROBE_DIR.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PATH"] = "C:/msys64/ucrt64/bin;C:/msys64/usr/bin;" + env.get("PATH", "")

    ok = fail = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for exe, code, message in pool.map(lambda e: build_one(e, env), exes):
            if code == 0:
                ok += 1
                print(f"OK   {exe}")
            else:
                fail += 1
                print(f"FAIL {exe} rc={code} {message[:300]}")
    print(f"probes ok={ok} fail={fail} total={len(exes)}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
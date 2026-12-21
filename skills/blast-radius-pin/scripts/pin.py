#!/usr/bin/env python3
"""Pre-edit symbol signature, caller blast-radius, and exemplar verifier (stdlib only)."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".svn", ".scratch", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", "target"}
SYMBOL_CHARS = r"A-Za-z0-9_$-"
DEF_PREFIX_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:pub(?:\([^)]*\))?\s+)?"
    r"(?:def|class|function|fn|struct|enum|trait|interface|type|const|let|var)\b"
)


def refuse(reason: str, **extra: object) -> None:
    print(json.dumps({"passed": False, "error": reason, **extra}, indent=2, sort_keys=True))
    raise SystemExit(2)


def emit(payload: dict, code: int = 0) -> int:
    print(json.dumps(payload, indent=2, sort_keys=True))
    return code


def resolve_root(raw_root: str) -> Path:
    root = Path(raw_root).resolve()
    if not root.is_dir():
        refuse(f"repository directory not found: {raw_root}")
    return root


def symbol_regex(symbol: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{SYMBOL_CHARS}]){re.escape(symbol)}(?![{SYMBOL_CHARS}])")


def within_root(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root)
    except OSError:
        return False


def iter_repo_files(root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=str(root),
        text=True,
        capture_output=True,
    )
    if proc.returncode == 0:
        rel_paths = [p for p in proc.stdout.split("\0") if p]
        return [
            root / rel
            for rel in sorted(rel_paths)
            if not any(part in SKIP_DIRS for part in Path(rel).parts)
            and (root / rel).is_file()
            and within_root(root / rel, root)
        ]
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        base = Path(dirpath)
        for name in sorted(filenames):
            candidate = base / name
            if candidate.is_file() and within_root(candidate, root):
                found.append(candidate)
    return found


def read_text_lines(path: Path) -> list[str] | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:4096]:
        return None
    try:
        return raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None


def classify_line(line: str, sym_re: re.Pattern[str], symbol: str) -> str:
    if DEF_PREFIX_RE.search(line) and sym_re.search(line):
        return "definition"
    if re.match(rf"^\s*{re.escape(symbol)}\s*[:=]", line):
        return "definition"
    return "reference"


def scan_symbol(root: Path, symbol: str) -> list[dict]:
    if not re.match(r"^[A-Za-z_$][A-Za-z0-9_$-]*$", symbol):
        refuse(f"invalid symbol identifier: {symbol!r}")
    pattern = symbol_regex(symbol)
    sites: list[dict] = []
    for file_path in iter_repo_files(root):
        lines = read_text_lines(file_path)
        if lines is None:
            continue
        rel = file_path.relative_to(root).as_posix()
        sites.extend(extract_file_hits(rel, lines, pattern, symbol))
    return sites


def extract_file_hits(rel: str, lines: list[str], pattern: re.Pattern[str], symbol: str) -> list[dict]:
    hits: list[dict] = []
    for idx, text in enumerate(lines, start=1):
        if not pattern.search(text):
            continue
        hits.append(
            {
                "file": rel,
                "kind": classify_line(text, pattern, symbol),
                "line": idx,
                "note": "",
                "site": f"{rel}:{idx}",
                "snippet": text.strip()[:160],
                "status": "pending",
            }
        )
    return hits


def load_pin(path: Path) -> dict:
    if not path.is_file():
        refuse(f"pin file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        refuse(f"corrupt pin file {path}: {exc}")
    if not isinstance(data, dict):
        refuse(f"invalid pin JSON object in {path}")
    return data


def save_pin(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def validate_exemplar(root: Path, exemplar: str) -> str:
    if not exemplar:
        return ""
    candidate = (root / exemplar).resolve()
    if not candidate.is_relative_to(root):
        refuse(f"exemplar must reside inside repository root: {exemplar}")
    if not candidate.is_file():
        refuse(f"exemplar file does not exist: {exemplar}")
    return candidate.relative_to(root).as_posix()


def cmd_scan(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    exemplar_rel = validate_exemplar(root, args.exemplar or "")
    sites = scan_symbol(root, args.symbol)
    if not sites:
        refuse(f"symbol {args.symbol!r} not found under {root}")
    definitions = [s for s in sites if s["kind"] == "definition"]
    out_path = (root / args.out).resolve()
    payload = {
        "definitions": [{"site": d["site"], "signature": d["snippet"]} for d in definitions],
        "exemplar": exemplar_rel,
        "root": str(root),
        "sites": sites,
        "symbol": args.symbol,
    }
    save_pin(out_path, payload)
    return emit(
        {
            "definition_count": len(definitions),
            "exemplar": exemplar_rel,
            "pin_file": str(out_path),
            "site_count": len(sites),
            "status": "pinned",
            "symbol": args.symbol,
        },
        0,
    )


def matches_selector(item: dict, args: argparse.Namespace) -> bool:
    if args.all:
        return True
    if args.site and item["site"] == args.site:
        return True
    if args.file and item["file"] == args.file:
        return True
    return False


def cmd_mark(args: argparse.Namespace) -> int:
    pin_path = Path(args.pin).resolve()
    data = load_pin(pin_path)
    if not (args.site or args.file or args.all):
        refuse("specify one of --site, --file, or --all")
    if args.all and not args.note.strip():
        refuse("--all requires a non-empty --note explaining why all sites are covered")
    matched = 0
    for item in data.get("sites", []):
        if not matches_selector(item, args):
            continue
        item["status"] = args.status
        if args.note:
            item["note"] = args.note.strip()
        matched += 1
    if matched == 0:
        refuse("selector matched 0 pinned sites")
    save_pin(pin_path, data)
    pending = sum(1 for s in data["sites"] if s["status"] == "pending")
    return emit({"matched": matched, "pending": pending, "status": "marked"}, 0)


def check_unchanged_file_drift(pinned_sites: list[dict], live_sites: list[dict]) -> list[str]:
    pinned_by_file: dict[str, list[dict]] = {}
    for item in pinned_sites:
        pinned_by_file.setdefault(item["file"], []).append(item)
    live_by_file: dict[str, list[dict]] = {}
    for item in live_sites:
        live_by_file.setdefault(item["file"], []).append(item)

    drifted: list[str] = []
    for rel, p_items in pinned_by_file.items():
        if any(s.get("status") == "updated" for s in p_items):
            continue
        l_items = live_by_file.get(rel, [])
        if len(l_items) > len(p_items):
            drifted.extend(s["site"] for s in l_items[len(p_items) :])
    return drifted


def cmd_verify(args: argparse.Namespace) -> int:
    pin_path = Path(args.pin).resolve()
    data = load_pin(pin_path)
    root = resolve_root(str(data.get("root", "")))
    exemplar = data.get("exemplar", "")
    if not args.no_require_exemplar:
        if not exemplar or not (root / exemplar).is_file():
            refuse("missing valid exemplar file; pass --exemplar on scan or --no-require-exemplar")

    pinned_sites = data.get("sites", [])
    pending = [s["site"] for s in pinned_sites if s.get("status") == "pending"]
    if pending:
        refuse("unverified sites remain pending", pending_sites=pending)

    covered_files = {
        s["file"]
        for s in pinned_sites
        if s.get("status") in {"updated", "verified-unchanged"}
    }
    live_sites = scan_symbol(root, str(data.get("symbol", "")))
    unaccounted = [s["site"] for s in live_sites if s["file"] not in covered_files]
    if unaccounted:
        refuse("new unpinned files reference symbol", unaccounted_sites=unaccounted)

    drifted = check_unchanged_file_drift(pinned_sites, live_sites)
    if drifted:
        refuse(
            "files marked verified-unchanged gained new unreviewed symbol references",
            drifted_sites=drifted,
        )

    updated = sum(1 for s in pinned_sites if s["status"] == "updated")
    unchanged = sum(1 for s in pinned_sites if s["status"] == "verified-unchanged")
    return emit(
        {
            "exemplar": exemplar,
            "live_reference_count": len(live_sites),
            "passed": True,
            "pinned_site_count": len(pinned_sites),
            "symbol": data["symbol"],
            "updated": updated,
            "verified_unchanged": unchanged,
        },
        0,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_scan = sub.add_parser("scan", help="Scan definitions and call sites for a symbol")
    p_scan.add_argument("--symbol", required=True, help="Exact identifier to pin")
    p_scan.add_argument("--root", default=".", help="Repository root")
    p_scan.add_argument("--exemplar", default="", help="Relative path to one existing exemplar file")
    p_scan.add_argument("--out", default=".scratch/pin.json", help="Output JSON path")
    p_scan.set_defaults(func=cmd_scan)

    p_mark = sub.add_parser("mark", help="Mark pinned sites as updated or verified-unchanged")
    p_mark.add_argument("--pin", default=".scratch/pin.json", help="Pin JSON path")
    p_mark.add_argument("--status", required=True, choices=["updated", "verified-unchanged"])
    p_mark.add_argument("--site", default="", help="Exact file:line site")
    p_mark.add_argument("--file", default="", help="Mark all sites in relative file")
    p_mark.add_argument("--all", action="store_true", help="Mark all sites (requires --note)")
    p_mark.add_argument("--note", default="", help="Verification note")
    p_mark.set_defaults(func=cmd_mark)

    p_ver = sub.add_parser("verify", help="Verify full blast radius is accounted for")
    p_ver.add_argument("--pin", default=".scratch/pin.json", help="Pin JSON path")
    p_ver.add_argument("--no-require-exemplar", action="store_true", help="Allow empty exemplar")
    p_ver.set_defaults(func=cmd_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

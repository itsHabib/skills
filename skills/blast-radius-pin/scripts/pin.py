#!/usr/bin/env python3
"""Pre-edit symbol signature, caller blast-radius, and exemplar verifier (stdlib only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PIN_SCHEMA_VERSION = 2
ALWAYS_SKIP_DIRS = {".git", ".hg", ".svn", ".scratch", ".venv", "venv", "node_modules", "__pycache__"}
UNTRACKED_SKIP_DIRS = ALWAYS_SKIP_DIRS | {"dist", "build", "target"}
SYMBOL_CHARS = r"A-Za-z0-9_$"
LEGACY_V1_SYMBOL_CHARS = r"A-Za-z0-9_$-"
SYMBOL_ID_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
LEGACY_V1_SYMBOL_ID_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$-]*$")
LEGACY_DEF_PREFIX_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:pub(?:\([^)]*\))?\s+)?"
    r"(?:def|class|function|fn|struct|enum|trait|interface|type|const|let|var)\b"
)
ENCLOSING_SCOPE_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?"
    r"(?:def|class|func|function\s*\*?|fn|impl|struct|enum|trait|interface)\b"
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


def resolve_pin_path(raw_pin: str, raw_root: str) -> Path:
    pin = Path(raw_pin)
    if pin.is_absolute():
        return pin.resolve()
    if raw_root:
        return (resolve_root(raw_root) / pin).resolve()
    return pin.resolve()


def symbol_regex(symbol: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{SYMBOL_CHARS}]){re.escape(symbol)}(?![{SYMBOL_CHARS}])")


def within_root(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root)
    except OSError:
        return False


def is_scannable_file(candidate: Path, root: Path) -> bool:
    return candidate.is_file() and within_root(candidate, root)


def filter_git_paths(root: Path, raw_stdout: str, skip_dirs: set[str]) -> list[str]:
    kept: list[str] = []
    for rel in raw_stdout.split("\0"):
        if not rel:
            continue
        if any(part in skip_dirs for part in Path(rel).parts):
            continue
        if is_scannable_file(root / rel, root):
            kept.append(rel)
    return kept


def scannable_children(base: Path, filenames: list[str], root: Path) -> list[Path]:
    return [base / name for name in sorted(filenames) if is_scannable_file(base / name, root)]


def walk_non_git_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in UNTRACKED_SKIP_DIRS)
        found.extend(scannable_children(Path(dirpath), filenames, root))
    return found


def iter_repo_files(root: Path) -> list[Path]:
    cached = subprocess.run(
        ["git", "ls-files", "-z", "--cached"],
        cwd=str(root),
        text=True,
        capture_output=True,
    )
    others = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
        cwd=str(root),
        text=True,
        capture_output=True,
    )
    if cached.returncode == 0 and others.returncode == 0:
        tracked = filter_git_paths(root, cached.stdout, ALWAYS_SKIP_DIRS)
        untracked = filter_git_paths(root, others.stdout, UNTRACKED_SKIP_DIRS)
        merged = sorted(set(tracked) | set(untracked))
        return [root / rel for rel in merged]
    return walk_non_git_files(root)


def read_text_lines(path: Path) -> list[str] | None:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        refuse(f"unreadable repository file {path}: {exc}")
    if b"\x00" in raw[:4096]:
        return None
    try:
        return raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None


def legacy_classify_line(line: str, sym_re: re.Pattern[str], symbol: str) -> str:
    if LEGACY_DEF_PREFIX_RE.search(line) and sym_re.search(line):
        return "definition"
    if re.match(rf"^\s*{re.escape(symbol)}\s*[:=]", line):
        return "definition"
    return "reference"


def classify_line(line: str, _sym_re: re.Pattern[str], symbol: str) -> str:
    esc = re.escape(symbol)
    end = rf"(?![{SYMBOL_CHARS}])"
    go_func = rf"^\s*func\s+(?:\([^)]*\)\s*)?{esc}{end}"
    if re.search(go_func, line):
        return "definition"
    decl = (
        rf"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:pub(?:\([^)]*\))?\s+)?"
        rf"(?:async\s+)?(?:unsafe\s+)?(?:abstract\s+)?"
        rf"(?:def|class|function\s*\*?|fn|struct|enum|trait|interface|type|const|let|var|static)\s+{esc}{end}"
    )
    if re.search(decl, line):
        return "definition"
    assign = rf"^\s*{esc}{end}\s*(?:(?::[^=;\n]+)?=(?!=)|:=)"
    if re.search(assign, line):
        return "definition"
    return "reference"


def scan_symbol_legacy_v1(root: Path, symbol: str) -> list[dict]:
    if not LEGACY_V1_SYMBOL_ID_RE.match(symbol):
        refuse(f"invalid symbol identifier: {symbol!r}")
    pattern = re.compile(rf"(?<![{LEGACY_V1_SYMBOL_CHARS}]){re.escape(symbol)}(?![{LEGACY_V1_SYMBOL_CHARS}])")
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=str(root),
        text=True,
        capture_output=True,
    )
    if proc.returncode == 0:
        files = [root / rel for rel in sorted(set(filter_git_paths(root, proc.stdout, UNTRACKED_SKIP_DIRS)))]
    else:
        files = walk_non_git_files(root)
    sites: list[dict] = []
    for file_path in files:
        lines = read_text_lines(file_path)
        if lines is None:
            continue
        rel = file_path.relative_to(root).as_posix()
        for idx, text in enumerate(lines, start=1):
            if not pattern.search(text):
                continue
            sites.append(
                {
                    "file": rel,
                    "kind": legacy_classify_line(text, pattern, symbol),
                    "line": idx,
                    "note": "",
                    "site": f"{rel}:{idx}",
                    "snippet": text.strip()[:160],
                    "status": "pending",
                }
            )
    return sites


def scan_symbol(root: Path, symbol: str) -> list[dict]:
    if not SYMBOL_ID_RE.match(symbol):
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


def scan_grouping_delta(text: str, in_token: str | None, ext: str) -> tuple[int, str | None]:
    """Count grouping delimiters outside strings/comments (`([{` in Python; `([` in brace languages)."""
    open_chars = "([{" if ext in (".py", ".pyi") else "(["
    close_chars = ")]}" if ext in (".py", ".pyi") else ")]"
    has_hash_comment = ext in ("", ".py", ".pyi", ".sh", ".bash", ".zsh", ".rb", ".yaml", ".yml", ".toml")
    has_slash_comment = ext not in (".py", ".pyi", ".sh", ".bash", ".zsh", ".rb", ".yaml", ".yml", ".toml")
    has_triple_quote = ext in ("", ".py", ".pyi")
    has_backtick = ext in ("", ".go", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx")

    delta = 0
    idx = 0
    n = len(text)
    while idx < n:
        if in_token is not None:
            if in_token == "/*":
                end_i = text.find("*/", idx)
                if end_i < 0:
                    return delta, in_token
                in_token = None
                idx = end_i + 2
                continue
            if in_token in ('"""', "'''"):
                if text[idx] == "\\":
                    idx += 2
                    continue
                if text.startswith(in_token, idx):
                    in_token = None
                    idx += 3
                    continue
                idx += 1
                continue
            if in_token == "`":
                if ext != ".go" and text[idx] == "\\":
                    idx += 2
                    continue
                if text[idx] == "`":
                    in_token = None
                idx += 1
                continue
            # Single-line quote ('"' or "'")
            if text[idx] == "\\":
                idx += 2
                continue
            if text[idx] == in_token:
                in_token = None
            idx += 1
            continue

        ch = text[idx]
        if has_hash_comment and ch == "#":
            break
        if has_slash_comment and ch == "/" and idx + 1 < n:
            nxt = text[idx + 1]
            if nxt == "/":
                break
            if nxt == "*":
                in_token = "/*"
                idx += 2
                continue
        if has_triple_quote and (text.startswith('"""', idx) or text.startswith("'''", idx)):
            in_token = text[idx : idx + 3]
            idx += 3
            continue
        if ch == '"':
            in_token = '"'
            idx += 1
            continue
        if ch == "'":
            if ext == ".rs":
                # Rust char literal `'x'` or `'\...'`; lifetimes like `'a` are not string delimiters.
                if idx + 2 < n and text[idx + 1] != "\\" and text[idx + 2] == "'":
                    idx += 3
                    continue
                if idx + 3 < n and text[idx + 1] == "\\":
                    end_q = text.find("'", idx + 2)
                    if 0 <= end_q <= idx + 10:
                        idx = end_q + 1
                        continue
                idx += 1
                continue
            in_token = "'"
            idx += 1
            continue
        if has_backtick and ch == "`":
            in_token = "`"
            idx += 1
            continue
        if ch in open_chars:
            delta += 1
        elif ch in close_chars:
            delta -= 1
        idx += 1

    if in_token in ('"', "'") and not text.rstrip().endswith("\\"):
        in_token = None
    return delta, in_token


def extract_file_hits(rel: str, lines: list[str], pattern: re.Pattern[str], symbol: str) -> list[dict]:
    ext = Path(rel).suffix.lower()
    hits: list[dict] = []
    indent_stack: list[tuple[int, str]] = []
    pending_hits: list[dict] = []
    stmt_indent: int | None = None
    stmt_parts: list[str] = []
    bracket_depth = 0
    in_token: str | None = None

    for idx, text in enumerate(lines, start=1):
        line_delta, next_token = scan_grouping_delta(text, in_token, ext)
        stripped = text.strip()
        in_token = next_token
        if not stripped:
            continue
        if stmt_indent is None:
            indent = len(text) - len(text.lstrip(" \t"))
            while indent_stack and indent_stack[-1][0] >= indent:
                indent_stack.pop()
            stmt_indent = indent
            stmt_parts = [stripped]
            bracket_depth = max(0, line_delta)
        else:
            stmt_parts.append(stripped)
            bracket_depth = max(0, bracket_depth + line_delta)

        scope_chain = " > ".join(item[1] for item in indent_stack)
        if pattern.search(text):
            pending_hits.append(
                {
                    "_legacy_kind": legacy_classify_line(text, pattern, symbol),
                    "_raw_enclosing": scope_chain,
                    "enclosing": scope_chain[:320],
                    "enclosing_sha256": hashlib.sha256(scope_chain.encode("utf-8")).hexdigest(),
                    "file": rel,
                    "kind": classify_line(text, pattern, symbol),
                    "line": idx,
                    "note": "",
                    "site": f"{rel}:{idx}",
                    "snippet": stripped[:160],
                    "snippet_sha256": hashlib.sha256(stripped.encode("utf-8")).hexdigest(),
                    "status": "pending",
                }
            )

        if bracket_depth == 0 and in_token is None and not stripped.endswith("\\"):
            joined_stmt = " ".join(stmt_parts)
            for h in pending_hits:
                raw_enc = h.pop("_raw_enclosing", h["enclosing"])
                if len(stmt_parts) > 1:
                    full_enc = f"{raw_enc} :: {joined_stmt}".strip(" :")
                    h["enclosing"] = full_enc[:320]
                    h["enclosing_sha256"] = hashlib.sha256(full_enc.encode("utf-8")).hexdigest()
                    h["snippet_sha256"] = hashlib.sha256(joined_stmt.encode("utf-8")).hexdigest()
            hits.extend(pending_hits)
            pending_hits = []
            indent_stack.append((stmt_indent, joined_stmt))
            stmt_indent = None
            stmt_parts = []

    for h in pending_hits:
        h.pop("_raw_enclosing", None)
    hits.extend(pending_hits)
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
    if not definitions and not args.allow_no_definition:
        refuse(
            "no definition site found for symbol; check identifier or pass --allow-no-definition",
            site_count=len(sites),
        )
    out_path = (root / args.out).resolve()
    clean_sites = [{k: v for k, v in s.items() if not k.startswith("_")} for s in sites]
    payload = {
        "definitions": [{"site": d["site"], "signature": d["snippet"]} for d in definitions],
        "exemplar": exemplar_rel,
        "root": str(root),
        "schema_version": PIN_SCHEMA_VERSION,
        "sites": clean_sites,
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
    pin_path = resolve_pin_path(args.pin, args.root)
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


def site_kind(site: dict, use_scope: bool, use_digest: bool) -> str:
    if not use_scope and not use_digest and "_legacy_kind" in site:
        return str(site["_legacy_kind"])
    return str(site["kind"])


def site_sig(site: dict, use_scope: bool = True, use_digest: bool = True) -> tuple[str, str, str]:
    kind_val = site_kind(site, use_scope, use_digest)
    if use_digest:
        snip = str(site.get("snippet_sha256") or site["snippet"])
        scope = str(site.get("enclosing_sha256") or site.get("enclosing", "")) if use_scope else ""
    else:
        snip = str(site["snippet"])
        scope = str(site.get("enclosing", "")) if use_scope else ""
    return (kind_val, snip, scope)


def match_surviving_sites_in_order(
    p_surviving: list[dict], l_items: list[dict], use_scope: bool, use_digest: bool = True
) -> tuple[str, dict] | None:
    if len(l_items) > len(p_surviving):
        return "extra_live", l_items[len(p_surviving)]
    if len(l_items) < len(p_surviving):
        return "missing_updated", p_surviving[len(l_items)]
    for p_site, l_site in zip(p_surviving, l_items):
        if p_site.get("status") == "verified-unchanged":
            if site_sig(l_site, use_scope, use_digest) != site_sig(p_site, use_scope, use_digest):
                return "modified_unchanged", p_site
            continue
        if site_kind(l_site, use_scope, use_digest) != site_kind(p_site, use_scope, use_digest):
            return "kind_mismatch", p_site
    return None


def verify_removed_dispositions(
    p_items: list[dict], l_items: list[dict], use_scope: bool, use_digest: bool = True
) -> dict | None:
    pinned_counts: dict[tuple[str, str, str], int] = {}
    removed_sites: list[dict] = []
    removed_counts: dict[tuple[str, str, str], int] = {}
    by_sig: dict[tuple[str, str, str], list[dict]] = {}
    for s in p_items:
        sig = site_sig(s, use_scope, use_digest)
        by_sig.setdefault(sig, []).append(s)
        pinned_counts[sig] = pinned_counts.get(sig, 0) + 1
        if s.get("status") == "removed":
            removed_sites.append(s)
            removed_counts[sig] = removed_counts.get(sig, 0) + 1
    live_counts: dict[tuple[str, str, str], int] = {}
    live_lines_by_sig: dict[tuple[str, str, str], set[int]] = {}
    for s in l_items:
        sig = site_sig(s, use_scope, use_digest)
        live_counts[sig] = live_counts.get(sig, 0) + 1
        live_lines_by_sig.setdefault(sig, set()).add(int(s["line"]))
    for r_site in removed_sites:
        sig = site_sig(r_site, use_scope, use_digest)
        max_allowed = pinned_counts[sig] - removed_counts[sig]
        if live_counts.get(sig, 0) > max_allowed:
            return r_site
    for sig, group in by_sig.items():
        statuses = {s.get("status") for s in group}
        if len(group) > 1 and len(statuses) > 1:
            return group[0]
    return None


def reconcile_file_sites(rel: str, p_items: list[dict], l_items: list[dict]) -> None:
    use_scope = all("enclosing" in s for s in p_items)
    use_digest = all("snippet_sha256" in s and (not use_scope or "enclosing_sha256" in s) for s in p_items)
    if all(s.get("status") == "verified-unchanged" for s in p_items):
        p_sig = [(s["line"], *site_sig(s, use_scope, use_digest)) for s in p_items]
        l_sig = [(s["line"], *site_sig(s, use_scope, use_digest)) for s in l_items]
        if l_sig != p_sig:
            refuse(
                "files marked verified-unchanged modified, moved, or gained/lost symbol references",
                file=rel,
            )
        return

    by_sig_check: dict[tuple[str, str, str], list[dict]] = {}
    for s in p_items:
        by_sig_check.setdefault(site_sig(s, use_scope, use_digest), []).append(s)
    for group in by_sig_check.values():
        if len(group) > 1 and len({s.get("status") for s in group}) > 1:
            refuse(
                "ambiguous duplicate call sites share identical enclosing scope and snippet with mixed dispositions",
                file=rel,
                sites=[s["site"] for s in group],
            )

    lingering_removed = verify_removed_dispositions(p_items, l_items, use_scope, use_digest)
    if lingering_removed is not None:
        refuse(
            "site marked removed is still present in file",
            file=rel,
            site=lingering_removed["site"],
        )

    p_surviving = [s for s in p_items if s.get("status") != "removed"]
    mismatch = match_surviving_sites_in_order(p_surviving, l_items, use_scope, use_digest)
    if mismatch is None:
        return
    reason, site_obj = mismatch
    if reason == "modified_unchanged":
        refuse("verified-unchanged site in edited file was modified or removed", file=rel, site=site_obj["site"])
    if reason == "extra_live":
        refuse("edited file gained new unpinned symbol references", file=rel, site=site_obj["site"])
    if reason == "kind_mismatch":
        refuse(
            "updated site disposition does not match surviving definition/reference kind",
            file=rel,
            site=site_obj["site"],
            expected_kind=site_obj["kind"],
        )
    refuse(
        "site marked updated is no longer present; mark --status removed if intentionally deleted",
        file=rel,
        site=site_obj["site"],
    )


def reconcile_all_sites(pinned_sites: list[dict], live_sites: list[dict]) -> None:
    pinned_by_file: dict[str, list[dict]] = {}
    for item in pinned_sites:
        pinned_by_file.setdefault(item["file"], []).append(item)
    live_by_file: dict[str, list[dict]] = {}
    for item in live_sites:
        live_by_file.setdefault(item["file"], []).append(item)

    unaccounted = [s["site"] for s in live_sites if s["file"] not in pinned_by_file]
    if unaccounted:
        refuse("new unpinned files reference symbol", unaccounted_sites=unaccounted)

    for rel, p_items in pinned_by_file.items():
        reconcile_file_sites(rel, p_items, live_by_file.get(rel, []))


def normalize_legacy_pinned_sites(pinned_sites: list[dict], symbol: str) -> list[dict]:
    pattern = symbol_regex(symbol)
    normalized: list[dict] = []
    for item in pinned_sites:
        if "snippet_sha256" in item:
            normalized.append(item)
            continue
        copy_item = dict(item)
        copy_item["kind"] = classify_line(str(item.get("snippet", "")), pattern, symbol)
        normalized.append(copy_item)
    return normalized


def cmd_verify(args: argparse.Namespace) -> int:
    pin_path = resolve_pin_path(args.pin, args.root)
    data = load_pin(pin_path)
    root = resolve_root(args.root) if args.root else resolve_root(str(data.get("root", "")))
    exemplar = data.get("exemplar", "")
    if not args.no_require_exemplar:
        if not exemplar or not (root / exemplar).is_file():
            refuse("missing valid exemplar file; pass --exemplar on scan or --no-require-exemplar")

    symbol = str(data.get("symbol", ""))
    pinned_sites = list(data.get("sites", []))
    pending = [s["site"] for s in pinned_sites if s.get("status") == "pending"]
    if pending:
        refuse("unverified sites remain pending", pending_sites=pending)

    is_v1_legacy = data.get("schema_version") != PIN_SCHEMA_VERSION and not any(
        "enclosing" in s or "snippet_sha256" in s for s in pinned_sites
    )
    live_sites = scan_symbol_legacy_v1(root, symbol) if is_v1_legacy else scan_symbol(root, symbol)
    reconcile_all_sites(pinned_sites, live_sites)

    updated = sum(1 for s in pinned_sites if s["status"] == "updated")
    unchanged = sum(1 for s in pinned_sites if s["status"] == "verified-unchanged")
    removed = sum(1 for s in pinned_sites if s["status"] == "removed")
    return emit(
        {
            "exemplar": exemplar,
            "live_reference_count": len(live_sites),
            "passed": True,
            "pinned_site_count": len(pinned_sites),
            "removed": removed,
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
    p_scan.add_argument("--allow-no-definition", action="store_true", help="Allow pinning symbols with 0 definitions")
    p_scan.set_defaults(func=cmd_scan)

    p_mark = sub.add_parser("mark", help="Mark pinned sites as updated, verified-unchanged, or removed")
    p_mark.add_argument("--pin", default=".scratch/pin.json", help="Pin JSON path")
    p_mark.add_argument("--root", default="", help="Optional repository root for relative --pin paths")
    p_mark.add_argument("--status", required=True, choices=["updated", "verified-unchanged", "removed"])
    p_mark.add_argument("--site", default="", help="Exact file:line site")
    p_mark.add_argument("--file", default="", help="Mark all sites in relative file")
    p_mark.add_argument("--all", action="store_true", help="Mark all sites (requires --note)")
    p_mark.add_argument("--note", default="", help="Verification note")
    p_mark.set_defaults(func=cmd_mark)

    p_ver = sub.add_parser("verify", help="Verify full blast radius is accounted for")
    p_ver.add_argument("--pin", default=".scratch/pin.json", help="Pin JSON path")
    p_ver.add_argument("--root", default="", help="Optional repository root override")
    p_ver.add_argument("--no-require-exemplar", action="store_true", help="Allow empty exemplar")
    p_ver.set_defaults(func=cmd_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Added-line diff escape-hatch scanner and zero-rationale cold-read packet builder (stdlib only)."""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

DOC_SUFFIXES = {".md", ".mdx", ".txt", ".rst"}
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "swallowed_exception",
        re.compile(
            r"\bexcept(?:\s+[^:]+)?\s*:\s*(?:pass|\.\.\.)\b"
            r"|^\s*except\s*:\s*$"
            r"|\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}"
            r"|^\s*_\s*=\s*err\b"
        ),
    ),
    (
        "skipped_test",
        re.compile(
            r"\.(?:skip|only)\s*\("
            r"|\b(?:xit|xdescribe|it\.todo|test\.todo)\s*\("
            r"|@pytest\.mark\.skip\b|\bunittest\.skip\b"
            r"|#\[\s*ignore\b|\bt\.Skip(?:Now|f)?\s*\("
        ),
    ),
    (
        "suppressed_check",
        re.compile(
            r"@ts-ignore\b|@ts-nocheck\b"
            r"|#\s*type:\s*ignore(?!\[)"
            r"|eslint-disable\b|#\s*noqa(?!\s*:)"
            r"|#\[\s*allow\s*\(\s*warnings\s*\)\s*\]"
        ),
    ),
    ("debug_leftover", re.compile(r"\bbreakpoint\s*\(\s*\)|\bpdb\.set_trace\s*\(\s*\)|^\s*debugger\s*;?")),
    ("unfinished_stub", re.compile(r"\braise\s+NotImplementedError\b|\btodo!\s*\(|\bunimplemented!\s*\(")),
]

PY_EXCEPT_HEAD_RE = re.compile(r"^\s*except(?:\s+[^:#]+)?\s*:\s*(?:#.*)?$")
PY_NOP_BODY_RE = re.compile(r"^\s*(?:pass|\.\.\.)\s*(?:#.*)?$")
BRACE_CATCH_HEAD_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?://.*)?$")
BRACE_CLOSE_RE = re.compile(r"^\s*\}\s*;?\s*(?://.*)?$")
TRIVIAL_COMMENT_OR_BLANK_RE = re.compile(r"^\s*(?:#.*|//.*)?$")


def refuse(reason: str, **extra: object) -> None:
    print(json.dumps({"passed": False, "error": reason, **extra}, indent=2, sort_keys=True))
    raise SystemExit(2)


def emit(payload: dict, code: int = 0) -> int:
    print(json.dumps(payload, indent=2, sort_keys=True))
    return code


def resolve_repo(raw_repo: str) -> Path:
    repo = Path(raw_repo).resolve()
    if not repo.is_dir():
        refuse(f"repository directory not found: {raw_repo}")
    return repo


def should_skip_path(rel_path: str, excludes: list[str], scan_docs: bool) -> bool:
    parts = Path(rel_path).parts
    if ".scratch" in parts or ".git" in parts:
        return True
    if not scan_docs and Path(rel_path).suffix.lower() in DOC_SUFFIXES:
        return True
    name = Path(rel_path).name
    return any(fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(name, pat) for pat in excludes)


def is_packet_excluded(rel_path: str, excludes: list[str]) -> bool:
    parts = Path(rel_path).parts
    if ".scratch" in parts or ".git" in parts:
        return True
    name = Path(rel_path).name
    return any(fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(name, pat) for pat in excludes)


def parse_unified_added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    added: list[tuple[str, int, str]] = []
    current_file = ""
    line_no = 0
    old_rem = 0
    new_rem = 0

    for raw in diff_text.splitlines():
        in_hunk = old_rem > 0 or new_rem > 0
        if not in_hunk and raw.startswith("+++ "):
            target = raw[4:].strip()
            current_file = "" if target == "/dev/null" else re.sub(r"^b/", "", target)
            continue
        if not in_hunk:
            hunk = HUNK_RE.match(raw)
            if hunk:
                old_rem = int(hunk.group(2)) if hunk.group(2) is not None else 1
                line_no = int(hunk.group(3))
                new_rem = int(hunk.group(4)) if hunk.group(4) is not None else 1
            continue
        if raw.startswith("\\"):
            continue
        if raw.startswith("+"):
            if current_file:
                added.append((current_file, line_no, raw[1:]))
            line_no += 1
            new_rem = max(0, new_rem - 1)
            continue
        if raw.startswith("-"):
            old_rem = max(0, old_rem - 1)
            continue
        if raw.startswith(" "):
            line_no += 1
            old_rem = max(0, old_rem - 1)
            new_rem = max(0, new_rem - 1)
    return added


def git_diff_text(repo: Path, base: str, unified: int, paths: list[str] | None = None) -> str:
    cmd = ["git", "diff", "--no-renames", f"-U{unified}", base]
    if paths is not None:
        if not paths:
            return ""
        cmd.extend(["--", *paths])
    proc = subprocess.run(cmd, cwd=str(repo), text=True, capture_output=True)
    if proc.returncode != 0:
        refuse(f"git diff {base} failed: {proc.stderr.strip()}")
    return proc.stdout


def git_changed_tracked_files(repo: Path, base: str, excludes: list[str]) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", base],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        refuse(f"git diff --name-only {base} failed: {proc.stderr.strip()}")
    raw_paths = [p for p in proc.stdout.split("\0") if p]
    return sorted(p for p in raw_paths if not is_packet_excluded(p, excludes))


def collect_untracked_added(repo: Path) -> list[tuple[str, int, str]]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        return []
    entries: list[tuple[str, int, str]] = []
    for rel in sorted(p for p in proc.stdout.split("\0") if p):
        full = repo / rel
        if not full.is_file():
            continue
        try:
            raw = full.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue
        for idx, text in enumerate(raw.decode("utf-8", errors="ignore").splitlines(), start=1):
            entries.append((rel, idx, text))
    return entries


def scan_added_lines(
    entries: list[tuple[str, int, str]],
    excludes: list[str],
    scan_docs: bool,
    allowed_rules: set[str],
    strict_todos: bool,
) -> list[dict]:
    active_rules = list(RULES)
    if strict_todos:
        active_rules.append(("todo_comment", re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b")))
    findings: list[dict] = []
    by_file: dict[str, list[tuple[int, str]]] = {}
    for rel, line_no, text in entries:
        if should_skip_path(rel, excludes, scan_docs):
            continue
        findings.extend(match_line_rules(rel, line_no, text, active_rules, allowed_rules))
        by_file.setdefault(rel, []).append((line_no, text))
    if "swallowed_exception" not in allowed_rules:
        for rel, file_lines in by_file.items():
            findings.extend(detect_multiline_swallowed(rel, file_lines))
    return findings


def detect_multiline_swallowed(rel: str, file_lines: list[tuple[int, str]]) -> list[dict]:
    hits: list[dict] = []
    ordered = sorted(file_lines, key=lambda pair: pair[0])
    for idx, (ln1, txt1) in enumerate(ordered):
        is_py = bool(PY_EXCEPT_HEAD_RE.match(txt1))
        is_brace = bool(BRACE_CATCH_HEAD_RE.search(txt1)) and not re.search(r"\{\s*\}", txt1)
        if not (is_py or is_brace):
            continue
        next_pair = next_meaningful_contiguous(ordered, idx, ln1)
        if next_pair is None:
            continue
        ln2, txt2 = next_pair
        if is_py and PY_NOP_BODY_RE.match(txt2):
            hits.append({"file": rel, "line": ln1, "rule": "swallowed_exception", "snippet": f"{txt1.strip()} / {txt2.strip()}"[:160]})
        if is_brace and BRACE_CLOSE_RE.match(txt2):
            hits.append({"file": rel, "line": ln1, "rule": "swallowed_exception", "snippet": f"{txt1.strip()} {txt2.strip()}"[:160]})
    return hits


def next_meaningful_contiguous(ordered: list[tuple[int, str]], start_idx: int, start_ln: int) -> tuple[int, str] | None:
    expected_ln = start_ln + 1
    for ln, txt in ordered[start_idx + 1 :]:
        if ln != expected_ln:
            return None
        if TRIVIAL_COMMENT_OR_BLANK_RE.match(txt):
            expected_ln += 1
            continue
        return ln, txt
    return None


def match_line_rules(
    rel: str,
    line_no: int,
    text: str,
    active_rules: list[tuple[str, re.Pattern[str]]],
    allowed_rules: set[str],
) -> list[dict]:
    hits: list[dict] = []
    for rule_name, regex in active_rules:
        if rule_name in allowed_rules:
            continue
        if regex.search(text):
            hits.append({"file": rel, "line": line_no, "rule": rule_name, "snippet": text.strip()[:160]})
    return hits


def run_scan(args: argparse.Namespace) -> tuple[list[dict], int]:
    repo = resolve_repo(args.repo)
    excludes = [p.strip() for p in args.exclude.split(",") if p.strip()]
    allowed = set(args.allow_rule or [])
    entries = parse_unified_added_lines(git_diff_text(repo, args.base, unified=0))
    if args.include_untracked:
        entries.extend(collect_untracked_added(repo))
    scanned = [e for e in entries if not should_skip_path(e[0], excludes, args.scan_docs)]
    findings = scan_added_lines(entries, excludes, args.scan_docs, allowed, args.strict_todos)
    return findings, len(scanned)


def cmd_scan(args: argparse.Namespace) -> int:
    findings, scanned_count = run_scan(args)
    if findings:
        refuse("escape hatches detected in added lines", findings=findings, scanned_added_lines=scanned_count)
    return emit({"findings": [], "passed": True, "scanned_added_lines": scanned_count}, 0)


def build_untracked_patch(repo: Path, excludes: list[str]) -> tuple[str, list[str]]:
    chunks: list[str] = []
    by_file: dict[str, list[str]] = {}
    for rel, _, text in collect_untracked_added(repo):
        if is_packet_excluded(rel, excludes):
            continue
        by_file.setdefault(rel, []).append(text)
    for rel, lines in by_file.items():
        header = f"diff --git a/{rel} b/{rel}\nnew file\n--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n"
        body = "\n".join(f"+{ln}" for ln in lines)
        chunks.append(header + body)
    return "\n".join(chunks), sorted(by_file.keys())


def fence_for(content: str) -> str:
    max_ticks = max((len(m.group(0)) for m in re.finditer(r"`+", content)), default=2)
    return "`" * max(3, max_ticks + 1)


def render_packet(goal: str, test_summary: str, changed_files: list[str], diff_body: str) -> str:
    files_md = "\n".join(f"- `{path}`" for path in changed_files)
    tests_line = test_summary.strip() or "(not provided)"
    fence = fence_for(diff_body)
    return (
        "# Cold-Read Adversarial Review Packet\n\n"
        "You did not author this change and you have zero builder rationale. "
        "Do not rubber-stamp formatting or style. Your job is to break the patch.\n\n"
        f"## Requirement\n{goal.strip()}\n\n"
        f"## Reported Verification\n`{tests_line}`\n\n"
        f"## Changed Files\n{files_md}\n\n"
        "## Required Output\n"
        "1. **Failing Trace Attempt:** Construct one concrete input, state sequence, boundary value "
        "(0, empty, duplicate retry, partial I/O failure, unicode, timeout), or unupdated caller that "
        "causes wrong output, crash, silent data loss, or invariant violation.\n"
        "2. **Blast-Radius & Leak Check:** Verify callers, error propagation, and resource cleanup.\n"
        "3. **Verdict:** Output `VERDICT: BREAK` with the minimal reproducer if any trace fails, or "
        "`VERDICT: PASS` naming the hardest concrete trace you stepped through line-by-line that survived.\n\n"
        f"## Unified Diff\n{fence}diff\n{diff_body.rstrip()}\n{fence}\n"
    )


def cmd_packet(args: argparse.Namespace) -> int:
    if not args.goal.strip():
        refuse("--goal must not be empty")
    findings, scanned_count = run_scan(args)
    if findings:
        refuse("fix deterministic escape-hatch findings before generating review packet", findings=findings)

    repo = resolve_repo(args.repo)
    excludes = [p.strip() for p in args.exclude.split(",") if p.strip()]
    tracked_files = git_changed_tracked_files(repo, args.base, excludes)
    diff_body = git_diff_text(repo, args.base, unified=3, paths=tracked_files)
    changed_set = set(tracked_files)
    if args.include_untracked:
        extra_patch, untracked_files = build_untracked_patch(repo, excludes)
        diff_body = (diff_body.rstrip() + "\n" + extra_patch).strip()
        changed_set.update(untracked_files)
    if not diff_body.strip():
        refuse("diff is empty; nothing to review")

    changed_files = sorted(changed_set)
    packet_md = render_packet(args.goal, args.test_summary, changed_files, diff_body)
    out_path = (repo / args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(packet_md, encoding="utf-8")
    return emit(
        {
            "changed_files": changed_files,
            "packet_file": str(out_path),
            "passed": True,
            "scanned_added_lines": scanned_count,
        },
        0,
    )


def add_common_scan_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo", default=".", help="Repository root")
    parser.add_argument("--base", default="HEAD", help="Base git revision")
    parser.add_argument("--exclude", default="", help="Comma-separated exclude globs")
    parser.add_argument("--include-untracked", action="store_true", help="Include untracked non-scratch files")
    parser.add_argument("--scan-docs", action="store_true", help="Also scan Markdown/text doc files")
    parser.add_argument("--strict-todos", action="store_true", help="Also flag TODO/FIXME comments in added lines")
    parser.add_argument("--allow-rule", action="append", default=[], help="Allow a specific rule name")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_scan = sub.add_parser("scan", help="Scan added diff lines for escape hatches")
    add_common_scan_flags(p_scan)
    p_scan.set_defaults(func=cmd_scan)

    p_pkt = sub.add_parser("packet", help="Verify scan and emit zero-rationale cold-read review packet")
    add_common_scan_flags(p_pkt)
    p_pkt.add_argument("--goal", required=True, help="Plain requirement statement")
    p_pkt.add_argument("--test-summary", default="", help="Test command and result summary")
    p_pkt.add_argument("--out", default=".scratch/breaker-packet.md", help="Output Markdown packet path")
    p_pkt.set_defaults(func=cmd_packet)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

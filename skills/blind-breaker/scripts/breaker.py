#!/usr/bin/env python3
"""Added-line diff escape-hatch scanner and zero-rationale cold-read packet builder (stdlib only)."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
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
            r"\bexcept(?:\s+[^:#]+)?\s*:\s*(?:pass\b|\.\.\.(?=\s*(?:#|$)))"
            r"|^\s*except\s*:\s*(?:#.*)?$"
            r"|\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}"
            r"|^\s*_\s*=\s*err\b"
        ),
    ),
    (
        "skipped_test",
        re.compile(
            r"\b(?:describe|it|test|context|suite)\.(?:skip|only)\s*\("
            r"|\.(?:skip|only)\s*\(\s*[\"'`]"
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
    (
        "debug_leftover",
        re.compile(
            r"\bbreakpoint\s*\(\s*\)"
            r"|\bpdb\.set_trace\s*\(\s*\)"
            r"|^\s*debugger\b\s*;?\s*(?://.*)?$"
        ),
    ),
    ("unfinished_stub", re.compile(r"\braise\s+NotImplementedError\b|\btodo!\s*\(|\bunimplemented!\s*\(")),
]

PY_EXCEPT_HEAD_RE = re.compile(r"^\s*except(?:\s+[^:#]+)?\s*:\s*(?:#.*)?$")
PY_NOP_BODY_RE = re.compile(r"^\s*(?:pass|\.\.\.)\s*(?:#.*)?$")
BRACE_CATCH_HEAD_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?://.*)?$")
BRACE_CLOSE_RE = re.compile(r"^\s*\}\s*;?\s*(?://.*)?$")
TRIVIAL_COMMENT_OR_BLANK_RE = re.compile(r"^\s*(?:#.*|//.*)?$")
COMMENT_LINE_RE = re.compile(r"^\s*(?:#|//)")
RAISE_OR_THROW_RE = re.compile(r"(?:^\s*|[:{};)\]]\s*|\belse\s+|=>\s*)(?:raise|throw)\b")
SILENT_FALLBACK_RE = re.compile(r"^\s*(?:pass|\.\.\.|return(?:\s+None)?\s*;?)\s*(?:#.*|//.*)?$")

HunkLine = tuple[str, int, str, str]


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


def consume_hunk_line(
    raw: str,
    current_file: str,
    line_no: int,
    old_rem: int,
    new_rem: int,
    hunk_lines: list[HunkLine],
) -> tuple[int, int, int]:
    if raw.startswith("\\"):
        return line_no, old_rem, new_rem
    if raw.startswith("+"):
        if current_file:
            hunk_lines.append((current_file, line_no, raw[1:], "add"))
        return line_no + 1, old_rem, max(0, new_rem - 1)
    if raw.startswith("-"):
        if current_file:
            hunk_lines.append((current_file, line_no, raw[1:], "del"))
        return line_no, max(0, old_rem - 1), new_rem
    if raw.startswith(" "):
        if current_file:
            hunk_lines.append((current_file, line_no, raw[1:], "ctx"))
        return line_no + 1, max(0, old_rem - 1), max(0, new_rem - 1)
    return line_no, old_rem, new_rem


def parse_unified_hunks(diff_text: str) -> list[list[HunkLine]]:
    hunks: list[list[HunkLine]] = []
    current_hunk: list[HunkLine] = []
    current_file = ""
    line_no = 0
    old_rem = 0
    new_rem = 0

    for raw in diff_text.splitlines():
        if old_rem > 0 or new_rem > 0:
            line_no, old_rem, new_rem = consume_hunk_line(
                raw, current_file, line_no, old_rem, new_rem, current_hunk
            )
            continue
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            current_file = "" if target == "/dev/null" else re.sub(r"^b/", "", target)
            continue
        match = HUNK_RE.match(raw)
        if not match:
            continue
        if current_hunk:
            hunks.append(current_hunk)
        current_hunk = []
        old_rem = int(match.group(2)) if match.group(2) is not None else 1
        line_no = int(match.group(3))
        new_rem = int(match.group(4)) if match.group(4) is not None else 1

    if current_hunk:
        hunks.append(current_hunk)
    return hunks


def parse_unified_added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    return [
        (rel, ln, txt)
        for hunk in parse_unified_hunks(diff_text)
        for rel, ln, txt, kind in hunk
        if kind == "add"
    ]


def git_diff_text(repo: Path, base: str, unified: int, paths: list[str] | None = None) -> str:
    cmd = ["git", "diff", "--no-ext-diff", "--no-color", "--no-renames", f"-U{unified}", base]
    if paths is not None:
        if not paths:
            return ""
        cmd.extend(["--", *paths])
    proc = subprocess.run(cmd, cwd=str(repo), encoding="utf-8", errors="replace", capture_output=True)
    if proc.returncode != 0:
        refuse(f"git diff {base} failed: {proc.stderr.strip()}")
    return proc.stdout


def git_changed_tracked_files(repo: Path, base: str, excludes: list[str]) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--no-color", "--no-renames", "--name-only", "-z", base],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        refuse(f"git diff --name-only {base} failed: {proc.stderr.strip()}")
    raw_paths = [p for p in proc.stdout.split("\0") if p]
    return sorted(p for p in raw_paths if not is_packet_excluded(p, excludes))


def read_untracked_entry(repo: Path, rel: str) -> list[tuple[str, int, str]]:
    full = repo / rel
    if full.is_symlink():
        try:
            target = os.readlink(full)
        except OSError as exc:
            refuse(f"unreadable untracked symlink {rel}: {exc}")
        return [(rel, 1, target)]
    if not full.is_file():
        return []
    try:
        raw = full.read_bytes()
    except OSError as exc:
        refuse(f"unreadable untracked file {rel}: {exc}")
    if b"\x00" in raw[:4096]:
        return []
    lines = raw.decode("utf-8", errors="ignore").splitlines()
    return [(rel, idx, text) for idx, text in enumerate(lines, start=1)]


def collect_untracked_added(repo: Path) -> list[tuple[str, int, str]]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        refuse(f"git ls-files failed: {proc.stderr.strip()}")
    entries: list[tuple[str, int, str]] = []
    for rel in sorted(p for p in proc.stdout.split("\0") if p):
        entries.extend(read_untracked_entry(repo, rel))
    return entries


def untracked_to_hunks(entries: list[tuple[str, int, str]]) -> list[list[HunkLine]]:
    by_file: dict[str, list[HunkLine]] = {}
    for rel, ln, txt in entries:
        by_file.setdefault(rel, []).append((rel, ln, txt, "add"))
    return list(by_file.values())


def is_raise_or_throw_line(text: str) -> bool:
    if COMMENT_LINE_RE.match(text):
        return False
    return bool(RAISE_OR_THROW_RE.search(text))


FUNC_HEAD_RE = re.compile(
    r"^\s*(?:export\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:def|func|function|fn)\b"
)


FUNC_NAME_RE = re.compile(
    r"^\s*(?:export\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
    r"(?:def\s+|fn\s+|function\b\s*\*?\s*|func\s+(?:\([^)]*\)\s*)?|(?:const|let|var)\s+)"
    r"([A-Za-z_$][A-Za-z0-9_$]*)"
)


def extract_func_name(text: str) -> str:
    match = FUNC_NAME_RE.match(text)
    return match.group(1) if match else ""


def is_inside_wholly_deleted_function(hunk: list[HunkLine], target_idx: int) -> bool:
    _, _, target_txt, _ = hunk[target_idx]
    ceiling_indent = len(target_txt) - len(target_txt.lstrip(" \t"))
    fn_idx: int | None = None
    fn_indent = -1
    fn_name = ""
    for idx in range(target_idx - 1, -1, -1):
        _, _, txt, kind = hunk[idx]
        if not txt.strip():
            continue
        ind = len(txt) - len(txt.lstrip(" \t"))
        if ind >= ceiling_indent:
            continue
        ceiling_indent = ind
        if kind != "del":
            return False
        if FUNC_HEAD_RE.match(txt):
            fn_idx = idx
            fn_indent = ind
            fn_name = extract_func_name(txt)
            break
        if ind == 0:
            return False
    if fn_idx is None:
        return False
    if fn_name and any(
        kind == "add" and extract_func_name(txt) == fn_name for _, _, txt, kind in hunk
    ):
        return False
    for idx in range(fn_idx + 1, len(hunk)):
        _, _, txt, kind = hunk[idx]
        if kind == "add" or not txt.strip():
            continue
        ind = len(txt) - len(txt.lstrip(" \t"))
        if ind < fn_indent:
            break
        if ind == fn_indent:
            if txt.lstrip().startswith(("}", ")")):
                return kind == "del"
            break
        if kind != "del":
            return False
    return True


def detect_deleted_error_raise(rel: str, hunk: list[HunkLine]) -> list[dict]:
    deleted_raises = [
        (ln, txt)
        for idx, (_, ln, txt, kind) in enumerate(hunk)
        if kind == "del" and is_raise_or_throw_line(txt) and not is_inside_wholly_deleted_function(hunk, idx)
    ]
    if not deleted_raises:
        return []
    has_added_raise = any(is_raise_or_throw_line(txt) for _, _, txt, kind in hunk if kind == "add")
    if has_added_raise:
        return []
    fallbacks = [(ln, txt) for _, ln, txt, kind in hunk if kind == "add" and SILENT_FALLBACK_RE.match(txt)]
    if fallbacks:
        ln, txt = fallbacks[0]
        return [
            {
                "file": rel,
                "line": ln,
                "rule": "swallowed_exception",
                "snippet": f"-{deleted_raises[0][1].strip()} -> +{txt.strip()}"[:160],
            }
        ]
    surviving = [(ln, txt) for _, ln, txt, kind in hunk if kind in ("ctx", "add") and txt.strip()]
    anchor_ln = surviving[-1][0] if surviving else max(1, deleted_raises[-1][0])
    return [
        {
            "file": rel,
            "line": anchor_ln,
            "rule": "swallowed_exception",
            "snippet": f"deleted raise/throw without replacement: -{deleted_raises[0][1].strip()}"[:160],
        }
    ]


def detect_multiline_swallowed(rel: str, file_lines: list[tuple[int, str, str]]) -> list[dict]:
    hits: list[dict] = []
    ordered = sorted(file_lines, key=lambda item: item[0])
    for idx, (ln1, txt1, kind1) in enumerate(ordered):
        is_py = bool(PY_EXCEPT_HEAD_RE.match(txt1))
        is_brace = bool(BRACE_CATCH_HEAD_RE.search(txt1)) and not re.search(r"\{\s*\}", txt1)
        if not (is_py or is_brace):
            continue
        next_item = next_meaningful_contiguous(ordered, idx, ln1)
        if next_item is None:
            continue
        ln2, txt2, kind2 = next_item
        if kind1 != "add" and kind2 != "add":
            continue
        report_ln = ln1 if kind1 == "add" else ln2
        if is_py and PY_NOP_BODY_RE.match(txt2):
            hits.append(
                {
                    "file": rel,
                    "line": report_ln,
                    "rule": "swallowed_exception",
                    "snippet": f"{txt1.strip()} / {txt2.strip()}"[:160],
                }
            )
        if is_brace and BRACE_CLOSE_RE.match(txt2):
            hits.append(
                {
                    "file": rel,
                    "line": report_ln,
                    "rule": "swallowed_exception",
                    "snippet": f"{txt1.strip()} {txt2.strip()}"[:160],
                }
            )
    return hits


def next_meaningful_contiguous(
    ordered: list[tuple[int, str, str]],
    start_idx: int,
    start_ln: int,
) -> tuple[int, str, str] | None:
    expected_ln = start_ln + 1
    for ln, txt, kind in ordered[start_idx + 1 :]:
        if ln != expected_ln:
            return None
        if TRIVIAL_COMMENT_OR_BLANK_RE.match(txt):
            expected_ln += 1
            continue
        return ln, txt, kind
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


def scan_single_hunk(
    hunk: list[HunkLine],
    excludes: list[str],
    scan_docs: bool,
    active_rules: list[tuple[str, re.Pattern[str]]],
    allowed_rules: set[str],
) -> tuple[list[dict], int]:
    if not hunk:
        return [], 0
    rel = hunk[0][0]
    if should_skip_path(rel, excludes, scan_docs):
        return [], 0
    findings: list[dict] = []
    visible: list[tuple[int, str, str]] = []
    added_count = 0
    for _, line_no, text, kind in hunk:
        if kind == "add":
            added_count += 1
            findings.extend(match_line_rules(rel, line_no, text, active_rules, allowed_rules))
        if kind in ("add", "ctx"):
            visible.append((line_no, text, kind))
    if "swallowed_exception" in allowed_rules:
        return findings, added_count
    findings.extend(detect_multiline_swallowed(rel, visible))
    has_swallowed = any(item["rule"] == "swallowed_exception" for item in findings)
    if not has_swallowed:
        findings.extend(detect_deleted_error_raise(rel, hunk))
    return findings, added_count


def scan_hunks(
    hunks: list[list[HunkLine]],
    excludes: list[str],
    scan_docs: bool,
    allowed_rules: set[str],
    strict_todos: bool,
) -> tuple[list[dict], int]:
    active_rules = list(RULES)
    if strict_todos:
        active_rules.append(("todo_comment", re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b")))
    findings: list[dict] = []
    scanned_added = 0
    for hunk in hunks:
        hunk_findings, hunk_added = scan_single_hunk(hunk, excludes, scan_docs, active_rules, allowed_rules)
        findings.extend(hunk_findings)
        scanned_added += hunk_added
    return findings, scanned_added


def run_scan(args: argparse.Namespace) -> tuple[list[dict], int]:
    repo = resolve_repo(args.repo)
    excludes = [p.strip() for p in args.exclude.split(",") if p.strip()]
    allowed = set(args.allow_rule or [])
    hunks = parse_unified_hunks(git_diff_text(repo, args.base, unified=1))
    if args.include_untracked:
        hunks.extend(untracked_to_hunks(collect_untracked_added(repo)))
    findings, scanned_added = scan_hunks(hunks, excludes, args.scan_docs, allowed, args.strict_todos)
    if "swallowed_exception" not in allowed:
        wide_hunks = parse_unified_hunks(git_diff_text(repo, args.base, unified=4))
        seen_keys = {(item["file"], item["line"], item["rule"]) for item in findings}
        for w_hunk in wide_hunks:
            if not w_hunk:
                continue
            rel = w_hunk[0][0]
            if should_skip_path(rel, excludes, args.scan_docs):
                continue
            visible = [(ln, txt, kind) for _, ln, txt, kind in w_hunk if kind in ("add", "ctx")]
            for hit in detect_multiline_swallowed(rel, visible):
                key = (hit["file"], hit["line"], hit["rule"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    findings.append(hit)
    return findings, scanned_added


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
        mode_line = "new file mode 120000" if (repo / rel).is_symlink() else "new file"
        header = f"diff --git a/{rel} b/{rel}\n{mode_line}\n--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n"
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

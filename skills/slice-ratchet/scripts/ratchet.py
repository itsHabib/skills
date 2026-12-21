#!/usr/bin/env python3
"""Single-seam diff budget checker and <=20-line STATE.md checkpoint writer (stdlib only)."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

DEFAULT_EXCLUDES = ("*.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "Cargo.lock", "go.sum")
REQUIRED_HEADERS = ("## Verified", "## Locked Invariants", "## Ruled Out", "## Next Single Seam")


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


def is_excluded(rel_path: str, patterns: list[str]) -> bool:
    parts = Path(rel_path).parts
    if ".scratch" in parts or ".git" in parts:
        return True
    name = Path(rel_path).name
    return any(fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(name, pat) for pat in patterns)


def collect_tracked_numstat(repo: Path, base: str, patterns: list[str]) -> dict[str, int]:
    proc = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--no-color", "--numstat", "--no-renames", "-z", base],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        refuse(f"git diff --numstat {base} failed: {proc.stderr.strip()}")
    stats: dict[str, int] = {}
    for record in proc.stdout.split("\0"):
        if not record:
            continue
        parts = record.split("\t", 2)
        if len(parts) < 3:
            continue
        added_raw, deleted_raw, rel = parts[0], parts[1], parts[2]
        if is_excluded(rel, patterns):
            continue
        added = int(added_raw) if added_raw.isdigit() else 0
        deleted = int(deleted_raw) if deleted_raw.isdigit() else 0
        stats[rel] = stats.get(rel, 0) + added + deleted
    return stats


def collect_untracked_lines(repo: Path, patterns: list[str]) -> dict[str, int]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        refuse(f"git ls-files failed: {proc.stderr.strip()}")
    extra: dict[str, int] = {}
    for rel in (p for p in proc.stdout.split("\0") if p):
        if is_excluded(rel, patterns):
            continue
        full = repo / rel
        if full.is_symlink():
            extra[rel] = 1
            continue
        if not full.is_file():
            continue
        try:
            raw = full.read_bytes()
        except OSError as exc:
            refuse(f"unreadable untracked file {rel}: {exc}")
        if b"\x00" in raw[:4096]:
            extra[rel] = 0
            continue
        extra[rel] = len(raw.decode("utf-8", errors="replace").splitlines())
    return extra


def git_short_head(repo: Path) -> str:
    proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(repo), text=True, capture_output=True)
    if proc.returncode != 0:
        return "no-git"
    head = proc.stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )
    if status.returncode == 0 and status.stdout.strip():
        return f"{head}+dirty"
    return head


def kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            return
        except ProcessLookupError:
            return
        except OSError:
            proc.kill()
            return
    proc.kill()


def run_test_gate(cmd: str, repo: Path, timeout: int) -> None:
    proc = subprocess.Popen(
        cmd,
        cwd=str(repo),
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        proc.communicate()
        refuse(f"test command timed out after {timeout}s", test_cmd=cmd)
    if proc.returncode != 0:
        out_s = (out_b or b"").decode("utf-8", errors="replace")
        err_s = (err_b or b"").decode("utf-8", errors="replace")
        combined = (out_s + "\n" + err_s).strip()
        refuse("test command failed; fix before ratcheting", exit_code=proc.returncode, tail=combined.splitlines()[-12:])


def cmd_check(args: argparse.Namespace) -> int:
    repo = resolve_repo(args.repo)
    patterns = list(DEFAULT_EXCLUDES) + [p.strip() for p in args.exclude.split(",") if p.strip()]
    per_file = collect_tracked_numstat(repo, args.base, patterns)
    for rel, count in collect_untracked_lines(repo, patterns).items():
        per_file[rel] = per_file.get(rel, 0) + count

    total_files = len(per_file)
    total_lines = sum(per_file.values())
    if total_files > args.max_files:
        refuse(
            f"slice touches {total_files} files (max {args.max_files}); split into smaller seams",
            changed_lines=total_lines,
            per_file=per_file,
        )
    if total_lines > args.max_lines:
        refuse(
            f"slice changes {total_lines} lines (max {args.max_lines}); split into smaller seams",
            changed_files=total_files,
            per_file=per_file,
        )
    if args.test_cmd:
        run_test_gate(args.test_cmd, repo, args.timeout)
    return emit(
        {
            "base": args.base,
            "changed_files": total_files,
            "changed_lines": total_lines,
            "max_files": args.max_files,
            "max_lines": args.max_lines,
            "passed": True,
            "per_file": per_file,
            "test_cmd": args.test_cmd or "(none)",
        },
        0,
    )


def validate_state_text(text: str, max_lines: int, max_line_chars: int = 200) -> dict:
    lines = text.splitlines()
    if len(lines) > max_lines:
        refuse(f"STATE.md has {len(lines)} lines (max {max_lines}); trim old narrative", line_count=len(lines))
    overlong = [idx for idx, ln in enumerate(lines, start=1) if len(ln) > max_line_chars]
    if overlong:
        refuse(
            f"STATE.md line exceeds {max_line_chars} characters; keep entries concise",
            max_line_chars=max_line_chars,
            overlong_lines=overlong,
        )

    h2_indices: list[tuple[int, str]] = []
    seen_required: set[str] = set()
    for idx, ln in enumerate(lines):
        stripped = ln.strip()
        if not stripped.startswith("## "):
            continue
        if stripped in seen_required:
            refuse(f"duplicate required section header in STATE.md: {stripped}")
        if stripped in REQUIRED_HEADERS:
            seen_required.add(stripped)
        h2_indices.append((idx, stripped))

    missing = [h for h in REQUIRED_HEADERS if h not in seen_required]
    if missing:
        refuse("STATE.md missing required section headers", missing_headers=missing)

    for pos_idx, (start_line, header) in enumerate(h2_indices):
        if header not in REQUIRED_HEADERS:
            continue
        end_line = h2_indices[pos_idx + 1][0] if pos_idx + 1 < len(h2_indices) else len(lines)
        body = [ln.strip() for ln in lines[start_line + 1 : end_line] if ln.strip()]
        if not body:
            refuse(f"section {header!r} must contain at least one non-empty line")
    return {"line_count": len(lines), "max_line_chars": max_line_chars, "max_lines": max_lines, "passed": True}


def single_line(label: str, raw: str) -> str:
    cleaned = " ".join(raw.strip().splitlines()).strip()
    if not cleaned:
        refuse(f"--{label} must not be empty")
    return cleaned


def cmd_checkpoint(args: argparse.Namespace) -> int:
    repo = resolve_repo(args.repo)
    verified = single_line("verified", args.verified)
    invariants = single_line("invariants", args.invariants)
    ruled_out = single_line("ruled-out", args.ruled_out)
    next_seam = single_line("next", args.next)
    head = git_short_head(repo)

    doc = "\n".join(
        [
            f"# Slice State (base: {head})",
            "## Verified",
            f"- {verified}",
            "## Locked Invariants",
            f"- {invariants}",
            "## Ruled Out",
            f"- {ruled_out}",
            "## Next Single Seam",
            f"- {next_seam}",
        ]
    ) + "\n"
    report = validate_state_text(doc, args.max_state_lines)
    out_path = (repo / args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return emit({"state_file": str(out_path), **report}, 0)


def cmd_validate_state(args: argparse.Namespace) -> int:
    state_path = Path(args.state_file).resolve()
    if not state_path.is_file():
        refuse(f"state file not found: {state_path}")
    report = validate_state_text(state_path.read_text(encoding="utf-8"), args.max_state_lines)
    return emit({"state_file": str(state_path), **report}, 0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_chk = sub.add_parser("check", help="Check diff size budget and optional test command")
    p_chk.add_argument("--repo", default=".", help="Repository root")
    p_chk.add_argument("--base", default="HEAD", help="Base git revision")
    p_chk.add_argument("--max-lines", type=int, default=120, help="Max added+deleted lines")
    p_chk.add_argument("--max-files", type=int, default=4, help="Max changed files")
    p_chk.add_argument("--exclude", default="", help="Comma-separated exclude globs")
    p_chk.add_argument("--test-cmd", default="", help="Optional test gate command")
    p_chk.add_argument("--timeout", type=int, default=60, help="Test timeout seconds")
    p_chk.set_defaults(func=cmd_check)

    p_cp = sub.add_parser("checkpoint", help="Write and validate a <=20-line STATE.md handoff")
    p_cp.add_argument("--repo", default=".", help="Repository root")
    p_cp.add_argument("--out", default=".scratch/STATE.md", help="Output STATE.md path")
    p_cp.add_argument("--verified", required=True, help="One-line summary of verified behavior")
    p_cp.add_argument("--invariants", required=True, help="One-line locked constraints")
    p_cp.add_argument("--ruled-out", required=True, help="One-line dead ends not to retry")
    p_cp.add_argument("--next", required=True, help="Exact next single seam")
    p_cp.add_argument("--max-state-lines", type=int, default=20, help="Max STATE.md lines")
    p_cp.set_defaults(func=cmd_checkpoint)

    p_val = sub.add_parser("validate-state", help="Validate an existing STATE.md file")
    p_val.add_argument("state_file", help="Path to STATE.md")
    p_val.add_argument("--max-state-lines", type=int, default=20, help="Max STATE.md lines")
    p_val.set_defaults(func=cmd_validate_state)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

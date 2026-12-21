#!/usr/bin/env python3
"""Deterministic red-repro gate and two-strike revert tracker (stdlib only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def signature_of(exit_code: int, output: str) -> str:
    tail = "\n".join(line.strip() for line in output.strip().splitlines()[-12:])
    scrubbed = re.sub(r"0x[0-9a-fA-F]+", "0xADDR", tail)
    return hashlib.sha256(f"{exit_code}:{scrubbed}".encode("utf-8")).hexdigest()[:16]


def decode_stream(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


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


def run_shell(cmd: str, cwd: Path, timeout: int) -> tuple[int, str]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        out_b, err_b = proc.communicate()
        combined = (decode_stream(out_b) + "\n" + decode_stream(err_b)).strip()
        return 124, f"TIMEOUT after {timeout}s\n{combined}".strip()
    out_s = decode_stream(out_b)
    err_s = decode_stream(err_b)
    combined = (out_s + ("\n" + err_s if err_s else "")).strip()
    return int(proc.returncode or 0), combined


def resolve_repo(raw_repo: str) -> Path:
    cwd = Path(raw_repo).resolve()
    if not cwd.is_dir():
        refuse(f"repository directory not found: {raw_repo}")
    return cwd


def is_git_worktree(cwd: Path) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=str(cwd),
        text=True,
        capture_output=True,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def git_dirty_tracked(cwd: Path) -> tuple[bool, str]:
    if not is_git_worktree(cwd):
        return False, ""
    proc = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=str(cwd),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        refuse(f"git status failed inside worktree: {proc.stderr.strip()}")
    lines = proc.stdout.strip()
    return bool(lines), lines


def git_head(cwd: Path) -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(cwd),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        return "no-git"
    return proc.stdout.strip()


def verify_baseline_anchor(cwd: Path, state: dict) -> None:
    raw_repo = state.get("baseline_repo")
    if not isinstance(raw_repo, str) or not raw_repo.strip():
        refuse("state file lacks baseline_repo anchor; re-run 'vice.py init'")
    expected_repo = raw_repo.strip()
    if str(cwd) != expected_repo:
        refuse(
            "repository worktree does not match pinned baseline_repo",
            baseline_repo=expected_repo,
            current_repo=str(cwd),
        )
    expected_head = str(state.get("baseline_head", "no-git"))
    if expected_head == "no-git":
        return
    current_head = git_head(cwd)
    if current_head != expected_head:
        refuse(
            "git HEAD changed since init; restore baseline commit/branch or re-init",
            baseline_head=expected_head,
            current_head=current_head,
        )


def load_state(path: Path) -> dict:
    if not path.is_file():
        refuse(f"state file not found: {path} (run 'init' first)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        refuse(f"corrupt state file {path}: {exc}")
    if not isinstance(data, dict):
        refuse(f"invalid state object in {path}")
    return data


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def emit(payload: dict, code: int) -> int:
    print(json.dumps(payload, indent=2, sort_keys=True))
    return code


def refuse(reason: str, **extra: object) -> None:
    print(json.dumps({"passed": False, "error": reason, **extra}, indent=2, sort_keys=True))
    raise SystemExit(2)


def evaluate_repeat(hypothesis: str, ruled_out: list[dict], active_trials: list[str]) -> str | None:
    target = normalize_text(hypothesis)
    if not target:
        return "hypothesis must not be empty"
    for item in ruled_out:
        if normalize_text(str(item.get("hypothesis", ""))) == target:
            return f"hypothesis already ruled out: {item.get('hypothesis')}"
    for prev in active_trials:
        if normalize_text(prev) == target:
            return f"hypothesis already attempted in current window: {prev}"
    return None


def inspect_existing_state(state_path: Path, force: bool, clear_ledger: bool) -> list[dict]:
    if not state_path.exists():
        return []
    existing = load_state(state_path)
    if not existing.get("resolved", False) and not force:
        refuse(
            f"active unresolved vice state exists at {state_path}; resolve, reset, or pass --force",
            state_file=str(state_path),
        )
    if clear_ledger:
        return []
    return list(existing.get("ruled_out", []))


def validate_baseline_exit(code: int, output: str, timeout: int, allow_timeout: bool) -> None:
    if code == 0:
        refuse("reproducer command exited 0 on baseline; pin a failing command first")
    if code in (126, 127):
        refuse(
            f"reproducer command failed to execute (exit {code}); check command path and permissions",
            exit_code=code,
            tail=output.splitlines()[-8:],
        )
    if code == 124 and not allow_timeout:
        refuse(
            f"reproducer command timed out after {timeout}s (exit 124); pass --allow-timeout to pin a hang",
            exit_code=code,
            tail=output.splitlines()[-8:],
        )


def cmd_init(args: argparse.Namespace) -> int:
    cwd = resolve_repo(args.repo)
    state_path = (cwd / args.state).resolve()
    preserved_ruled_out = inspect_existing_state(state_path, args.force, args.clear_ledger)
    dirty, status_lines = git_dirty_tracked(cwd)
    if dirty and not args.allow_dirty:
        refuse(
            "tracked working tree is dirty; commit/stash first or pass --allow-dirty",
            dirty_files=status_lines.splitlines(),
        )
    code, output = run_shell(args.cmd, cwd, args.timeout)
    validate_baseline_exit(code, output, args.timeout, args.allow_timeout)
    state = {
        "allow_dirty": bool(args.allow_dirty),
        "baseline_exit_code": code,
        "baseline_head": git_head(cwd),
        "baseline_repo": str(cwd),
        "baseline_signature": signature_of(code, output),
        "created_at": utc_now(),
        "last_hypothesis": "",
        "max_strikes": 2,
        "repro_cmd": args.cmd,
        "resolved": False,
        "ruled_out": preserved_ruled_out,
        "strikes": 0,
        "timeout": args.timeout,
        "trial_hypotheses": [],
    }
    save_state(state_path, state)
    tail = output.splitlines()[-8:]
    return emit({"status": "pinned_red", "state_file": str(state_path), "tail": tail, **state}, 0)


def cmd_try(args: argparse.Namespace) -> int:
    cwd = resolve_repo(args.repo)
    state_path = (cwd / args.state).resolve()
    state = load_state(state_path)
    verify_baseline_anchor(cwd, state)
    max_strikes = int(state.get("max_strikes", 2))
    if int(state.get("strikes", 0)) >= max_strikes:
        refuse(
            "strike limit reached; run 'reset --learned ...' (and --revert) before trying again",
            strikes=state["strikes"],
            ruled_out=state.get("ruled_out", []),
        )
    trials = list(state.get("trial_hypotheses", []))
    repeat_err = evaluate_repeat(args.hypothesis, state.get("ruled_out", []), trials)
    if repeat_err:
        refuse(repeat_err)

    code, output = run_shell(state["repro_cmd"], cwd, int(state.get("timeout", args.timeout)))
    hyp = args.hypothesis.strip()
    state["last_hypothesis"] = hyp
    if code == 0:
        state["resolved"] = True
        save_state(state_path, state)
        return emit(
            {
                "passed": True,
                "status": "resolved",
                "hypothesis": hyp,
                "strikes_used": state["strikes"],
            },
            0,
        )

    trials.append(hyp)
    state["trial_hypotheses"] = trials
    state["strikes"] = int(state.get("strikes", 0)) + 1
    sig = signature_of(code, output)
    sig_changed = sig != state.get("baseline_signature")
    save_state(state_path, state)
    tail = output.splitlines()[-10:]
    if state["strikes"] >= max_strikes:
        return emit(
            {
                "passed": False,
                "status": "revert_required",
                "action": "Run 'vice.py reset --revert --learned \"...\"' and bisect a midpoint boundary.",
                "exit_code": code,
                "hypothesis": hyp,
                "signature_changed": sig_changed,
                "strikes": state["strikes"],
                "tail": tail,
                "trial_hypotheses": trials,
            },
            2,
        )
    return emit(
        {
            "passed": False,
            "status": "strike_recorded",
            "exit_code": code,
            "hypothesis": hyp,
            "signature_changed": sig_changed,
            "strikes": state["strikes"],
            "tail": tail,
        },
        1,
    )


def revert_tracked(cwd: Path, state: dict, state_path: Path | None = None) -> str | None:
    verify_baseline_anchor(cwd, state)
    if state.get("allow_dirty", False):
        refuse("--revert cannot be used when initialized with --allow-dirty; revert your edits manually")
    if state.get("baseline_head") == "no-git":
        refuse("--revert requires a git repository with at least one commit")
    backup_patch: str | None = None
    if state_path is not None:
        diff_proc = subprocess.run(
            ["git", "diff", "--binary", "--no-ext-diff", "--no-color", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
        )
        if diff_proc.returncode != 0:
            err_msg = decode_stream(diff_proc.stderr).strip()
            refuse(f"git diff --binary HEAD failed: {err_msg}")
        if diff_proc.stdout:
            patch_path = state_path.parent / "vice-last-revert.patch"
            patch_path.parent.mkdir(parents=True, exist_ok=True)
            patch_path.write_bytes(diff_proc.stdout)
            backup_patch = str(patch_path)
    reset_proc = subprocess.run(["git", "reset", "-q", "HEAD", "--", "."], cwd=str(cwd), text=True, capture_output=True)
    if reset_proc.returncode != 0:
        refuse(f"git reset failed: {reset_proc.stderr.strip()}")
    chk_proc = subprocess.run(["git", "checkout", "--", "."], cwd=str(cwd), text=True, capture_output=True)
    if chk_proc.returncode != 0:
        refuse(f"git checkout failed: {chk_proc.stderr.strip()}")
    return backup_patch


def cmd_reset(args: argparse.Namespace) -> int:
    cwd = resolve_repo(args.repo)
    state_path = (cwd / args.state).resolve()
    state = load_state(state_path)
    verify_baseline_anchor(cwd, state)
    if state.get("resolved", False):
        refuse("vice state is already resolved; nothing to reset")
    learned = args.learned.strip()
    if not learned:
        refuse("--learned must record what was falsified in one line")
    backup_patch = revert_tracked(cwd, state, state_path) if args.revert else None
    dirty, status_lines = git_dirty_tracked(cwd)
    if dirty and not state.get("allow_dirty", False):
        refuse(
            "tracked files are still modified; pass --revert or restore clean baseline first",
            dirty_files=status_lines.splitlines(),
        )
    trials = list(state.get("trial_hypotheses", []))
    if not trials:
        trials = [state.get("last_hypothesis") or "(unspecified)"]

    now = utc_now()
    ledger = state_path.parent / "ruled-out.md"
    with ledger.open("a", encoding="utf-8") as handle:
        for hyp in trials:
            entry = {"at": now, "hypothesis": hyp, "learned": learned}
            state.setdefault("ruled_out", []).append(entry)
            handle.write(f"- [{now}] Hypothesis: `{hyp}` -> Falsified: {learned}\n")

    state["strikes"] = 0
    state["last_hypothesis"] = ""
    state["trial_hypotheses"] = []
    save_state(state_path, state)
    payload: dict[str, object] = {
        "status": "reset_clean",
        "ledger": str(ledger),
        "ruled_out_count": len(state.get("ruled_out", [])),
        "strikes": 0,
    }
    if backup_patch is not None:
        payload["backup_patch"] = backup_patch
    return emit(payload, 0)


def cmd_status(args: argparse.Namespace) -> int:
    cwd = resolve_repo(args.repo)
    state = load_state((cwd / args.state).resolve())
    return emit(state, 0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_init = sub.add_parser("init", help="Pin a deterministic failing reproducer")
    p_init.add_argument("--cmd", required=True, help="Shell command that currently fails")
    p_init.add_argument("--repo", default=".", help="Repository root")
    p_init.add_argument("--state", default=".scratch/vice.json", help="State JSON path")
    p_init.add_argument("--timeout", type=int, default=30, help="Command timeout in seconds")
    p_init.add_argument("--allow-dirty", action="store_true", help="Allow dirty tracked baseline")
    p_init.add_argument("--allow-timeout", action="store_true", help="Allow exit 124 timeout as baseline failure")
    p_init.add_argument("--force", action="store_true", help="Overwrite active unresolved vice state")
    p_init.add_argument("--clear-ledger", action="store_true", help="Clear preserved ruled_out entries on re-init")
    p_init.set_defaults(func=cmd_init)

    p_try = sub.add_parser("try", help="Evaluate one falsifiable hypothesis against the pinned repro")
    p_try.add_argument("--hypothesis", required=True, help="One-line falsifiable prediction")
    p_try.add_argument("--repo", default=".", help="Repository root")
    p_try.add_argument("--state", default=".scratch/vice.json", help="State JSON path")
    p_try.add_argument("--timeout", type=int, default=30, help="Fallback timeout in seconds")
    p_try.set_defaults(func=cmd_try)

    p_reset = sub.add_parser("reset", help="Revert failed edits and log the falsified hypothesis")
    p_reset.add_argument("--learned", required=True, help="One-line summary of what was ruled out")
    p_reset.add_argument("--revert", action="store_true", help="Unstage and restore tracked files to HEAD")
    p_reset.add_argument("--repo", default=".", help="Repository root")
    p_reset.add_argument("--state", default=".scratch/vice.json", help="State JSON path")
    p_reset.set_defaults(func=cmd_reset)

    p_status = sub.add_parser("status", help="Show current vice state")
    p_status.add_argument("--repo", default=".", help="Repository root")
    p_status.add_argument("--state", default=".scratch/vice.json", help="State JSON path")
    p_status.set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

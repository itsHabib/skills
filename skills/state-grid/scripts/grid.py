#!/usr/bin/env python3
"""Exhaustive State x Event Markdown decision-table verifier and test emitter (stdlib only)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FORBIDDEN_CELLS = {"", "todo", "tbd", "???", "*", "else", "any", "default", "n/a"}
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
PIPE_SPLIT_RE = re.compile(r"(?<!\\)\|")
HEADER_ALIASES = {
    "state": "state",
    "event": "event",
    "guard": "guard",
    "next state": "next_state",
    "next_state": "next_state",
    "next": "next_state",
    "action": "action",
    "outcome": "action",
    "effect": "action",
}


def refuse(reason: str, **extra: object) -> None:
    print(json.dumps({"passed": False, "error": reason, **extra}, indent=2, sort_keys=True))
    raise SystemExit(2)


def split_pipe_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]
    return [cell.replace(r"\|", "|").strip() for cell in PIPE_SPLIT_RE.split(stripped)]


def is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(bool(re.match(r"^:?-{2,}:?$", c)) for c in cells)


def extract_first_table_lines(text: str) -> list[str]:
    in_fence = False
    fence_char = ""
    fence_len = 0
    table_lines: list[str] = []

    for raw in text.splitlines():
        m = FENCE_RE.match(raw)
        if m:
            tok = m.group(1)
            if not in_fence:
                in_fence, fence_char, fence_len = True, tok[0], len(tok)
                continue
            if tok[0] == fence_char and len(tok) >= fence_len:
                in_fence = False
                continue
        if in_fence:
            continue
        stripped = raw.strip()
        if stripped.startswith("|") and "|" in stripped[1:]:
            table_lines.append(raw)
            continue
        if table_lines:
            break
    return table_lines


def parse_terminal_directive(text: str, cli_terminal: str) -> list[str]:
    items: list[str] = []
    for match in re.finditer(r"^\s*Terminal\s*:\s*(.+)$", text, flags=re.I | re.M):
        items.extend(part.strip() for part in match.group(1).split(",") if part.strip())
    if cli_terminal:
        items.extend(part.strip() for part in cli_terminal.split(",") if part.strip())
    seen: dict[str, None] = {}
    for item in items:
        seen[item] = None
    return list(seen.keys())


def parse_markdown_grid(text: str) -> tuple[list[str], list[dict]]:
    table_lines = extract_first_table_lines(text)
    if len(table_lines) < 3:
        refuse("no Markdown pipe table with header, separator, and data rows found")
    raw_headers = [HEADER_ALIASES.get(h.lower(), "") for h in split_pipe_row(table_lines[0])]
    required = {"state", "event", "next_state", "action"}
    if not required.issubset(set(raw_headers)):
        refuse("table header must include State, Event, Next State, and Action/Outcome", found=raw_headers)
    if not is_separator_row(split_pipe_row(table_lines[1])):
        refuse("second table line must be a Markdown separator row (|---|---|...)")

    rows: list[dict] = []
    for line_no, raw in enumerate(table_lines[2:], start=3):
        cells = split_pipe_row(raw)
        if len(cells) != len(raw_headers):
            refuse(f"row {line_no} column count ({len(cells)}) does not match header ({len(raw_headers)})")
        mapped = {col: cells[idx] for idx, col in enumerate(raw_headers) if col}
        mapped.setdefault("guard", "-")
        rows.append(mapped)
    return raw_headers, rows


def check_guard_partitions(rows: list[dict], non_terminal: list[str], events: list[str]) -> list[str]:
    grouped: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        grouped.setdefault((row["state"], row["event"]), []).append(row["guard"])
    issues: list[str] = []
    for state in non_terminal:
        for event in events:
            guards = grouped.get((state, event), [])
            if len(guards) == 1 and guards[0] != "-":
                issues.append(f"{state} x {event}: single conditional guard {guards[0]!r} lacks complement row")
            if len(guards) >= 2 and "-" in guards:
                issues.append(f"{state} x {event}: cannot mix unconditional '-' with conditional guards")
    return issues


def validate_grid(rows: list[dict], terminals: list[str]) -> dict:
    if not rows:
        refuse("decision grid contains 0 transition rows")

    bad_cells: list[str] = []
    seen_triples: set[tuple[str, str, str]] = set()
    duplicates: list[str] = []

    for idx, row in enumerate(rows, start=1):
        bad_cells.extend(check_row_cells(idx, row))
        triple = (row["state"], row["event"], row["guard"])
        if triple in seen_triples:
            duplicates.append(f"{row['state']} x {row['event']} [{row['guard']}]")
        seen_triples.add(triple)

    if bad_cells:
        refuse("forbidden blank or catch-all wildcard cells found", bad_cells=bad_cells)
    if duplicates:
        refuse("duplicate (State, Event, Guard) rows create ambiguous transitions", duplicates=duplicates)

    states = list(dict.fromkeys(r["state"] for r in rows))
    events = list(dict.fromkeys(r["event"] for r in rows))
    terminal_set = set(terminals)
    terminal_with_outgoing = [s for s in states if s in terminal_set]
    if terminal_with_outgoing:
        refuse("states declared in Terminal: must not define outgoing transitions", states=terminal_with_outgoing)

    covered = {(r["state"], r["event"]) for r in rows}
    missing = [f"{s} x {e}" for s in states for e in events if (s, e) not in covered]
    if missing:
        refuse("incomplete State x Event grid", missing_cells=missing)

    guard_issues = check_guard_partitions(rows, states, events)
    if guard_issues:
        refuse("incomplete or catch-all guard partitions", guard_issues=guard_issues)

    known_targets = set(states) | terminal_set
    dangling = sorted({r["next_state"] for r in rows if r["next_state"] not in known_targets})
    if dangling:
        refuse(
            "Next State references undeclared state (add outgoing rows or list in 'Terminal:')",
            dangling_states=dangling,
        )

    return {
        "cell_count": len(states) * len(events),
        "events": events,
        "non_terminal_states": states,
        "passed": True,
        "row_count": len(rows),
        "terminal_states": terminals,
    }


def check_row_cells(idx: int, row: dict) -> list[str]:
    issues: list[str] = []
    for key in ("state", "event", "next_state", "action"):
        val = row.get(key, "").strip()
        if val.lower() in FORBIDDEN_CELLS:
            issues.append(f"row {idx} {key}={val!r}")
    guard = row.get("guard", "-").strip()
    if guard.lower() in (FORBIDDEN_CELLS - {"-"}):
        issues.append(f"row {idx} guard={guard!r}")
    return issues


def render_cases(rows: list[dict], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(rows, indent=2, sort_keys=True) + "\n"
    if fmt == "python":
        body = json.dumps(rows, indent=2, sort_keys=True)
        return f"# Generated by state-grid/scripts/grid.py — do not hand-edit.\nSTATE_GRID_CASES = {body}\n"
    body = json.dumps(rows, indent=2, sort_keys=True)
    return f"// Generated by state-grid/scripts/grid.py — do not hand-edit.\nexport const STATE_GRID_CASES = {body};\n"


def load_and_verify(grid_path: Path, cli_terminal: str) -> tuple[list[dict], dict]:
    if not grid_path.is_file():
        refuse(f"grid file not found: {grid_path}")
    text = grid_path.read_text(encoding="utf-8")
    terminals = parse_terminal_directive(text, cli_terminal)
    _, rows = parse_markdown_grid(text)
    report = validate_grid(rows, terminals)
    return rows, report


def cmd_check(args: argparse.Namespace) -> int:
    _, report = load_and_verify(Path(args.grid).resolve(), args.terminal)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def cmd_emit_tests(args: argparse.Namespace) -> int:
    rows, report = load_and_verify(Path(args.grid).resolve(), args.terminal)
    rendered = render_cases(rows, args.format)
    if args.out:
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        print(json.dumps({"out": str(out_path), **report}, indent=2, sort_keys=True))
        return 0
    sys.stdout.write(rendered)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_chk = sub.add_parser("check", help="Verify State x Event completeness and reject wildcards")
    p_chk.add_argument("grid", help="Path to Markdown decision table")
    p_chk.add_argument("--terminal", default="", help="Comma-separated terminal state names")
    p_chk.set_defaults(func=cmd_check)

    p_emit = sub.add_parser("emit-tests", help="Emit parameterized test table from a verified grid")
    p_emit.add_argument("grid", help="Path to Markdown decision table")
    p_emit.add_argument("--terminal", default="", help="Comma-separated terminal state names")
    p_emit.add_argument("--format", choices=["json", "python", "js"], default="python")
    p_emit.add_argument("--out", default="", help="Optional output file path")
    p_emit.set_defaults(func=cmd_emit_tests)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

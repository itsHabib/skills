#!/usr/bin/env python3
"""Exhaustive State x Event Markdown decision-table verifier and test emitter (stdlib only)."""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import re
import sys
from pathlib import Path

FORBIDDEN_CELLS = {
    "",
    "-",
    "todo",
    "tbd",
    "???",
    "?",
    "*",
    "else",
    "any",
    "default",
    "n/a",
    "otherwise",
    "other",
    "fallback",
    "catch-all",
    "catchall",
}
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
PIPE_SPLIT_RE = re.compile(r"(?<!\\)\|")
NUMERIC_GUARD_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*(<=|>=|==|!=|<|>)\s*(-?\d+(?:\.\d+)?)\s*$"
)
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


def is_forbidden_cell(val: str, *, allow_dash: bool = False) -> bool:
    stripped = val.strip()
    if allow_dash and stripped == "-":
        return False
    cleaned = stripped.replace("\\", "").strip("`'\"()[]{}:;,. ").lower()
    if cleaned in FORBIDDEN_CELLS:
        return True
    return bool(cleaned) and (set(cleaned) <= {"*"} or set(cleaned) <= {"?"})


def split_pipe_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]
    return [cell.replace(r"\|", "|").strip() for cell in PIPE_SPLIT_RE.split(stripped)]


def is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(bool(re.match(r"^:?-{2,}:?$", c)) for c in cells)


def update_fence_state(raw: str, in_fence: bool, fence_char: str, fence_len: int) -> tuple[bool, bool, str, int]:
    m = FENCE_RE.match(raw)
    if not m:
        return False, in_fence, fence_char, fence_len
    tok = m.group(1)
    if not in_fence:
        return True, True, tok[0], len(tok)
    if tok[0] == fence_char and len(tok) >= fence_len:
        return True, False, "", 0
    return False, in_fence, fence_char, fence_len


def strip_fenced_blocks(text: str) -> list[str]:
    in_fence = False
    fence_char = ""
    fence_len = 0
    kept: list[str] = []
    for raw in text.splitlines():
        toggled, in_fence, fence_char, fence_len = update_fence_state(raw, in_fence, fence_char, fence_len)
        if toggled or in_fence:
            continue
        kept.append(raw)
    return kept


def extract_first_table_lines(text: str) -> list[str]:
    table_lines: list[str] = []
    for raw in strip_fenced_blocks(text):
        stripped = raw.strip()
        if stripped.startswith("|") and "|" in stripped[1:]:
            table_lines.append(raw)
            continue
        if table_lines:
            break
    return table_lines


def parse_list_directive(text: str, directive: str, cli_value: str) -> list[str]:
    un_fenced = "\n".join(strip_fenced_blocks(text))
    items: list[str] = []
    pattern = rf"^\s*{re.escape(directive)}\s*:\s*(.+)$"
    for match in re.finditer(pattern, un_fenced, flags=re.I | re.M):
        items.extend(part.strip() for part in match.group(1).split(",") if part.strip())
    if cli_value:
        items.extend(part.strip() for part in cli_value.split(",") if part.strip())
    return list(dict.fromkeys(items))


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


def has_outer_parens(expr: str) -> bool:
    if not (expr.startswith("(") and expr.endswith(")")):
        return False
    depth = 0
    for idx, ch in enumerate(expr):
        if ch == "(":
            depth += 1
        if ch == ")":
            depth -= 1
        if depth == 0 and idx < len(expr) - 1:
            return False
    return depth == 0


def normalize_guard_expr(expr: str) -> str:
    collapsed = re.sub(r"\s+", " ", expr.strip())
    while has_outer_parens(collapsed):
        collapsed = collapsed[1:-1].strip()
    return collapsed


ATOMIC_GUARD_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$.]*$")


def is_negation_of(neg_guard: str, pos_guard: str) -> bool:
    pos_core = normalize_guard_expr(pos_guard)
    neg_trimmed = re.sub(r"\s+", " ", neg_guard.strip())
    while has_outer_parens(neg_trimmed):
        neg_trimmed = neg_trimmed[1:-1].strip()
    if not pos_core or not neg_trimmed:
        return False
    rest = ""
    if neg_trimmed.startswith("!"):
        rest = neg_trimmed[1:].strip()
    else:
        match = re.match(r"^not(?:\s+|\s*(?=\())(.+)$", neg_trimmed, flags=re.I)
        if match:
            rest = match.group(1).strip()
    if not rest:
        return False
    if not ATOMIC_GUARD_RE.match(pos_core) and not has_outer_parens(rest):
        return False
    return normalize_guard_expr(rest) == pos_core


def are_boolean_complements(g1: str, g2: str) -> bool:
    return is_negation_of(g1, g2) or is_negation_of(g2, g1)


def eval_numeric_cmp(op: str, sample: Fraction, bound: Fraction) -> bool:
    if op == "<":
        return sample < bound
    if op == "<=":
        return sample <= bound
    if op == ">":
        return sample > bound
    if op == ">=":
        return sample >= bound
    if op == "==":
        return sample == bound
    return sample != bound


def build_numeric_regions(var: str, cuts: list[Fraction]) -> list[tuple[Fraction, str]]:
    regions: list[tuple[Fraction, str]] = [(cuts[0] - 1, f"(-inf, {cuts[0]})")]
    for idx, cut in enumerate(cuts):
        regions.append((cut, f"{var} == {cut}"))
        if idx + 1 < len(cuts):
            nxt = cuts[idx + 1]
            regions.append(((cut + nxt) / 2, f"({cut}, {nxt})"))
    regions.append((cuts[-1] + 1, f"({cuts[-1]}, +inf)"))
    return regions


def check_numeric_partition(label: str, parsed: list[tuple[str, str, Fraction]]) -> str | None:
    var = parsed[0][0]
    cuts = sorted({bound for _, _, bound in parsed})
    for sample, region in build_numeric_regions(var, cuts):
        hits = sum(1 for _, op, bound in parsed if eval_numeric_cmp(op, sample, bound))
        if hits == 0:
            return f"{label}: numeric guard gap at {region}"
        if hits > 1:
            return f"{label}: numeric guard overlap at {region}"
    return None


def check_cell_guards(label: str, guards: list[str], allow_symbolic: bool) -> str | None:
    if not guards:
        return None
    if len(guards) == 1:
        if guards[0] != "-":
            return f"{label}: single conditional guard {guards[0]!r} lacks complement row"
        return None
    if "-" in guards:
        return f"{label}: cannot mix unconditional '-' with conditional guards"

    parsed_num = [NUMERIC_GUARD_RE.match(g) for g in guards]
    if all(m is not None for m in parsed_num):
        extracted = [(m.group(1), m.group(2), Fraction(m.group(3))) for m in parsed_num if m is not None]
        if len({var for var, _, _ in extracted}) == 1:
            return check_numeric_partition(label, extracted)

    if allow_symbolic:
        return None
    if len(guards) == 2 and are_boolean_complements(guards[0], guards[1]):
        return None
    return (
        f"{label}: symbolic guards {guards!r} do not form an explicit complement "
        "(use 'g' / 'not g', exact numeric intervals, or --allow-symbolic-guards)"
    )


def check_guard_partitions(
    rows: list[dict],
    non_terminal: list[str],
    events: list[str],
    allow_symbolic: bool = False,
) -> list[str]:
    grouped: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        grouped.setdefault((row["state"], row["event"]), []).append(row["guard"])
    pairs = [(state, event) for state in non_terminal for event in events]
    issues: list[str] = []
    for state, event in pairs:
        err = check_cell_guards(f"{state} x {event}", grouped.get((state, event), []), allow_symbolic)
        if err:
            issues.append(err)
    return issues


def validate_grid(
    rows: list[dict],
    terminals: list[str],
    declared_events: list[str] | None = None,
    allow_symbolic_guards: bool = False,
) -> dict:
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

    for ev in declared_events or []:
        if is_forbidden_cell(ev):
            bad_cells.append(f"Events directive event={ev!r}")

    if bad_cells:
        refuse("forbidden blank or catch-all wildcard cells found", bad_cells=bad_cells)
    if duplicates:
        refuse("duplicate (State, Event, Guard) rows create ambiguous transitions", duplicates=duplicates)

    states = list(dict.fromkeys(r["state"] for r in rows))
    row_events = list(dict.fromkeys(r["event"] for r in rows))
    events = list(dict.fromkeys([*row_events, *(declared_events or [])]))
    terminal_set = set(terminals)
    terminal_with_outgoing = [s for s in states if s in terminal_set]
    if terminal_with_outgoing:
        refuse("states declared in Terminal: must not define outgoing transitions", states=terminal_with_outgoing)

    covered = {(r["state"], r["event"]) for r in rows}
    missing = [f"{s} x {e}" for s in states for e in events if (s, e) not in covered]
    if missing:
        refuse("incomplete State x Event grid", missing_cells=missing)

    guard_issues = check_guard_partitions(rows, states, events, allow_symbolic_guards)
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
        if is_forbidden_cell(val):
            issues.append(f"row {idx} {key}={val!r}")
    guard = row.get("guard", "-").strip()
    if is_forbidden_cell(guard, allow_dash=True):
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


def load_and_verify(
    grid_path: Path,
    cli_terminal: str,
    cli_events: str = "",
    allow_symbolic_guards: bool = False,
) -> tuple[list[dict], dict]:
    if not grid_path.is_file():
        refuse(f"grid file not found: {grid_path}")
    text = grid_path.read_text(encoding="utf-8")
    terminals = parse_list_directive(text, "Terminal", cli_terminal)
    declared_events = parse_list_directive(text, "Events", cli_events)
    _, rows = parse_markdown_grid(text)
    report = validate_grid(rows, terminals, declared_events, allow_symbolic_guards)
    return rows, report


def cmd_check(args: argparse.Namespace) -> int:
    _, report = load_and_verify(
        Path(args.grid).resolve(),
        args.terminal,
        args.events,
        args.allow_symbolic_guards,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def cmd_emit_tests(args: argparse.Namespace) -> int:
    rows, report = load_and_verify(
        Path(args.grid).resolve(),
        args.terminal,
        args.events,
        args.allow_symbolic_guards,
    )
    rendered = render_cases(rows, args.format)
    if args.out:
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        print(json.dumps({"out": str(out_path), **report}, indent=2, sort_keys=True))
        return 0
    sys.stdout.write(rendered)
    return 0


def add_common_grid_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("grid", help="Path to Markdown decision table")
    parser.add_argument("--terminal", default="", help="Comma-separated terminal state names")
    parser.add_argument("--events", default="", help="Comma-separated required event names")
    parser.add_argument(
        "--allow-symbolic-guards",
        action="store_true",
        help="Allow non-numeric symbolic guard partitions without explicit 'not g' syntax",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_chk = sub.add_parser("check", help="Verify State x Event completeness and reject wildcards")
    add_common_grid_flags(p_chk)
    p_chk.set_defaults(func=cmd_check)

    p_emit = sub.add_parser("emit-tests", help="Emit parameterized test table from a verified grid")
    add_common_grid_flags(p_emit)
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

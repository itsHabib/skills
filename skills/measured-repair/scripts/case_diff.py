"""Compare two maps of case ID to true, false or null. No third-party packages."""

import argparse
import json
import sys
from pathlib import Path


def unique_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"duplicate case ID {name!r}")
        result[name] = value
    return result


def read_cases(path):
    cases = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(cases, dict) or not cases:
        raise ValueError(f"{path}: expected a nonempty JSON object")
    for key, value in cases.items():
        if not key.strip() or (value is not None and not isinstance(value, bool)):
            raise ValueError(f"{path}: expected a nonblank case ID and true, false or null at {key!r}")
    return cases


def compare(before, after):
    labels = {(False, True): "fixed", (True, False): "regressed",
              (False, False): "still_failing", (True, True): "kept"}
    result = {name: [] for name in (*labels.values(), "unknown")}
    for key in sorted(before.keys() | after.keys()):
        label = labels.get((before.get(key), after.get(key)), "unknown")
        result[label].append(key)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        result = compare(read_cases(args.before), read_cases(args.after))
    except (OSError, ValueError) as err:
        print(err, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    if result["unknown"]:
        return 2
    return 1 if result["regressed"] or result["still_failing"] else 0


if __name__ == "__main__":
    sys.exit(main())

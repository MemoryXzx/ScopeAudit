"""Sensitivity check on the entire upstream suite, using the same two mutants."""

import argparse
from dataclasses import replace
from pathlib import Path

import compare_graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repos", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trust", action="store_true")
    args = parser.parse_args()
    if not args.trust:
        parser.error("review both revisions and dependencies before passing --trust")
    *repo, plan = compare_graph.JOBS["sensitivity"]
    compare_graph.JOBS["complete-loss"] = (*repo, replace(plan, tests=(), timeout=240))
    compare_graph.GROUPS = [("full",), ("graph",), ("prefix",)]
    compare_graph.run(args.repos, "complete-loss", args.out, False)


if __name__ == "__main__":
    main()

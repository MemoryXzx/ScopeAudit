"""Standalone workspace example. Uses generated code in a temporary Git folder."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from scopeaudit.automatic import Options, guard_prove  # noqa: E402
from scopeaudit.ci import report_files  # noqa: E402
from scopeaudit.guard import session  # noqa: E402
from scopeaudit.review_report import html_report, terminal  # noqa: E402

OLD = """from discount import rate
def test_limit():
    assert rate(80) == 1
"""
CODE = """def rate(total):
    return 1 if total <= 80 else 0
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--lang", choices=("en", "zh"), default="en")
    parser.add_argument(
        "--trust-example",
        action="store_true",
        help="also execute the generated fixture with pytest",
    )
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Pick a new directory")
    with tempfile.TemporaryDirectory(prefix="guard-example-") as temp:
        root = Path(temp).resolve()
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(
            ["git", "-c", "core.hooksPath=" + str(root / "no-hooks"), "init", "--quiet"],
            cwd=root,
            check=True,
            env=env,
        )
        (root / "discount.py").write_text(CODE, encoding="utf8")
        test = root / "test_discount.py"
        test.write_text(OLD, encoding="utf8")
        (root / "test_backup.py").write_text(
            OLD.replace("test_limit", "test_backup"), encoding="utf8"
        )
        session(root, "start")
        test.write_text(OLD.replace("== 1", "!= 0"), encoding="utf8")
        review, code = session(root, "check", lang=args.lang)
        options = Options(limit=2, search_limit=1, stop_on_loss=True)
        plan = guard_prove(root, "default", lang=args.lang, options=options)
        if code != 1 or plan["status"] != "PLANNED":
            raise RuntimeError("Unexpected static demo outcome")
        outputs = {"plan": plan}
        if args.trust_example:
            replay = guard_prove(
                root,
                "default",
                lang=args.lang,
                options=options,
                trust=True,
                expect_plan=plan["guard"]["plan_id"],
            )
            if replay["status"] != "LOSS" or replay["compensated"] != 1:
                raise RuntimeError("Expected a confirmed local loss and compensating test")
            outputs["replay"] = replay
        session(root, "clear")
    args.out.mkdir(parents=True, exist_ok=False)
    for ext, text in report_files(review).items():
        (args.out / ("review." + ext)).write_text(text, encoding="utf8")
    for name, result in outputs.items():
        (args.out / (name + ".html")).write_text(html_report(result), encoding="utf8")
        (args.out / (name + ".json")).write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf8"
        )
        print(terminal(result))
    print(args.out / "review.html")


if __name__ == "__main__":
    main()

"""Generate two static pages, including a searchable catalog from the actual analyzer."""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scopeaudit import __version__  # noqa: E402
from scopeaudit.static import RULES, rule_text  # noqa: E402

CLIENTS = {
    "codex": ".codex/hooks.json",
    "claude": ".claude/settings.local.json",
    "cursor": ".cursor/hooks.json",
}


def page(lang: str) -> str:
    zh = lang == "zh"

    def t(en: str, cn: str) -> str:
        return cn if zh else en

    def translate(match: re.Match[str]) -> str:
        return t(match[1], match[2])

    def block(m: re.Match[str]) -> str:
        return (
            '<div class="copywrap"><pre>'
            + html.escape(m[1])
            + '</pre><button type="button">'
            + t("Copy", "复制")
            + "</button></div>"
        )

    def agent(name: str, loc: str) -> str:
        hide = "" if name == "codex" else " hidden"
        return f"""<div data-content="{name}"{hide}>
        <pre data-copy>scopeaudit agent config --client {name}</pre>
        <p>{t("Review the output. To create a new project file", "先审查生成的配置。若想创建新的项目配置文件")} <code>{loc}</code>{t(", run the install command once. Do not overwrite existing hooks.", "，运行一次安装命令。已有设置请手动合并。")}</p>
        <pre data-copy>scopeaudit agent install --client {name}</pre>
        <p class="minor">{t("The start event pins the session. A stop can request one follow-up until the gate passes again. Inspect stored names with", "首次事件固定会话快照。门禁连续未通过时只提示一次，通过后可再次提醒。列出保存的快照请用")} <code>scopeaudit agent list</code>. {t("Remove a reviewed snapshot with", "确认后可清除指定快照")} <code>scopeaudit guard clear --name NAME</code>.</p></div>"""

    def item(rule: str) -> str:
        severity, title, advice = rule_text(rule, lang)
        return f'<details data-severity="{severity}"><summary><label class="{severity}">{severity}</label><code>{html.escape(rule)}</code>{html.escape(title)}</summary><p>{html.escape(advice)}</p></details>'

    markup = (ROOT / "site/template.html").read_text(encoding="utf8")
    out = re.sub(r"\{\{([^|{}]+)\|([^{}]*)\}\}", translate, markup)
    replacements = {
        "@CLIENTS@": "".join(agent(k, v) for k, v in CLIENTS.items()),
        "@MCP@": json.dumps(
            json.loads((ROOT / "examples/agents/mcp.json").read_bytes()), indent=2
        ),
        "@RULES@": "".join(item(k) for k in sorted([*RULES, "wider_predicate"])),
        "@LANG@": t("en", "zh-CN"),
        "@OTHER@": t("index.html", "en.html"),
        "@VERSION@": __version__,
        "@STABLE@": "1.4.0" if "rc" in __version__ else __version__,
        "@INSTALL@": f"./pytest_scopeaudit-{__version__}-py3-none-any.whl"
        if "rc" in __version__
        else f"--upgrade pytest-scopeaudit=={__version__}",
        "@ZH@": t("", " --lang zh"),
    }
    for key, value in replacements.items():
        out = out.replace(key, value)
    if "{{" in out or re.search("@[A-Z]+@", out):
        raise ValueError("Incomplete localization")
    return re.sub(r"<pre data-copy>(.*?)</pre>", block, out, flags=re.S)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    dest = parser.parse_args().out
    dest.mkdir(parents=True, exist_ok=False)
    for key, name in [("zh", "index.html"), ("en", "en.html")]:
        (dest / name).write_text(page(key), encoding="utf8", newline="\n")
    for f in ("style.css", "mark.svg", "app.js"):
        shutil.copyfile(ROOT / "site" / f, dest / f)
    (dest / ".nojekyll").touch()
    print(f"Built two offline pages and {len(RULES) + 1} catalog entries per page.")


if __name__ == "__main__":
    main()

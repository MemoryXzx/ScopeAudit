"""Detectors see two sources only. The scorer reads labels afterwards."""

from __future__ import annotations

import ast
import hashlib
import json
from html import escape
from importlib.resources import files
from pathlib import Path
from typing import Any

from .facts import Fact, parse
from .gitio import InputError
from .static import compare_sources
from .witness import priority, search

METHODS = {
    "count": "断言计数减少",
    "high": "仅高优先级",
    "review": "所有复核提示",
    "bounded": "有限取值 + 规则回退",
    "external": "外部预测",
}


def unique(pairs: list[tuple[str, Any]]) -> Fact:
    result: Fact = {}
    for k, v in pairs:
        if k in result:
            raise InputError("Duplicate JSON key")
        result[k] = v
    return result


def dataset(path: Path | None) -> tuple[list[Fact], str]:
    raw = (
        files("scopeaudit").joinpath("corpus.json").read_bytes()
        if path is None
        else path.read_bytes()
    )
    if len(raw) > 12 * 1024 * 1024:
        raise InputError("Dataset too large")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    if (
        not isinstance(data, dict)
        or data.get("format") != 1
        or not isinstance(data.get("cases"), list)
    ):
        raise InputError("Expected a format 1 dataset")
    cases: list[Fact] = data["cases"]
    seen = set()
    if not 1 <= len(cases) <= 5000:
        raise InputError("Expected 1..5000 paired examples")
    for row in cases:
        if (
            not isinstance(row, dict)
            or type(row.get("loss")) is not bool
            or not all(
                isinstance(row.get(k), str) and row[k] for k in ("id", "before", "after")
            )
            or row["id"] in seen
        ):
            raise InputError("Every pair needs unique id, before/after text and boolean loss")
        seen.add(row["id"])
        for key in ("family", "split"):
            tag = row.setdefault(key, "custom")
            if not isinstance(tag, str) or not tag.isprintable():
                raise InputError("Invalid case metadata")
    return cases, hashlib.sha256(raw).hexdigest()


def opaque(row: Fact) -> str:
    return hashlib.sha256(("scopeaudit-blind-v1:" + row["id"]).encode("utf-8")).hexdigest()[:24]


def export_inputs(cases: list[Fact], path: Path) -> None:
    # Use opaque IDs so a detector need not know the family or order in a pair.
    samples = [
        {"id": opaque(r), "before": r["before"], "after": r["after"]}
        for r in sorted(cases, key=opaque)
    ]
    with path.open("x", encoding="utf-8") as f:
        json.dump({"format": 1, "cases": samples}, f, ensure_ascii=False, indent=2)


def _count(blob: bytes) -> int:
    tree = ast.parse(blob)
    return sum(
        isinstance(x, ast.Assert)
        or (
            isinstance(x, ast.Call)
            and isinstance(x.func, ast.Attribute)
            and (x.func.attr.startswith("assert") or x.func.attr == "raises")
        )
        for x in ast.walk(tree)
    )


def predict(left: str, right: str) -> Fact:
    a, b = left.encode(), right.encode()
    name = "test_case.py"
    aa, bb = parse(name, a), parse(name, b)
    if "error" in aa or "error" in bb or not (aa["tests"] or bb["tests"]):
        raise InputError(
            "Unparseable or unsupported example. Use complete Python test definitions."
        )
    diff = compare_sources({name: aa}, {name: bb})
    proof = search(a, b)
    small = bool(diff["counts"]["high"])
    broad = diff["status"] == "REVIEW"
    return {
        "predictions": {
            "count": _count(a) > _count(b),
            "high": small,
            "review": broad,
            "bounded": priority(diff, proof),
        },
        "rules": [f["rule"] for f in diff["findings"]],
        "probes": proof,
    }


def metrics(rows: list[Fact], method: str) -> Fact:
    def count(expected: bool, predicted: bool) -> int:
        return sum(
            x["loss"] == expected and x["predictions"][method] == predicted for x in rows
        )

    tp, fp, tn, fn = (
        count(True, True),
        count(False, True),
        count(False, False),
        count(True, False),
    )

    def ratio(x: int, y: int) -> float | None:
        return round(x / y, 6) if y else None

    return {
        "n": len(rows),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
    }


def evaluate(
    path: Path | None = None, predictions: Path | None = None, export: Path | None = None
) -> Fact:
    cases, digest = dataset(path)
    extra: Fact = {}
    if predictions:
        obj = json.loads(predictions.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        if isinstance(obj, dict) and set(obj) == {opaque(r) for r in cases}:
            obj = {r["id"]: obj[opaque(r)] for r in cases}
        if (
            not isinstance(obj, dict)
            or set(obj) != {x["id"] for x in cases}
            or not all(type(v) is bool for v in obj.values())
        ):
            raise InputError("Need one boolean prediction per id, with no extras")
        extra = obj
    results = []
    for case in cases:
        scored = predict(case["before"], case["after"])
        if extra:
            scored["predictions"]["external"] = extra[case["id"]]
        results.append({k: case[k] for k in ("id", "family", "split", "loss")} | scored)
    if export:
        export_inputs(cases, export)
    methods = list(results[0]["predictions"])

    def summary(items: list[Fact]) -> Fact:
        return {k: metrics(items, k) for k in methods}

    def group(tag: str) -> Fact:
        return {
            label: summary([r for r in results if r[tag] == label])
            for label in sorted({r[tag] for r in results})
        }

    return {
        "source": "custom" if path else "finite-v1",
        "dataset_sha256": digest,
        "scores": summary(results),
        "splits": group("split"),
        "families": group("family"),
        "probe_cases": sum(bool(r["probes"]) for r in results),
        "results": results,
    }


def percent(v: float | None) -> str:
    return f"{v:.1%}" if v is not None else "—"


def terminal_score(d: Fact) -> str:
    lines = [
        "ScopeAudit evaluate · " + d["source"],
        "method     TP FP TN FN   precision recall F1",
    ]
    for key, r in d["scores"].items():
        lines.append(
            f"{key:10} {r['tp']:2} {r['fp']:2} {r['tn']:2} {r['fn']:2}   "
            + " ".join(percent(r[m]) for m in ("precision", "recall", "f1"))
        )
    return "\n".join(
        lines + ["Labels are specific to this dataset and its observation domain."]
    )


def html_score(d: Fact) -> str:
    from .locale_text import translator

    t = translator(d.get("lang", "en"))
    methods = (
        METHODS
        if d.get("lang") == "zh"
        else {
            "count": "Assertion count",
            "high": "High priority",
            "review": "Review queue",
            "bounded": "Bounded search with rule fallback",
            "external": "External predictions",
        }
    )

    def table(scores: Fact) -> str:
        rows = []
        for name, r in scores.items():
            cells = [
                methods[name],
                *(str(r[k]) for k in ("tp", "fp", "tn", "fn")),
                *(percent(r[k]) for k in ("precision", "recall", "f1")),
            ]
            rows.append("<tr>" + "".join("<td>" + escape(c) + "</td>" for c in cells) + "</tr>")
        return (
            f"<div><table><tr><th>{t('Method', '策略')}</th><th>TP</th><th>FP</th><th>TN</th><th>FN</th><th>{t('Precision', '精确率')}</th><th>{t('Recall', '召回率')}</th><th>F1</th></tr>"
            + "".join(rows)
            + "</table></div>"
        )

    groups = "".join("<h3>" + escape(k) + "</h3>" + table(v) for k, v in d["splits"].items())
    misses = []
    for case in d["results"]:
        bad = [methods[k] for k, p in case["predictions"].items() if p != case["loss"]]
        if bad:
            misses.append(
                "<li>"
                + escape(case["id"])
                + " · "
                + (t("Miss", "漏报") if case["loss"] else t("False positive", "误报"))
                + " · "
                + t(", ", "、").join(bad)
                + "</li>"
            )
    return f"""<!doctype html><html lang="{t("en", "zh-CN")}"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>ScopeAudit · {t("Evaluation", "检测器评测")}</title>
<style>body{{width:min(1000px,92%);margin:32px auto;color:#143331;font:15px/1.6 system-ui,sans-serif;background:#f1f5f4}}
table{{background:white;width:100%;border-collapse:collapse;white-space:nowrap}}div{{overflow:auto}}th,td{{text-align:left;border-bottom:1px solid #d4e3de;padding:8px 12px}}
th{{color:white;background:#145d53}}summary{{cursor:pointer}}details{{margin:16px 0;background:white;padding:16px}}code,li{{overflow-wrap:anywhere}}</style>
<h1>ScopeAudit · {t("Test weakening evaluation", "测试弱化检测评测")}</h1><p>{len(d["results"])} {t("cases", "组对照")} · {d["probe_cases"]} {t("cases with bounded models", "组可构造有限取值模型")}</p>
<p>{t("Results apply only to these labels. The built-in examples use finite input domains and cannot predict production results.", "分数仅针对本批标签。内置样例使用固定的有限输入域，无法外推到生产项目。")}</p>
{table(d["scores"])}{groups}<details><summary>{t("False positives and misses", "查看各策略的误报和漏报")}</summary><ul>{"".join(misses)}</ul></details>
<small>{t("Dataset", "数据标识")} <code>{d["dataset_sha256"]}</code></small></html>"""

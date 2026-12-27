"""One review order and gate explanation for the CLI, HTML and GitHub."""

from __future__ import annotations

import re
from urllib.parse import quote

from .facts import Fact
from .locale_text import translator
from .oracle import raw_priority


def queue(d: Fact, policy: str) -> list[Fact]:
    # A narrowed or replaced expectation can suppress a directional alert
    # only at its own old test location, never across the whole PR.
    suppressed = {
        (p["path"], p["test"], p["previous_line"])
        for p in d.get("predicate_changes", [])
        if p["relation"] in ("mixed", "narrower")
    }

    def annotate(s: Fact) -> Fact:
        high = s["severity"] == "high"
        item = s["severity"] in ("high", "review")
        if d.get("snapshot") or s.get("origin_view"):
            directional = high
        elif s.get("direction"):
            directional = True
        elif high:
            # Use the same raw rule exceptions as the directional decision.
            k = (s["path"], s["test"], s.get("old_line"))
            directional = raw_priority(s["rule"], k in suppressed)
        else:
            directional = False
        pending = s["severity"] == "unknown"
        blocks = (
            pending
            or (policy == "directional" and directional)
            or (policy == "review" and item)
            or (policy == "high" and high)
        )
        evidence = (
            "incomplete"
            if pending
            else (
                "example"
                if s.get("bounds") and s.get("example")
                else "conditional"
                if s.get("direction")
                else "structural"
            )
        )
        return {
            **s,
            "blocks": blocks,
            "directional_item": directional,
            "evidence_kind": evidence,
        }

    rows = [annotate(x) for x in d["signals"]]
    return sorted(
        rows,
        key=lambda s: (
            s["severity"] != "unknown",
            not s["blocks"],
            not s["directional_item"],
            s["severity"] != "high",
            s["severity"] == "info",
            bool(s.get("origin_view")),
        ),
    )


def guide(d: Fact, policy: str) -> Fact:
    rows = queue(d, policy)
    data: Fact = {
        "blocking": sum(s["blocks"] for s in rows),
        "directional": sum(s["directional_item"] for s in rows),
        "examples": sum(s["evidence_kind"] == "example" for s in rows),
        "review_first": [s["id"] for s in rows[:10] if s.get("id") and s["severity"] != "info"],
        "plan": None,
    }
    if (
        d["status"] == "REVIEW"
        and not d.get("snapshot")
        and not d.get("demo")
        and all(re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", d[k]) for k in ("base", "head"))
        and any(
            s["severity"] in {"review", "high"}
            and not s.get("origin_view")
            and s.get("category") != "integrity"
            for s in rows
        )
    ):
        # No paths, branch names, or other project-controlled shell arguments.
        base = d.get("policy", {}).get("revision")
        merge = (
            d.get("review_mode") == "pr"
            and d.get("merge_requested")
            and base != d["base"]
            and isinstance(base, str)
            and re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", base)
        )
        args = (
            f"scopeaudit prove --auto --base {base if merge else d['base']} --head {d['head']}"
        )
        if merge:
            args += " --merge-base"
        if d.get("extra_roots"):
            # A local invocation needs the user's extra paths. Keep any
            # repository-controlled names out of the generated shell command.
            data["extra_roots_required"] = True
        else:
            data["plan"] = args
    return data


def location(remote: str, rev: str, path: str, line: int | None) -> str:
    if len(quote(path, safe="/")) > 2048:
        return ""
    if not (
        re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?/[\w.-]+/[\w.-]+", remote)
        and re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", rev)
    ):
        return ""
    return (
        remote
        + "/blob/"
        + rev
        + "/"
        + quote(path, safe="/")
        + ("#L" + str(int(line)) if line else "")
    )


def badge(s: Fact, lang: str) -> str:
    t = translator(lang)
    if s["severity"] == "unknown":
        return t("Incomplete", "未完成检查")
    if s.get("blocks"):
        return t("Blocks", "触发门禁")
    if s.get("directional_item"):
        return t("Priority", "优先复核")
    if s["severity"] == "info":
        return t("Info", "信息")
    return t("Review", "待复核")


def contrast(s: Fact, lang: str) -> str:
    t = translator(lang)
    if bounds := s.get("bounds"):
        return f"x {bounds[0]} → x {bounds[1]}"
    if s.get("assumption") == "independent_boolean_operands":
        return t("Assumes independent conditions.", "假定各条件可独立取值。")
    if s.get("direction") == "sequence_position":
        return t("Assumes an ordered sequence.", "假定被测对象为有序序列。")
    if history := s.get("mock_history"):
        return f"{history['before']} → {history['after']}"
    return ""

"""Pair tests and individual checks; report review evidence, never developer intent."""

from __future__ import annotations

import json
import operator
from collections import Counter, defaultdict, deque
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from . import tolerances
from .catalog import EN
from .facts import Fact

# Severity is a review priority, not a probability of a bug.
RULES_ZH = {
    "ci_success_override": (
        "high",
        "CI 命令可能屏蔽失败",
        "复核测试失败时任务能否仍然通过。",
    ),
    "ci_command_fallback": (
        "review",
        "CI 命令新增成功兜底",
        "确认这一命令是否允许失败。",
    ),
    "ci_allow_failure": ("review", "CI 允许失败后继续", "核实该步骤是否应当只提示。"),
    "suppression_added": (
        "review",
        "新增或改变了消音注释",
        "核实忽略提示的范围和原因。",
    ),
    "equality_always_true": (
        "high",
        "相等比较现在恒为真",
        "确认不相等的值仍然能比较失败。",
    ),
    "access_check_removed": (
        "review",
        "访问控制装饰器消失",
        "确认是否迁移到等效检查。",
    ),
    "literal_shortcut": (
        "review",
        "特定输入新增固定返回分支",
        "核实边界特例是否符合通用业务规则。",
    ),
    "test_environment_branch": (
        "review",
        "按 pytest 环境改变返回行为",
        "确认单独区分测试模式的理由。",
    ),
    "snapshot_updated": (
        "review",
        "预期快照已更新",
        "结合实际行为复查记录的预期输出。",
    ),
    "snapshot_removed": ("review", "预期快照已移除", "核实对应测试是否迁移或失效。"),
    "integrity_incomplete": (
        "unknown",
        "附加审查未完成",
        "核实无法读取的文件和大小上限。",
    ),
    "mock_contract_relaxed": (
        "high",
        "放宽了 mock 的调用约束",
        "核对调用次数、关键参数及是否实际等待了协程。",
    ),
    "unreachable_check": (
        "high",
        "检查无法执行",
        "确认提前返回或恒假条件没有绕开本应执行的断言。",
    ),
    "assertion_swallowed": (
        "high",
        "断言失败可能被捕获并忽略",
        "检查异常处理是否让测试在断言失败时仍通过。",
    ),
    "fake_result_asserted": (
        "review",
        "直接检查了固定替身的返回值",
        "核对被测函数是否仍在运行，或改为检查真实调用者的行为。",
    ),
    "loop_cases_reduced": (
        "review",
        "断言循环的样例减少",
        "复核被移除的显式枚举值是否仍在其他用例中覆盖",
    ),
    "test_removed": (
        "high",
        "原测试标识消失",
        "查找替代用例或确认对应行为是否已经移除",
    ),
    "test_moved": ("info", "测试移动或改名", "函数体、参数和修饰器相同，请核对上下文"),
    "duplicate_definition": (
        "high",
        "同一作用域有重名测试",
        "后面的定义可能覆盖前者，核对两段代码",
    ),
    "skip_added": ("high", "新增跳过标记", "检查跳过原因和恢复测试的条件"),
    "skipif_added": ("review", "新增条件跳过", "确认当前平台和 CI 矩阵下仍会执行"),
    "skip_call_added": ("review", "新增运行期跳过", "检查跳过分支是否符合预期"),
    "xfail_added": ("review", "新增预期失败", "核对失败条件与严格模式"),
    "assertion_removed": ("high", "原有检查不再出现", "检查是否改用等价的辅助断言"),
    "generator_consumed": (
        "info",
        "生成器成员检查改为逐项执行",
        "已使用 all 消费同一组成员判断，请确认空列表的预期",
    ),
    "redundant_removed": (
        "info",
        "重复检查减少",
        "仍有相同结构的检查，注意调用是否有副作用",
    ),
    "key_presence_changed": (
        "review",
        "字段存在性要求反转",
        "旧检查读取字段，新检查要求缺失，或反之。核对规格及接口版本",
    ),
    "vacuous": ("high", "恒真检查", "核对表达式是否应该比较实际结果"),
    "unused_comparison": (
        "review",
        "比较结果未被使用",
        "若要检查计算结果，请补上 assert 或相应的断言方法",
    ),
    "generator_assert": (
        "high",
        "断言只检查生成器对象",
        "按意图使用 all 或 any，并确认是否允许空集合",
    ),
    "tuple_assert": ("high", "非空元组始终为真", "检查是否误把错误消息写进了元组"),
    "uncalled_mock": (
        "review",
        "没有调用 mock 断言方法",
        "确认是否遗漏了调用括号或参数",
    ),
    "exact_to_type": ("high", "精确值改为类型检查", "验证取值错误但类型正确时能否失败"),
    "exact_to_truth": ("high", "精确比较改为真值检查", "检查其他真值是否也被接受"),
    "constraint_relaxed": ("high", "约束放宽", "核对新增允许的取值，必要时验证边界"),
    "exception_broadened": ("high", "异常类型扩大", "确认其他错误不会被当成预期异常"),
    "exception_match_removed": (
        "review",
        "异常消息匹配消失",
        "核查异常消息约束是否仍有意义",
    ),
    "tolerance_relaxed": ("high", "数值容差增大", "复核误差上限与计算精度"),
    "parameter_removed": (
        "review",
        "参数化样例减少或替换",
        "检查关键边界是否仍有对应样例",
    ),
    "input_changed": ("review", "被测调用或输入发生变化", "核查原边界值是否仍被测试"),
    "expectation_changed": (
        "review",
        "比较条件或预期值改变",
        "核对规格，有可能是合理修正",
    ),
    "assertion_changed": ("review", "检查被改写", "无法仅凭语法判断强弱，请查看改动"),
    "support_changed": (
        "review",
        "测试配置或共享准备代码变化",
        "复查测试发现规则和共享依赖",
    ),
    "parse_error": ("unknown", "无法解析 Python 源码", "先处理语法或编码问题再核对"),
    "analysis_limit": (
        "unknown",
        "该文件无法完整分析",
        "请手动审查，不能据此认定无风险",
    ),
    "file_unavailable": (
        "unknown",
        "源码不可读或类型不支持",
        "请确认文件可用并使用普通文件",
    ),
}
RULES = {key: (value[0], *EN[key]) for key, value in RULES_ZH.items()}


def rule_text(rule: str, lang: str) -> tuple[str, str, str]:
    if rule == "wider_predicate":
        if lang == "zh":
            return ("review", "局部断言可能接受更多取值", "请确认是否符合预期。")
        return ("review", *EN[rule])
    return (RULES_ZH if lang == "zh" else RULES)[rule]


ORDER = {"high": 0, "review": 1, "unknown": 2, "info": 3}


def _stable(f: Fact, *, ignore_actions: bool = False) -> str:
    data = {k: v for k, v in f.items() if k != "line"}
    if ignore_actions:
        data.pop("receiver_index", None)
    return json.dumps(data, sort_keys=True)


def _change(a: Fact, b: Fact) -> str | None:
    old, new = a["kind"], b["kind"]
    if (
        a.get("hazard") == "generator_assert"
        and b.get("boolean")
        and not b.get("hazard")
        and a.get("member_generator")
        and a["member_generator"] == b.get("member_generator")
    ):
        return "generator_consumed"
    if (
        a.get("slot")
        and a.get("slot") == b.get("slot")
        and a.get("requires") != b.get("requires")
    ):
        return "key_presence_changed"
    if (
        a.get("boolean")
        and b.get("boolean")
        and a["left"] == b["left"]
        and old in {"Eq", "Is"}
        and new == "truth"
        and a.get("true")
    ):
        return None
    if b.get("hazard") and a.get("hazard") != b["hazard"]:
        return str(b["hazard"])
    if b.get("vacuous") and not a.get("vacuous"):
        return "vacuous"
    if old.startswith("mock:") and new.startswith("mock:") and a["left"] == b["left"]:

        def constraints(kind: str, row: Fact) -> set[str]:
            name = kind.removeprefix("mock:")
            facts = {
                "await" if "await" in name else "call",
                "never" if name.startswith("not_") else "some",
            }
            if "_once" in name:
                facts.add("once")
            if name.endswith("_with") or name.startswith("any_"):
                facts.add("args:" + row["right"])
            if name.endswith("_with"):
                facts.add("last")
            return facts

        was_mock, now_mock = constraints(old, a), constraints(new, b)
        if now_mock < was_mock:
            return "mock_contract_relaxed"
        return None if was_mock <= now_mock else "expectation_changed"
    if old == new == "raises":
        if not a["broad"] and b["broad"] and (not b["right"] or a["right"] == b["right"]):
            return "exception_broadened"
        if a["right"] and not b["right"] and a["left"] == b["left"]:
            return "exception_match_removed"
        if a["broad"] and not b["broad"]:
            return None
        if (a["left"], a["right"]) == (b["left"], b["right"]):
            return None
        if a["left"] == b["left"] and not a["right"] and b["right"]:
            return None
        return "expectation_changed"
    if a["left"] != b["left"]:
        if a.get("callee") and a.get("callee") == b.get("callee"):
            return "input_changed"
        return "assertion_changed"
    if old == new == "approx" and a["right"] == b["right"]:
        if "unittest_tolerance" in a or "unittest_tolerance" in b:
            was, now = a.get("unittest_tolerance"), b.get("unittest_tolerance")
            if not was or not now or was[0] != now[0]:
                return "expectation_changed"
            looser = now[1] < was[1] if was[0] == "places" else now[1] > was[1]
            return "tolerance_relaxed" if looser else None
        result = tolerances.direction(a.get("tolerance"), b.get("tolerance"))
        if result == "wider":
            return "tolerance_relaxed"
        if result in ("narrower", "no_difference_found"):
            return None
        return "expectation_changed"
    eq = {"Eq", "Is"}
    if old in eq and new == "type":
        return "expectation_changed" if a.get("none") else "exact_to_type"
    if old in eq and new == "truth" and a.get("truth"):
        return "exact_to_truth"

    # A known strict subset is strengthening. An unrelated replacement
    # still needs review, even if a finite witness search found no loss.
    def expands(x: Fact, y: Fact) -> bool:
        if x["kind"] not in eq:
            return False
        if y["kind"] == "In":
            return x["right"] in y.get("allowed", []) and len(set(y["allowed"])) > 1
        if y["kind"] == "IsNot":
            return bool(y.get("none") and x.get("literal") and not x.get("none"))
        return bool(
            x["kind"] == "Eq"
            and y["kind"] == "NotEq"
            and x.get("literal")
            and x.get("rhs_type") == y.get("rhs_type")
            and x["right"] != y["right"]
        )

    if expands(a, b):
        return "constraint_relaxed"
    if expands(b, a) and b.get("literal") and (old != "In" or a.get("literal_options")):
        return None
    if (
        old == "approx"
        and new == "Eq"
        and a["right"] == b["right"]
        and a.get("tolerance")
        and b.get("number") is not None
    ):
        return None
    if old == "Eq" and new == "approx" and a["right"] == b["right"]:
        if "unittest_tolerance" in b:
            unit = b.get("unittest_tolerance")
            if unit is None:
                return "expectation_changed"
            if unit[0] == "delta" and unit[1] == 0:
                return None
            return "constraint_relaxed"
        profile = b.get("tolerance")
        if not profile:
            return "expectation_changed"
        return "constraint_relaxed" if any(profile.values()) else None
    if old == new == "In" and a.get("allowed") and b.get("allowed"):
        was, now = set(a["allowed"]), set(b["allowed"])
        if was < now:
            return "constraint_relaxed"
        if now <= was and a.get("literal_options") and b.get("literal_options"):
            return None
    if old in ("truth", "type") and new in eq and b.get("truth"):
        return None
    rel: dict[str, Callable[[float, float], bool]] = {
        "Gt": operator.gt,
        "GtE": operator.ge,
        "Lt": operator.lt,
        "LtE": operator.le,
    }
    x, y = a.get("number"), b.get("number")
    if x is not None and y is not None:
        if old == "Eq" and new in rel and rel[new](x, y):
            return "constraint_relaxed"
        if new == "Eq" and old in rel and rel[old](y, x):
            return None
        for strict, weak, op in [
            ("Gt", "GtE", operator.gt),
            ("Lt", "LtE", operator.lt),
        ]:
            if old in (strict, weak) and new in (strict, weak):
                if op(x, y) or (x == y and old == strict and new == weak):
                    return "constraint_relaxed"
                return None
    if old == new and a["right"] == b["right"]:
        return None
    return "expectation_changed"


def _pair(
    a: list[Fact], b: list[Fact]
) -> tuple[list[tuple[Fact, Fact]], list[Fact], list[Fact]]:
    """Match unchanged checks before modified ones. No positional zip after reordering."""
    old = dict(enumerate(a))
    new = dict(enumerate(b))
    # Preserve the surrounding sequence before matching the remaining checks
    # as a multiset. Otherwise deleting the second of three identical asserts
    # incorrectly points to the last one, possibly in another section.
    if max(len(a), len(b)) <= 500:
        left, right = list(map(_stable, a)), list(map(_stable, b))
        if len(set(left)) < len(left) or len(set(right)) < len(right):
            prefix = 0
            while prefix < min(len(left), len(right)) and left[prefix] == right[prefix]:
                old.pop(prefix)
                new.pop(prefix)
                prefix += 1
            for i0, j0, size in SequenceMatcher(
                None, left[prefix:], right[prefix:], autojunk=False
            ).get_matching_blocks():
                for off in range(size):
                    old.pop(prefix + i0 + off)
                    new.pop(prefix + j0 + off)
    matches = []
    # Pair a literal lookup to its explicit absence check before generic
    # callee matching. Repeated uses of the same key remain ambiguous.
    slot_counts = Counter(x["slot"] for x in (*a, *b) if "slot" in x)
    rules: list[Callable[[Fact], str]] = [
        _stable,
        lambda f: (
            (f["kind"] + ":" + "|".join(sorted([f["left"], f["right"]])))
            if f["kind"] in ("Eq", "NotEq") and f["right"]
            else ""
        ),
        lambda f: f.get("member_generator", ""),
        lambda f: f.get("raise_site", ""),
        lambda f: f.get("slot", "") if slot_counts[f.get("slot", "")] == 2 else "",
        lambda f: f["left"],
        lambda f: f.get("callee", ""),
        lambda f: f["kind"] if f["kind"] == "raises" else "",
        lambda f: f["kind"] + ":" + f["right"] if f["kind"] in {"In", "NotIn"} else "",
    ]
    for i, rule in enumerate(rules):
        index: dict[str, deque[int]] = defaultdict(deque)
        for j, f in new.items():
            if key := rule(f):
                index[key].append(j)
        for j, f in list(old.items()):
            if indexes := index.get(rule(f)):
                g = new.pop(indexes.popleft())
                old.pop(j)
                if i:
                    matches.append((f, g))
    if len(old) == len(new) == 1:
        # Do not force a one-to-one match between a fixed-value check and
        # another copy of an already retained relation. The old literal is
        # gone even if both operand orders are meaningful for overloaded ==.
        prior, current = next(iter(old.values())), next(iter(new.values()))
        repeated_relation = (
            prior.get("literal")
            and prior["kind"] in {"Eq", "Is"}
            and current["kind"] in {"Eq", "Is", "NotEq", "IsNot"}
            and not current.get("literal")
            and prior["left"] in {current["left"], current["right"]}
            and any(
                atom is not current
                and atom["kind"] == current["kind"]
                and {atom["left"], atom["right"]} == {current["left"], current["right"]}
                for atom in b
            )
        )
        if not repeated_relation:
            matches.append((old.popitem()[1], new.popitem()[1]))
    return matches, list(old.values()), list(new.values())


def compare_sources(
    before: dict[str, Fact], after: dict[str, Fact], *, support: tuple[str, ...] = ()
) -> Fact:
    findings: list[Fact] = []

    def emit(
        rule: str,
        path: str,
        test: str = "",
        line: int | None = None,
        previous: int | None = None,
        **details: Any,
    ) -> None:
        severity, title, hint = RULES[rule]
        if rule in {"test_removed", "assertion_removed"} and previous in old[path, name].get(
            "recheck_move", ()
        ):
            severity = "review"
        findings.append(
            {
                "rule": rule,
                "severity": severity,
                "path": path,
                "test": test,
                "line": line,
                "previous_line": previous,
                "title": title,
                "advice": hint,
                **details,
            }
        )

    for path in support:
        emit("support_changed", path)
    old: dict[tuple[str, str], Fact] = {}
    new: dict[tuple[str, str], Fact] = {}
    for path in sorted(before.keys() | after.keys()):
        left, right = before.get(path, {}), after.get(path, {})
        if "error" in left or "error" in right:
            bad = right if "error" in right else left
            emit(bad["error"], path, line=right.get("line"), previous=left.get("line"))
            continue
        for catalog, src in [(old, left), (new, right)]:
            catalog.update(
                {(path, name): facts for name, facts in src.get("tests", {}).items()}
            )

    def shape(f: Fact) -> str:
        return str((f["body"], f["signature"], f["decorators"], f["async"]))

    added = set(new) - set(old)
    missing = set(old) - set(new)
    candidates: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for k in added:
        candidates[shape(new[k])].append(k)
    removed_counts = Counter(shape(old[k]) for k in missing)
    moved = 0
    moves = set()
    for key in sorted(missing):
        path, name = key
        was = old[key]
        peers = candidates[shape(was)]
        if len(peers) == 1 and removed_counts[shape(was)] == 1:
            dest = peers[0]
            emit(
                "test_moved",
                dest[0],
                dest[1],
                new[dest]["line"],
                was["line"],
                previous_path=path,
                previous_test=name,
            )
            moved += 1
            moves.add(dest)
        else:
            emit("test_removed", path, name, None, was["line"])
    for key, now in sorted(new.items()):
        path, name = key
        prev = old.get(key)
        if len(now["lines"]) > 1 and (not prev or len(now["lines"]) > len(prev["lines"])):
            emit(
                "duplicate_definition",
                path,
                name,
                now["line"],
                occurrences=now["lines"],
            )
        if key in moves:
            continue
        for mark, loc in now["marks"].items():
            if not prev or mark not in prev["marks"]:
                emit(mark + "_added", path, name, loc)
        previous_hazards = Counter(
            (z["rule"], z["key"]) for z in (prev or {}).get("hazards", [])
        )
        for warning in now.get("hazards", []):
            kind = warning["rule"], warning["key"]
            if previous_hazards[kind]:
                previous_hazards[kind] -= 1
            else:
                emit(warning["rule"], path, name, warning["line"])
        unused = Counter(a["key"] for a in (prev or {}).get("unused", []))
        for statement in now.get("unused", []):
            if unused[statement["key"]]:
                unused[statement["key"]] -= 1
            else:
                emit("unused_comparison", path, name, statement["line"])
        if not prev:
            for atom in now["checks"]:
                if atom.get("hazard") or atom.get("vacuous"):
                    emit(atom.get("hazard", "vacuous"), path, name, atom["line"])
            continue
        if now == prev:
            continue
        for label, prior_loops in prev.get("loops", {}).items():
            current_loops = now.get("loops", {}).get(label, [])
            if len(prior_loops) == len(current_loops) == 1:
                a0, b0 = prior_loops[0], current_loops[0]
                removed_values = set(a0["values"]) - set(b0["values"])
                if removed_values and len(set(b0["values"])) < len(set(a0["values"])):
                    emit(
                        "loop_cases_reduced",
                        path,
                        name,
                        b0["line"],
                        a0["line"],
                        removed=len(removed_values),
                    )
        for subject, assignment in now.get("bindings", {}).items():
            prior = prev.get("bindings", {}).get(subject)
            if prior and assignment["value"] != prior["value"]:
                emit(
                    "input_changed",
                    path,
                    name,
                    assignment["line"],
                    prior["line"],
                    via="local_assignment",
                )
        for marker, values in prev["params"].items():
            current = now["params"].get(marker, [])
            dropped = sum((Counter(values) - Counter(current)).values())
            if dropped:
                emit(
                    "parameter_removed",
                    path,
                    name,
                    now["line"],
                    prev["line"],
                    removed=dropped,
                )
        matches, removed, inserted = _pair(prev["checks"], now["checks"])
        for a, b in matches:
            rule = _change(a, b)
            if rule:
                emit(
                    rule,
                    path,
                    name,
                    b["line"],
                    a["line"],
                    before=a["kind"],
                    after=b["kind"],
                )
        retained = {_stable(f) for f in now["checks"]}
        actions = {
            _stable(f, ignore_actions=True) for f in now["checks"] if "receiver_index" in f
        }
        for atom in removed:
            rule = "redundant_removed" if _stable(atom) in retained else "assertion_removed"
            details: Fact = {"before": atom["kind"]}
            if (
                rule == "assertion_removed"
                and actions
                and _stable(atom, ignore_actions=True) in actions
            ):
                details["severity"] = "review"
            emit(rule, path, name, None, atom["line"], **details)
        for atom in inserted:
            if atom.get("hazard") or atom.get("vacuous"):
                emit(atom.get("hazard", "vacuous"), path, name, atom["line"])
    findings.sort(
        key=lambda f: (
            ORDER[f["severity"]],
            f["path"],
            f["line"] or f["previous_line"] or 0,
            f["rule"],
        )
    )
    counts = Counter(f["severity"] for f in findings)
    state = (
        "PARTIAL"
        if counts["unknown"]
        else "REVIEW"
        if counts["high"] or counts["review"]
        else "NO_SIGNAL"
    )
    return {
        "status": state,
        "counts": {k: counts[k] for k in ORDER},
        "findings": findings,
        "old_tests": len(old),
        "new_tests": len(new),
        "matched_moves": moved,
        "scanned_files": len(before.keys() | after.keys()),
    }

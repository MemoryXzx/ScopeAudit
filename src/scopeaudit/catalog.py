"""Stable finding IDs, separate from the language used to present them."""

from __future__ import annotations

from .gitio import InputError

LANGUAGES = ("en", "zh")


def language(value: object) -> str:
    if not isinstance(value, str) or value not in LANGUAGES:
        raise InputError("Expected lang to be en or zh")
    return value


EN: dict[str, tuple[str, str]] = {
    "ci_success_override": (
        "A CI command now masks failure",
        "Check whether test errors still fail the job.",
    ),
    "ci_command_fallback": (
        "A CI command now has a success fallback",
        "Confirm whether the command is optional.",
    ),
    "ci_allow_failure": (
        "A CI step can now continue after failure",
        "Confirm this step is intentionally advisory.",
    ),
    "suppression_added": (
        "A suppression was added or changed",
        "Check the scope and reason for hiding the diagnostic.",
    ),
    "equality_always_true": (
        "Equality now unconditionally returns True",
        "Check that unequal values can still fail comparisons.",
    ),
    "access_check_removed": (
        "An access control decorator disappeared",
        "Verify where the equivalent check now lives.",
    ),
    "literal_shortcut": (
        "An input literal now selects a constant return",
        "Check legitimate special cases against the general behavior.",
    ),
    "test_environment_branch": (
        "Return behavior depends on the pytest environment",
        "Check why test execution needs a separate behavior.",
    ),
    "snapshot_updated": (
        "An expected snapshot was updated",
        "Inspect the recorded output alongside the behavior change.",
    ),
    "snapshot_removed": (
        "An expected snapshot disappeared",
        "Confirm the check has moved or is obsolete.",
    ),
    "integrity_incomplete": (
        "Additional review incomplete",
        "Check unavailable files and the snapshot limits.",
    ),
    "mock_contract_relaxed": (
        "A mock lost a call constraint",
        "Check the count, arguments and whether an async call was awaited.",
    ),
    "unreachable_check": (
        "A check cannot run",
        "Check whether an early return or a constant false condition bypasses the assertion.",
    ),
    "assertion_swallowed": (
        "An assertion failure may be swallowed",
        "Check whether a failed assertion can still leave this test green.",
    ),
    "fake_result_asserted": (
        "The assertion checks a constant test double directly",
        "Confirm the real implementation still runs or check the behavior of its caller.",
    ),
    "loop_cases_reduced": (
        "A loop exercises fewer cases",
        "Check whether another test still covers the removed boundary values.",
    ),
    "test_removed": (
        "A test disappeared",
        "Locate a replacement test or confirm the behavior was retired.",
    ),
    "test_moved": (
        "Possible test move or rename",
        "The body, arguments and decorators match. Check the surrounding fixtures.",
    ),
    "duplicate_definition": (
        "Duplicate test name",
        "A later definition can hide the previous test.",
    ),
    "skip_added": ("A skip marker was added", "Confirm why the test should no longer run."),
    "skipif_added": (
        "A conditional skip was added",
        "Check which platforms and CI jobs still run this test.",
    ),
    "skip_call_added": ("A runtime skip was added", "Inspect the branch that stops the test."),
    "xfail_added": (
        "A failure is now expected",
        "Check the reason, scope and strictness of xfail.",
    ),
    "assertion_removed": (
        "An assertion disappeared",
        "Check whether an equivalent assertion moved into a helper or another test.",
    ),
    "generator_consumed": (
        "The generator is now consumed",
        "The same membership checks run through all(). Decide whether an empty result is valid.",
    ),
    "redundant_removed": (
        "A repeated assertion disappeared",
        "A matching assertion remains. Check for calls with side effects.",
    ),
    "key_presence_changed": (
        "The key requirement changed",
        "A lookup and a missing-key check enforce different contracts.",
    ),
    "vacuous": (
        "An assertion is always true",
        "Check whether the expression should compare the computed result.",
    ),
    "unused_comparison": (
        "A comparison result is discarded",
        "If this is an expected result, check the expected value and add assert.",
    ),
    "generator_assert": (
        "The assertion checks a generator object",
        "Use all() or any() to consume the checks. Decide whether empty input should pass.",
    ),
    "tuple_assert": (
        "A nonempty tuple is always truthy",
        "Check whether the assertion message is inside the tuple.",
    ),
    "uncalled_mock": (
        "A mock assertion was referenced without calling it",
        "Check for missing parentheses or arguments.",
    ),
    "exact_to_type": (
        "An exact value became a type check",
        "Try a different value of the expected type.",
    ),
    "exact_to_truth": (
        "An exact value became a truthiness check",
        "Try a different truthy value.",
    ),
    "constraint_relaxed": (
        "An assertion may accept more values",
        "Check the newly accepted values against the intended contract.",
    ),
    "exception_broadened": (
        "More exception types may pass",
        "Check whether an unrelated failure could now satisfy this test.",
    ),
    "exception_match_removed": (
        "The exception message check disappeared",
        "Confirm whether the message is part of the contract.",
    ),
    "tolerance_relaxed": (
        "Numeric tolerance increased",
        "Check the tolerance against the expected precision.",
    ),
    "parameter_removed": (
        "A parameterized case changed or disappeared",
        "Check whether the original boundary is still exercised.",
    ),
    "input_changed": (
        "The call or test input changed",
        "Check whether the previous input is covered elsewhere.",
    ),
    "expectation_changed": (
        "The expected outcome changed",
        "Check this against the intended specification.",
    ),
    "assertion_changed": (
        "An assertion was rewritten",
        "Review which outcomes the test should accept.",
    ),
    "support_changed": (
        "Test configuration or shared setup changed",
        "Review collection rules and shared fixtures.",
    ),
    "parse_error": (
        "Could not parse the Python source",
        "Check syntax, encoding and the Python version used for review.",
    ),
    "analysis_limit": (
        "Analysis did not cover the entire file",
        "Inspect the file manually before accepting this result.",
    ),
    "file_unavailable": (
        "Source unavailable or unsupported",
        "Check that the path resolves to an ordinary readable source file.",
    ),
    "wider_predicate": (
        "A condition may accept more values",
        "Check whether the broader behavior is intentional.",
    ),
}

FAMILY = {
    "mapping_subset": ("full mapping changed to a single field", "完整字典改为局部检查"),
    "boolean_clause": ("boolean clause", "布尔条件"),
    "sequence_position": ("specific position changed to membership", "固定位置改为任意成员"),
    "mock_count": ("nonnegative mock call count", "非负调用计数"),
    "offset_equality": ("exact difference replaced by a bound", "精确差值改为单侧限制"),
    "linear": ("two-variable integer bound", "双变量整数边界"),
    "offset": ("relative numeric bound", "动态数值边界"),
    "duration": ("duration bound", "时长边界"),
    "sequence_order": ("element order", "序列顺序"),
    "sequence_member": ("one member instead of the full sequence", "完整序列改为仅查成员"),
    "multiplicity": ("duplicate counts", "重复元素的个数"),
    "whitespace": ("whitespace normalization", "空白归一化"),
    "text_affix": ("text fragment", "固定文本片段"),
    "exception": ("exception types", "异常类型"),
    "message": ("exception message", "异常消息"),
    "identity": ("object identity", "对象身份"),
    "text": ("text matching", "文本约束"),
    "scalar": ("value constraint", "标量约束"),
    "order": ("ordering", "大小关系"),
    "membership": ("membership", "成员范围"),
    "tolerance": ("numeric tolerance", "误差范围"),
    "key_presence": ("key presence", "字段是否存在"),
    "boolean": ("boolean condition", "布尔值约束"),
}


def family(name: str, lang: str) -> str:
    return FAMILY.get(name, (name.replace("_", " "), name))[int(lang == "zh")]

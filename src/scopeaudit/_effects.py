"""Bounded operation masks for trusted discovery.

No sample values, fingerprints, argument names or test literals are exported.
Each bit asks whether a fixed operation would affect an exact built-in value.
A changed bit is only a hypothesis. Verification still runs the mutated source.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import FrameType
from typing import Any

MAX_TEXT = 4096
MAX_ELEMENTS = 128
MAX_SLOTS = 24000
MAX_SAMPLES = 160000
MAX_ARGS = 10


@dataclass(frozen=True)
class Operation:
    name: str
    transform: str
    priority: int
    output_only: bool = False


# Transformations are independent of any observed literal, branch, or test ID.
# Exactly one occurrence of $ is substituted with a product expression.
OPS = (
    Operation("absolute", "abs($)", 86),
    Operation("truncate", "int($)", 88),
    Operation("float-roundtrip", "int(float($))", 94),
    Operation("zero-fallback", "(($) or 1)", 64),
    Operation("strip", "($).strip()", 78),
    Operation("collapse-spaces", "' '.join(($).split())", 65),
    Operation("drop-escapes", r"($).replace('\\', '')", 87),
    Operation("first-line", r"($).partition('\n')[0]", 68),
    Operation("ascii", "($).encode('ascii', 'ignore').decode('ascii')", 81),
    Operation("lower", "($).lower()", 55),
    Operation("upper", "($).upper()", 54),
    Operation("omit-empty", "[_e for _e in ($) if _e]", 85),
    Operation("deduplicate", "list(dict.fromkeys($))", 76),
    Operation("sort", "sorted($)", 74),
    Operation("omit-empty-fields", "{_k:_e for _k,_e in ($).items() if _e}", 84),
    Operation("empty-as-none", "(($) or None)", 63, True),
    Operation("always-true", "(lambda _v: True)($)", 67, True),
    Operation("always-false", "(lambda _v: False)($)", 67, True),
    Operation("right-strip", "($).rstrip()", 76),
    Operation("leading-strip", "($).lstrip()", 76),
    Operation("line-endings", r"($).replace('\r\n', '\n')", 85),
    Operation("drop-zero-prefix", "($).lstrip('0')", 52),
    Operation("drop-suffix", "($).rstrip('/')", 71),
    Operation("strip-quotes", r"""($).strip("'\"")""", 63),
    # Fixed transformations only, with no predicates derived from test inputs.
    Operation("drop-query", r"($).partition('?')[0]", 80),
    Operation("drop-fragment", r"($).partition('#')[0]", 77),
    Operation("first-field", r"($).partition(',')[0]", 62),
    Operation("drop-extension", r"($).split('.', 1)[0]", 51),
    Operation("path-separator", r"($).replace('\\', '/')", 76),
    Operation("drop-time", r"($).partition('T')[0]", 48),
    Operation("hyphen", r"($).replace('-', '_')", 58),
    Operation("collapse-slash", r"($).replace('//', '/')", 78),
    Operation("whole-seconds", "round($, 3)", 72),
    Operation("truncate-byte", "(($) % 256)", 48),
    Operation("first-element", "($)[:1]", 74),
    Operation("unique-pairs", "tuple(dict.fromkeys($))", 73),
    Operation("omit-null", "{_k:_e for _k,_e in ($).items() if _e is not None}", 88),
    Operation("bytes-strip", "($).strip()", 80),
)
LEGACY_MASK = (1 << next(i for i, op in enumerate(OPS) if op.name == "drop-query")) - 1
BITS = {op.name: 1 << idx for idx, op in enumerate(OPS)}


DEFAULTS = ("None", "True", "False", "0", "''")
DEFAULT_MASK = {name: 1 << (len(OPS) + i) for i, name in enumerate(DEFAULTS)}


def default_bits(value: Any) -> tuple[int, int]:
    """Only exact primitive defaults. Never compare against user objects."""
    if not _plain(value):
        return 0, 0
    bit = 0
    if value is None:
        bit = DEFAULT_MASK["None"]
    elif type(value) is bool:
        bit = DEFAULT_MASK["True" if value else "False"]
    elif type(value) is int and not value:
        bit = DEFAULT_MASK["0"]
    elif type(value) is str and not value:
        bit = DEFAULT_MASK["''"]
    mask = sum(DEFAULT_MASK.values())
    return mask, mask ^ bit


def _mask(*names: str) -> int:
    return sum(BITS[k] for k in names)


INT = _mask("truncate-byte", "absolute", "float-roundtrip", "zero-fallback")
REAL = _mask("whole-seconds", "absolute", "truncate", "zero-fallback")
BOOL = _mask("always-true", "always-false")
TEXT_DELIMS = (
    ("?", "drop-query"),
    ("#", "drop-fragment"),
    (",", "first-field"),
    (".", "drop-extension"),
    ("\\", "path-separator"),
    ("T", "drop-time"),
    ("-", "hyphen"),
    ("//", "collapse-slash"),
)
STRING = _mask(
    *(name for _, name in TEXT_DELIMS),
    "strip",
    "collapse-spaces",
    "drop-escapes",
    "first-line",
    "ascii",
    "lower",
    "upper",
    "empty-as-none",
    "right-strip",
    "leading-strip",
    "line-endings",
    "drop-zero-prefix",
    "drop-suffix",
    "strip-quotes",
)


def _plain(v: Any) -> bool:
    cls = type(v)
    return (
        v is None
        or cls is str
        or cls is bytes
        or cls is int
        or cls is float
        or cls is bool
        or cls is list
        or cls is tuple
        or cls is dict
    )


def _text_bits(s: str) -> int:
    changed = 0
    if s.strip() != s:
        changed |= BITS["strip"]
        if s.rstrip() != s:
            changed |= BITS["right-strip"]
        if s.lstrip() != s:
            changed |= BITS["leading-strip"]
    if " ".join(s.split()) != s:
        changed |= BITS["collapse-spaces"]
    if "\\" in s:
        changed |= BITS["drop-escapes"]
    if "\n" in s:
        changed |= BITS["first-line"]
    if "\r\n" in s:
        changed |= BITS["line-endings"]
    if not s.isascii():
        changed |= BITS["ascii"]
    if s.lower() != s:
        changed |= BITS["lower"]
    if s.upper() != s:
        changed |= BITS["upper"]
    if s.startswith("0"):
        changed |= BITS["drop-zero-prefix"]
    if s.endswith("/"):
        changed |= BITS["drop-suffix"]
    if s and (s[0] in "'\"" or s[-1] in "'\""):
        changed |= BITS["strip-quotes"]
    for delimiter, op in TEXT_DELIMS:
        if delimiter in s:
            changed |= BITS[op]
    return changed or (0 if s else BITS["empty-as-none"])


def effects(v: Any) -> tuple[int, int]:
    """Applicable to this observation, would change this observation.

    Do not iterate subclasses or invoke repr, equality, hashing, truthiness or
    ordering hooks on user objects. A missed observation invalidates a class.
    """
    cls = type(v)
    if cls is bool:
        return BOOL, BITS["always-false" if v else "always-true"]
    if cls is int:
        if v.bit_length() > 1023:
            return 0, 0
        changed = BITS["absolute"] if v < 0 else BITS["zero-fallback"] if not v else 0
        if v.bit_length() > 53 and int(float(v)) != v:
            changed |= BITS["float-roundtrip"]
        if v < 0 or v > 255:
            changed |= BITS["truncate-byte"]
        return INT, changed
    if cls is float:
        import math

        if not math.isfinite(v):
            return 0, 0
        changed = BITS["absolute"] if v < 0 else BITS["zero-fallback"] if not v else 0
        if not v.is_integer():
            changed |= BITS["truncate"]
        if round(v, 3) != v:
            changed |= BITS["whole-seconds"]
        return REAL, changed
    if cls is str and len(v) <= MAX_TEXT:
        return STRING, _text_bits(v)
    if cls is tuple or cls is bytes or cls is list or cls is dict:
        empty = BITS["empty-as-none"]
        ok, changed = empty, 0 if v else empty
        if len(v) > MAX_ELEMENTS:
            return ok, changed
        if cls is tuple or cls is list or cls is bytes:
            ok |= BITS["first-element"]
            if len(v) > 1:
                changed |= BITS["first-element"]
        if cls is tuple and all(type(i) is str and len(i) <= 128 for i in v):
            ok |= BITS["unique-pairs"]
            if len(set(v)) != len(v):
                changed |= BITS["unique-pairs"]
        if cls is bytes:
            ok |= BITS["bytes-strip"]
            if v.strip() != v:
                changed |= BITS["bytes-strip"]
        if cls is list and all(_plain(i) for i in v):
            ok |= BITS["omit-empty"]
            if not all(v):
                changed |= BITS["omit-empty"]
            if all(type(i) is int and i.bit_length() <= 128 for i in v) or all(
                type(i) is str and len(i) <= 128 for i in v
            ):
                ok |= BITS["deduplicate"] | BITS["sort"]
                if len(v) != len(set(v)):
                    changed |= BITS["deduplicate"]
                if any(a > b for a, b in zip(v, v[1:], strict=False)):
                    changed |= BITS["sort"]
        if cls is dict and all(type(k) is str and _plain(i) for k, i in v.items()):
            ok |= BITS["omit-null"] | BITS["omit-empty-fields"]
            if any(i is None for i in v.values()):
                changed |= BITS["omit-null"]
            if not all(v.values()):
                changed |= BITS["omit-empty-fields"]
        return ok, changed
    return 0, 0


class Spectrum:
    """Remember intersections of applicable operators, unions of observed effects.

    Negative slots are argument positions. Positive slots are return lines.
    A complete per-site intersection avoids pretending an unobserved type is safe.
    """

    def __init__(self) -> None:
        self.values: dict[tuple[str, str, int], list[int]] = {}
        self.focus: dict[tuple[str, str, int], dict[str, int]] = {}
        self.count = 0
        self.limited = False

    def add(self, loc: tuple[str, str], slot: int, value: Any, focus: str) -> None:
        if self.limited:
            return
        self.count += 1
        if self.count > MAX_SAMPLES or len(self.values) >= MAX_SLOTS:
            self.limited = True
            return
        key = (*loc, slot)
        record = self.values.get(key)
        if record is not None and not record[0]:
            return
        try:
            ok, change = effects(value)
            if slot < 0 and (ok or value is None):
                domain, delta = default_bits(value)
                ok |= domain
                change |= delta
        except (ValueError, OverflowError, RuntimeError, IndexError, KeyError, TypeError):
            ok, change = 0, 0
        if record is None:
            self.values[key] = [ok, change]
        else:
            record[0] &= ok
            record[1] |= change
        if focus and change:
            owners = self.focus.setdefault(key, {})
            owners[focus] = owners.get(focus, 0) | change

    def arguments(self, frame: FrameType, loc: tuple[str, str], focus: str) -> None:
        if self.limited:
            return
        code = frame.f_code
        n = min(MAX_ARGS, code.co_argcount + code.co_kwonlyargcount)
        if not n:
            return
        local = frame.f_locals
        for i, name in enumerate(code.co_varnames[:n]):
            if name not in {"cls", "self"}:
                self.add(loc, -1 - i, local.get(name), focus)

    def export(self) -> list[tuple[str, str, int, int, int, dict[str, int]]]:
        if self.limited:
            return []
        return [
            (*k, bits[0], bits[1], self.focus.get(k, {}))
            for k, bits in sorted(self.values.items())
            if bits[0]
        ]

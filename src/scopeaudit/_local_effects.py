"""Bounded CPython expression profiles. Export source positions and operation masks only."""

from __future__ import annotations

import dis
from types import CodeType, FrameType
from typing import Any

from ._effects import effects

# Entries use byte columns like the AST. Do not simulate a statement or
# re-evaluate a property. A line event can precede a rebinding, so a mask
# always requires paired verification on real mutated source.
Place = tuple[str, str, int, int, int]
MAX_SAMPLES = 48000
MAX_KEYS = 6000
MAX_INSTRUCTIONS = 160000


class LocalEffects:
    def __init__(self) -> None:
        self.cache: dict[int, tuple[CodeType, dict[int, tuple[tuple[str, int, int], ...]]]] = {}
        self.bits: dict[Place, list[int]] = {}
        self.owners: dict[Place, dict[str, int]] = {}
        self.remaining = MAX_SAMPLES
        self.instructions = MAX_INSTRUCTIONS
        self.limited = False

    def indices(self, code: CodeType) -> dict[int, tuple[tuple[str, int, int], ...]]:
        cached = self.cache.get(id(code))
        if cached:
            return cached[1]
        if (
            self.limited
            or self.instructions <= 0
            or len(self.cache) >= 2048
            or len(code.co_code) > 32768
        ):
            return {}
        grouped: dict[int, list[tuple[str, int, int]]] = {}
        try:
            for op in dis.get_instructions(code):
                self.instructions -= 1
                if self.instructions < 0:
                    return {}
                if op.opname not in {"LOAD_FAST", "LOAD_FAST_CHECK", "LOAD_FAST_BORROW"}:
                    continue
                pos = op.positions
                if not pos or not pos.lineno or pos.end_lineno != pos.lineno:
                    continue
                a, b = pos.col_offset, pos.end_col_offset
                name = op.argval
                if (
                    not isinstance(name, str)
                    or name in {"self", "cls"}
                    or not name.isidentifier()
                ):
                    continue
                if a is None or b is None or b - a != len(name.encode()):
                    continue
                bucket = grouped.setdefault(pos.lineno, [])
                if len(bucket) < 3 and all(k != name for k, _, _ in bucket):
                    bucket.append((name, a, b))
        except (ValueError, IndexError, TypeError, OverflowError, AttributeError):
            return {}
        packed = {n: tuple(items) for n, items in grouped.items()}
        self.cache[id(code)] = (code, packed)
        return packed

    def sample(
        self,
        frame: FrameType,
        loc: tuple[str, str],
        line: int,
        keys: tuple[tuple[str, int, int], ...],
        focus: str,
    ) -> None:
        if self.limited:
            return
        local = frame.f_locals
        for name, a, b in keys:
            self.remaining -= 1
            if self.remaining < 0 or len(self.bits) >= MAX_KEYS:
                self.limited = True
                return
            place = (*loc, line, a, b)
            item = self.bits.get(place)
            if item is not None and not item[0]:
                continue
            try:
                ok, changed = effects(local.get(name))
            except (TypeError, RuntimeError, ValueError, OverflowError, KeyError, IndexError):
                ok, changed = 0, 0
            if item is None:
                self.bits[place] = [ok, changed]
            else:
                item[0] &= ok
                item[1] |= changed
            if focus and changed:
                owner = self.owners.setdefault(place, {})
                owner[focus] = owner.get(focus, 0) | changed

    def export(self) -> list[tuple[Any, ...]]:
        if self.limited:
            return []
        return [
            (*k, v[0], v[1], self.owners.get(k, {}))
            for k, v in sorted(self.bits.items())
            if v[0]
        ]

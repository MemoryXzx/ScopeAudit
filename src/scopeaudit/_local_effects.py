"""Bounded CPython expression profiles. Export source positions and operation masks only."""

from __future__ import annotations

import dis
import sys
from collections.abc import Iterator
from types import CodeType, FrameType
from typing import Any

from ._effects import effects

# Entries use byte columns like the AST. Do not simulate a statement or
# re-evaluate a property. A line event can precede a rebinding, so a mask
# always requires paired verification on real mutated source.
Place = tuple[str, str, int, int, int]
MAX_SAMPLES = 48000
MAX_KEYS = 6000
MAX_INSTRUCTIONS = 320000


_LOAD_NAMES = {"LOAD_FAST", "LOAD_FAST_CHECK", "LOAD_FAST_BORROW"}
_LOADS = {dis.opmap[n] for n in _LOAD_NAMES if n in dis.opmap}
_EXTENDED = dis.opmap.get("EXTENDED_ARG", -1)
_CACHE = dis.opmap.get("CACHE", -1)


def _reads(code: CodeType) -> Iterator[tuple[str, int, int, int]]:
    """Use public disassembly off the tested wordcode layouts.

    In the hot path match CPython two-byte units to co_positions, including
    inline caches, without formatting unrelated constants and jumps.
    """
    if sys.implementation.name == "cpython" and (3, 11) <= sys.version_info[:2] <= (3, 12):
        raw = code.co_code
        high = 0
        for i, pos in zip(range(0, len(raw), 2), code.co_positions(), strict=True):
            opcode = raw[i]
            if opcode == _CACHE:
                high = 0
                continue
            arg = high | raw[i + 1]
            high = (arg << 8) if opcode == _EXTENDED else 0
            if opcode not in _LOADS or arg >= len(code.co_varnames):
                continue
            line, stop, a, b = pos
            if line and line == stop and a is not None and b is not None:
                yield code.co_varnames[arg], line, a, b
        return
    for op in dis.get_instructions(code):
        if op.opname not in _LOAD_NAMES:
            continue
        position = op.positions
        if not position or not position.lineno or position.end_lineno != position.lineno:
            continue
        a, b = position.col_offset, position.end_col_offset
        if a is not None and b is not None:
            yield op.argval, position.lineno, a, b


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
            # Charge every code unit before scanning, even on zero-load functions.
            self.instructions -= len(code.co_code) // 2
            if self.instructions < 0:
                self.limited = True
                return {}
            for name, line, a, b in _reads(code):
                if (
                    not isinstance(name, str)
                    or name in {"self", "cls"}
                    or not name.isidentifier()
                ):
                    continue
                if a is None or b is None or b - a != len(name.encode()):
                    continue
                bucket = grouped.setdefault(line, [])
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

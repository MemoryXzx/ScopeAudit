"""Observe selected ambient resources without retaining their values in reports."""

from __future__ import annotations

import contextvars
import csv
import decimal
import hashlib
import random
from types import BuiltinFunctionType, MethodType
from typing import Any

DECIMAL_NAMES = frozenset({"getcontext", "setcontext", "localcontext", "Decimal", "Context"})
DYNAMIC_NAMES = frozenset(
    {
        "setlocale",
        "getlocale",
        "settrace",
        "setprofile",
        "filterwarnings",
        "simplefilter",
        "resetwarnings",
        "setrecursionlimit",
        "setdefaultencoding",
        "setdefaulttimeout",
        "basicConfig",
        "disable_existing_loggers",
        "setLogRecordFactory",
    }
)


def decimal_stamp() -> str:
    ctx = decimal.getcontext()
    if type(ctx) is not decimal.Context:
        return ""
    traits = (
        ctx.prec,
        ctx.Emin,
        ctx.Emax,
        ctx.rounding,
        ctx.capitals,
        ctx.clamp,
        tuple(sorted(k.__name__ for k, v in ctx.traps.items() if v)),
        tuple(sorted(k.__name__ for k, v in ctx.flags.items() if v)),
    )
    return hashlib.sha256(str(traits).encode("ascii")).hexdigest()


def classify(obj: Any) -> str:
    """Identity and native callable metadata also cover simple import aliases."""
    if obj is decimal or obj is decimal.Decimal or obj is decimal.Context:
        return "decimal"
    if obj is csv or obj is csv.field_size_limit:
        return "csv"
    if obj is random:
        return "random"
    if obj is contextvars or type(obj) is contextvars.ContextVar:
        return "context"
    if type(obj) is BuiltinFunctionType:
        if obj.__module__ in ("decimal", "_decimal"):
            return "decimal"
        if obj.__module__ in ("contextvars", "_contextvars"):
            return "context"
    if (type(obj) is MethodType or type(obj) is BuiltinFunctionType) and type(
        obj.__self__
    ) is random.Random:
        return "random"
    return ""

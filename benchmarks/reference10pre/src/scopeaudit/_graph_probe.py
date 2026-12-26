"""Possible state accesses in locally executed code objects, without values.

We only inspect bytecode for functions entered during a test. A branch that
did not run may therefore add a conservative edge. Native effects, aliases,
threads, descriptor side effects and external stores cannot be reconstructed.
"""

from __future__ import annotations

import builtins
import csv
import dis
import hashlib
import os
from collections import defaultdict
from pathlib import Path
from types import BuiltinFunctionType, CodeType, FunctionType, MethodType, ModuleType
from typing import Any

from .ambient import DECIMAL_NAMES, DYNAMIC_NAMES, classify, decimal_stamp


def stamp(value: Any) -> str | None:
    """Bounded snapshots of inert built-ins only. Never call user repr/iteration."""
    budget = 128

    def pack(v: Any, depth: int) -> bytes:
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 4:
            raise ValueError
        t = type(v)
        if t is type(None) or t is int or t is bool or t is float or t is str or t is bytes:
            if (t is str or t is bytes) and len(v) > 2048:
                raise ValueError
            if t is int and v.bit_length() > 4096:
                raise ValueError
            return hashlib.sha256(
                (t.__name__ + ":" + repr(v)).encode("utf8", "backslashreplace")
            ).digest()
        if not (t is list or t is dict or t is tuple or t is set or t is frozenset):
            raise ValueError
        if len(v) > budget:
            raise ValueError
        if t is dict:
            items = [pack(k, depth + 1) + pack(x, depth + 1) for k, x in v.items()]
        else:
            items = [pack(x, depth + 1) for x in v]
        if t is set or t is frozenset:
            items.sort()
        return hashlib.sha256(t.__name__.encode() + b"".join(items)).digest()

    try:
        return pack(value, 0).hex()
    except (ValueError, RuntimeError, OverflowError, RecursionError):
        return None


MUTATORS = {
    "append",
    "add",
    "extend",
    "update",
    "pop",
    "push",
    "popitem",
    "setdefault",
    "remove",
    "insert",
    "clear",
    "discard",
    "popleft",
    "appendleft",
    "sort",
    "reverse",
    "difference_update",
    "intersection_update",
    "symmetric_difference_update",
    "extendleft",
    "rotate",
    "__setitem__",
    "__delitem__",
    "__setattr__",
}
OPAQUE = {
    "exec",
    "eval",
    "globals",
    "setattr",
    "delattr",
    "open",
    "chdir",
    "putenv",
    "unsetenv",
    "write_text",
    "write_bytes",
    "read_text",
    "read_bytes",
    "Popen",
    "start_new_thread",
    "settrace",
    "setprofile",
    "start_thread",
    "environ",
    "system",
    "__import__",
    "getenv",
}


def footprint(code: CodeType, filename: str) -> tuple[set[str], set[str], set[str]]:
    reads: set[str] = set()
    writes: set[str] = set()
    unknown: set[str] = set()
    names_by_line: dict[int, set[str]] = defaultdict(set)
    stores: set[int] = set()
    previous = ""
    for inst in dis.get_instructions(code):
        op = inst.opname
        val = inst.argval
        prev, previous = previous, ""
        line = inst.positions.lineno if inst.positions is not None else None
        if op in ("STORE_SUBSCR", "DELETE_SUBSCR", "STORE_SLICE") or (
            op == "BINARY_OP" and inst.argrepr.endswith("=")
        ):
            if line is not None:
                stores.add(line)
            else:
                unknown.add("unknown_container_access")
        if not isinstance(val, str):
            continue
        if op in ("LOAD_ATTR", "LOAD_METHOD", "LOAD_GLOBAL", "LOAD_NAME"):
            if val == "field_size_limit":
                reads.add("ambient:csv_limit")
            if val in DECIMAL_NAMES:
                reads.add("ambient:decimal")
            if val in DYNAMIC_NAMES:
                unknown.add("ambient:external_policy")
            if val in OPAQUE:
                unknown.add("opaque:" + val)
            if val in MUTATORS and op in ("LOAD_ATTR", "LOAD_METHOD") and prev:
                writes.add(prev)
        if op.endswith("_NAME") and code.co_name != "<module>":
            continue
        if op in (
            "LOAD_GLOBAL",
            "STORE_GLOBAL",
            "DELETE_GLOBAL",
            "LOAD_NAME",
            "STORE_NAME",
            "DELETE_NAME",
        ):
            resource = "global:" + filename + ":" + val
        elif op in ("LOAD_ATTR", "LOAD_METHOD", "STORE_ATTR", "DELETE_ATTR"):
            if val in MUTATORS:
                continue
            # Collapsing attributes by spelling errs towards larger selections.
            resource = "attr:" + val
        elif op in ("LOAD_DEREF", "STORE_DEREF", "DELETE_DEREF"):
            scope = code.co_qualname.split(".<locals>.")[0]
            resource = "cell:" + filename + ":" + scope + ":" + val
        else:
            continue
        if op.startswith("LOAD"):
            reads.add(resource)
            previous = resource
            if line is not None and not (op == "LOAD_GLOBAL" and val in vars(builtins)):
                names_by_line[line].add(resource)
        else:
            writes.add(resource)
    # Restrict potential subscript writes to the source line, not every
    # global in the function (which would e.g. connect unrelated len calls).
    for line in stores:
        writes.update(names_by_line[line])
    return reads, writes, unknown


class Observer:
    def __init__(self, root: Path):
        self.root = os.path.normcase(str(root.resolve())) + os.sep
        self.data: dict[str, dict[str, set[str]]] = {}
        self.code: dict[int, tuple[set[str], set[str], set[str]]] = {}
        self.refs: dict[int, CodeType] = {}
        self.visited: set[int] = set()
        self.current: dict[str, set[str]] | None = None
        self.shared_fixtures: dict[str, set[str]] = defaultdict(set)
        self.fixtures: dict[str, set[str]] = {}
        self.pending: dict[str, tuple[Any, str | None]] = {}
        self.changed: dict[int, tuple[Any, str]] = {}
        self.seen: set[str] = set()
        self.decimal_input: str | None = None
        self.csv_input: int | None = None

    def start(self, nodeid: str) -> None:
        self.visited.clear()
        self.seen.clear()
        self.current = self.data.setdefault(
            nodeid, {k: set() for k in ("reads", "writes", "unknown", "requires", "inputs")}
        )

    def finish(self) -> None:
        if self.current is not None:
            if self.csv_input is not None:
                if csv.field_size_limit() != self.csv_input:
                    self.current["writes"].add("ambient:csv_limit")
                self.csv_input = None
            if self.decimal_input is not None:
                current = decimal_stamp()
                if not self.decimal_input or not current:
                    self.current["unknown"].add("ambient:nonstandard_decimal")
                elif self.decimal_input != current:
                    self.current["writes"].add("ambient:decimal")
                self.decimal_input = None
            for resource, (value, prior) in self.pending.items():
                now = stamp(value)
                if prior is None or now is None:
                    self.current["unknown"].add("opaque_container")
                elif now != prior:
                    self.current["writes"].add(resource)
                    # Retain references only for containers observed changing;
                    # identity checks prevent accidental id reuse.
                    self.changed[id(value)] = (value, resource)
        self.pending.clear()
        self.current = None

    def register(self, item: Any) -> None:
        self.fixtures[item.nodeid] = set(getattr(item, "fixturenames", ()))
        self.start(item.nodeid)
        assert self.current is not None
        fn = getattr(item, "obj", None)
        if type(fn) is MethodType:
            fn = fn.__func__
        if type(fn) is FunctionType:
            defaults = (*fn.__defaults__,) if fn.__defaults__ else ()
            for value in (*defaults, *(fn.__kwdefaults__ or {}).values()):
                if (
                    type(value) is list
                    or type(value) is dict
                    or type(value) is set
                    or stamp(value) is None
                ):
                    self.current["unknown"].add("opaque_default")
                    break
        for marker in item.iter_markers(name="scope_depends"):
            if not marker.args:
                self.current["unknown"].add("invalid_requirement")
            for k in marker.args:
                if isinstance(k, str):
                    self.current["requires"].add(k)
                else:
                    self.current["unknown"].add("invalid_requirement")
        self.finish()

    def fixture(self, fixturedef: Any, request: Any) -> None:
        if fixturedef.scope == "function":
            return
        name = fixturedef.argname
        owner = request.node.nodeid
        self.shared_fixtures[name].add(owner)
        if self.current is not None:
            self.current["writes"].add("fixture:" + owner + ":" + name)

    def enter(self, code: CodeType, filename: str, namespace: dict[str, Any]) -> None:
        key = id(code)
        if self.current is None or key in self.visited:
            return
        self.visited.add(key)
        if key not in self.code:
            try:
                self.refs[key] = code
                self.code[key] = footprint(
                    code, filename[len(self.root) :].replace(os.sep, "/")
                )
            except (ValueError, TypeError, KeyError, IndexError):
                self.current["unknown"].add("unreadable_code")
                return
        reads, writes, uncertain = self.code[key]
        self.current["reads"].update(reads)
        self.current["writes"].update(writes)
        self.current["unknown"].update(uncertain)
        for resource in reads:
            if not resource.startswith("global:") or resource in self.seen:
                continue
            self.seen.add(resource)
            name = resource.rsplit(":", 1)[1]
            if name.startswith(("@", "__")) or name not in namespace:
                continue
            obj = namespace[name]
            kind = type(obj)
            family = classify(obj)
            if family == "random":
                # A global random stream is opaque across interpreter starts.
                self.current["unknown"].add("ambient:random")
            if family == "context":
                self.current["unknown"].add("ambient:context")
            if family == "csv":
                self.current["reads"].add("ambient:csv_limit")
            if family == "decimal":
                self.current["reads"].add("ambient:decimal")
            mutable = kind is list or kind is dict or kind is set
            if not mutable and not (
                kind is int
                or kind is float
                or kind is str
                or kind is bytes
                or kind is bool
                or kind is type(None)
            ):
                # A custom global instance may be modified by a helper through
                # an attribute we cannot safely inspect. Serialize its users,
                # including aliases, without ever invoking its descriptors.
                if not (
                    kind is FunctionType
                    or kind is BuiltinFunctionType
                    or kind is ModuleType
                    or kind is type
                    or (kind is tuple or kind is frozenset)
                    and stamp(obj) is not None
                ):
                    previous = self.changed.get(id(obj))
                    if previous and previous[0] is obj:
                        self.current["reads"].add(previous[1])
                    self.current["writes"].add(resource)
                    self.changed[id(obj)] = (obj, resource)
                continue
            digest = stamp(obj)
            if digest is not None:
                self.current["inputs"].add(resource + "=" + digest)
            if mutable:
                self.pending[resource] = (obj, digest)
                prev = self.changed.get(id(obj))
                if prev and prev[0] is obj:
                    self.current["reads"].add(prev[1])

        if "ambient:csv_limit" in self.current["reads"] and self.csv_input is None:
            self.csv_input = csv.field_size_limit()
            self.current["inputs"].add("ambient:csv_limit=" + str(stamp(self.csv_input)))
        if "ambient:decimal" in self.current["reads"] and self.decimal_input is None:
            self.decimal_input = decimal_stamp()
            self.current["inputs"].add("ambient:decimal=" + self.decimal_input)

    def report(self) -> dict[str, dict[str, list[str]]]:
        # First-use setup can happen under an earlier test. Preserve all
        # preceding users of session/package/module/class scoped fixtures.
        for node, info in self.data.items():
            for name in self.fixtures.get(node, ()):
                for owner in self.shared_fixtures.get(name, ()):
                    if not owner or node.startswith((owner + "::", owner + "/")):
                        info["writes"].add("fixture:" + owner + ":" + name)
        return {
            node: {k: sorted(v) for k, v in info.items()} for node, info in self.data.items()
        }

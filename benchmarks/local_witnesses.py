"""Check 30 hand-written local counterexamples independently of the classifier.

Each pair evaluates a simplified, hypothetical observation under the two checks.
These are executable annotation rationales, never a claim that upstream produces
the observation. A removed assertion imposes no remaining local restriction.
"""

import datetime as dt
import json
import operator
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "docs/evidence/v5"


def observations():
    # Unrelated encoder outputs and extra bytes.
    accept = "gzip"
    yield 2, accept == "gzip, deflate, br", "gzip" in accept
    text = "Maximum request body size 1048576 exceeded"
    yield 7, text + ", actual body size" in text, text in text
    version_flag = False
    on_main = False
    yield 14, version_flag or on_main, True
    yield 15, version_flag or on_main, True
    expected = b"data\r\n"
    response = expected + b" "
    yield 19, response == expected, response.startswith(expected)
    union = int | str
    for i in (38, 39):
        swapped = str | int
        yield i, union is swapped, union == swapped
    yield 64, "utf-16" == "utf-8", True
    received = True
    yield 65, not received, True
    elapsed = dt.timedelta(milliseconds=1)
    yield 76, elapsed == dt.timedelta(0), elapsed >= dt.timedelta(0)
    yield 80, "httpx._dispatch.connection_pool" not in "httpx._dispatch.connection_pool", True

    class Pool:
        pass

    yield 81, isinstance(object(), Pool), True
    cls = str(bool)
    yield 84, cls == "<type 'bool'>", cls in ["<type 'bool'>", "<class 'bool'>"]
    exc = ValueError()
    yield 87, isinstance(exc, TypeError), isinstance(exc, Exception)
    expected_text = "value"
    different = bytearray(b"value").decode()
    yield 97, expected_text is different, expected_text == different
    msg = "invalid email"
    yield 98, msg + "!" == msg, msg in msg + "!"
    yield 109, "x" == "", True

    class LocalDateTime:
        pass

    yield 110, dt.datetime is LocalDateTime, True
    has_default = True
    yield 134, not has_default, True
    no_setuptools = True
    yield 135, not no_setuptools, True
    error = TypeError("unrelated")
    yield (
        139,
        isinstance(error, TypeError) and "is not iterable" in str(error),
        isinstance(error, TypeError),
    )
    yield 146, {"a": 1} == {"a": 2}, True
    yield 147, "pydantic.deprecated" not in ["pydantic.deprecated"], True
    yield 168, {} != {}, True
    yield 174, operator.is_(1, True), bool(1)
    actual = ["other"]
    yield 188, actual == ["base"], bool(actual)
    yield 203, operator.eq(2, True), bool(2)
    yield 207, -1 > 0, bool(-1)
    yield 208, 0.198 >= 0.2, 0.198 >= 0.2 - 0.005
    yield 211, b"x" == b"", True


def main():
    truth = {
        r["index"]
        for r in json.loads((DATA / "labels.json").read_bytes())["annotations"]
        if r["split"] == "holdout" and r["label"] == "W"
    }
    rows = list(observations())
    if len(rows) != len(truth) or {i for i, a, b in rows if not a and b} != truth:
        raise ValueError("check witnesses")
    print(len(rows), "hypothetical counterexamples checked; no original program executed.")


if __name__ == "__main__":
    main()

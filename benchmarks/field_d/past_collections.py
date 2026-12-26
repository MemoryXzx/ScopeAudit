"""Re-export Python 3.9 aliases for isolated historical fixtures on 3.11."""

import collections
import collections.abc

for _attr in (
    "Mapping",
    "Sequence",
    "MutableMapping",
    "MutableSet",
    "Iterable",
    "Callable",
    "Set",
    "MutableSequence",
):
    if not hasattr(collections, _attr):
        setattr(collections, _attr, getattr(collections.abc, _attr))

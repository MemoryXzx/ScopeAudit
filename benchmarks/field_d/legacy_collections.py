"""Optional CPython 3.11 compatibility for the 2015 HTTP/2 snapshots only.

Restores two old stdlib import names identically on both sides, without touching
the test files or the upstream implementations. Load only in a throwaway env.
"""

import collections
import collections.abc

for _name in ("MutableSet", "MutableMapping"):
    if not hasattr(collections, _name):
        setattr(collections, _name, getattr(collections.abc, _name))

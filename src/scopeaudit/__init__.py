"""Opt-in, run-local pytest scope verification."""

from types import ModuleType

__version__ = "1.4.2"


def _supports_pytest(runner: ModuleType) -> bool:
    version = getattr(runner, "version_tuple", ())
    return bool(
        getattr(runner, "__file__", None)
        and callable(getattr(runner, "main", None))
        and isinstance(version, tuple)
        and (8, 2) <= version[:2] < (10, 0)
    )

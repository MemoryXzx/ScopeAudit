"""Choose between presentation strings without mutating user content or global state."""

from collections.abc import Callable


def translator(lang: str) -> Callable[[str, str], str]:
    def pick(english: str, chinese: str) -> str:
        return chinese if lang == "zh" else english

    return pick

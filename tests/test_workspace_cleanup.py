"""Windows can report a working directory still open after a child was reaped."""

from pathlib import Path

import pytest

from scopeaudit import prove


@pytest.mark.parametrize("until,code,expected", [(2, 32, 3), (12, 32, 6), (1, 5, 1)])
def test_transient_sharing_violation(monkeypatch, tmp_path, until, code, expected):
    root = tmp_path / "unique"
    root.mkdir()
    (root / "partial").write_bytes(b"data")
    calls = []
    original = prove.shutil.rmtree

    def drop(name):
        assert Path(name) == root
        calls.append(1)
        if len(calls) <= until:
            e = PermissionError("busy")
            e.winerror = code
            raise e
        original(name)

    class Temp:
        name = str(root)

        def cleanup(self):
            drop(self.name)

    monkeypatch.setattr(prove, "TemporaryDirectory", lambda **kw: Temp())
    monkeypatch.setattr(prove.shutil, "rmtree", drop)
    waits = []
    monkeypatch.setattr(prove.time, "sleep", waits.append)
    ran = []

    def exercise():
        with prove._workspace() as path:
            ran.append(path)

    if until >= expected:
        with pytest.raises(PermissionError):
            exercise()
    else:
        exercise()
    assert ran == [str(root)] and len(calls) == expected
    assert len(waits) == expected - 1 and sum(waits) <= 0.52
    assert root.exists() == (until >= expected)


def test_real_body_exception_is_not_retried():
    with pytest.raises(PermissionError, match="body"), prove._workspace() as path:
        e = PermissionError("body")
        e.winerror = 32
        raise e
    assert not Path(path).exists()

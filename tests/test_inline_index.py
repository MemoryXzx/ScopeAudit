"""Each caller of a compact function must own its own observed lines."""

import json

import pytest

from scopeaudit.prove import Plan, _execute

from .runner import Project


@pytest.mark.integration
@pytest.mark.parametrize(
    "body",
    [
        "def size():return 3",
        "def size():\n    return 3",
        "def size(n=1):return n+2",
    ],
)
def test_every_case_records_inline_calls_and_a_later_branch(tmp_path, body):
    app = Project(tmp_path)
    (tmp_path / "grade.py").write_text(body + "\n")
    app.source(
        "from grade import size\n"
        + "".join(
            f"def test_visit{i}():\n    for _ in range({i + 1}):assert size()==3\n"
            for i in range(10)
        )
    )
    app.save()
    idx = json.loads(app.baseline.read_bytes())["structure"]["case_lines_v1"]
    lines = idx["visits"]["grade.py"]
    site = len(body.splitlines())
    assert lines == {f"test_grade.py::test_visit{i}": [site] for i in range(10)}


@pytest.mark.integration
def test_watch_all_callers_of_a_one_line_function():
    files = {
        "grade.py": b"def size():return 3\n",
        "test_size.py": b"from grade import size\ndef test_a():assert size()==3\ndef test_b():assert size()==3\n",
    }
    result = _execute(files, Plan("grade.py", tests=("test_size.py",), timeout=100), 0, (1,))
    assert result["valid"] and not result["shared"]
    assert sorted(result["by_line"]["1"]) == ["test_size.py::test_a", "test_size.py::test_b"]

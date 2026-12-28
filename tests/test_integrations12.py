from __future__ import annotations

import io
import json
import runpy
import shutil
from pathlib import Path

import pytest

from scopeaudit.agent import configuration, guard_name, hook, list_sessions, staged
from scopeaudit.ci import prepare_review
from scopeaudit.gitio import InputError
from scopeaudit.guard import session
from scopeaudit.mcp import Service, serve

from .test_git_review import git

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="Requires Git")
ROOT = Path(__file__).resolve().parents[1]
GOOD = "def test_x(total):assert total<=80\n"
BAD = GOOD.replace("80", "120")


@pytest.fixture
def cart(tmp_path):
    git(tmp_path, "init", "-q")
    f = tmp_path / "test_cart.py"
    f.write_text(GOOD)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "before")
    return tmp_path


@pytest.mark.parametrize("kind", ["codex", "claude", "cursor"])
def test_adapters_pin_ignore_transcript_and_limit_followup(cart, kind):
    info = {
        "session_id": "../../outside",
        "conversation_id": "../../outside",
        "last_assistant_message": "secret input",
        "cwd": "/fake",
    }
    cfg = configuration(kind, "directional")
    fixture = (
        ROOT
        / "examples/agents"
        / {
            "codex": "codex-hooks.json",
            "claude": "claude-settings.json",
            "cursor": "cursor-hooks.json",
        }[kind]
    )
    assert json.loads(fixture.read_bytes()) == cfg and "--trust" not in str(cfg)

    def process(event, extra=None):
        return hook(cart, kind, event, {**info, **(extra or {})}, "directional")

    process("start")
    process("start")
    assert process("stop") == {}
    (cart / "test_cart.py").write_text(BAD)
    process("start")
    assert process("stop", {"stop_hook_active": True}) == {}
    status = process("stop")
    if kind == "cursor":
        assert "followup_message" in status
    else:
        assert status["decision"] == "block"
    assert guard_name(kind, info) in str(status)
    assert "secret input" not in str(status) and "../" not in str(status)
    assert process("stop") == {}
    (rec,) = list_sessions(cart)
    assert rec["name"] == guard_name(kind, info)
    assert session(cart, "status", name=rec["name"])[0]["status"] == "ACTIVE"
    session(cart, "clear", name=rec["name"])
    assert not list_sessions(cart)


def test_invalid_agent_input(cart):
    with pytest.raises(InputError):
        hook(cart, "claude", "stop", {}, "directional")


def test_staged_uses_head_policy_even_for_unstaged_and_policy_edits(cart):
    test = cart / "test_cart.py"
    test.write_text(BAD)
    assert staged(cart)[1] == 0
    (cart / "scopeaudit.toml").write_text('exclude=["**"]')
    git(cart, "add", ".")
    test.write_text(GOOD)
    d, rc = staged(cart)
    assert rc == 1 and d["signals"][0]["example"]["value"] == 81
    assert not d["policy"]["exclude"]


def test_gate_initial_commit(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "test_cart.py").write_text("def test_it(): assert True")
    git(tmp_path, "add", ".")
    d, rc = staged(tmp_path, "review")
    assert rc == 1 and d["base"] == "UNBORN"


def test_mcp_static_only_and_protocol(cart):
    session(cart, "start")
    (cart / "test_cart.py").write_text(BAD)
    server = Service(cart)

    def msg(method, **params):
        value = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        assert value
        return value

    assert msg("tools/list")["error"]["code"] == -32002
    assert (
        msg("initialize", protocolVersion="2025-06-18")["result"]["serverInfo"]["name"]
        == "scopeaudit"
    )
    assert server.dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = msg("tools/list")["result"]["tools"]
    assert "scopeaudit_selection" in {t["name"] for t in tools}
    assert len(tools) == 6 and all(r["annotations"]["readOnlyHint"] for r in tools)
    for bad in ({"trust": True}, {"repo": "other"}, {"name": "../other"}, {"command": "exec"}):
        assert (
            msg("tools/call", name="scopeaudit_guard_check", arguments=bad)["error"]["code"]
            == -32602
        )
    for unknown in ("scopeaudit_clear", "scopeaudit_trust", "scopeaudit_write"):
        assert "error" in msg("tools/call", name=unknown)
    d = json.loads(
        msg("tools/call", name="scopeaudit_guard_check")["result"]["content"][0]["text"]
    )
    assert d["status"] == "REVIEW" and d["count"] == 1
    assert msg("tools/call", name="scopeaudit_guard_check", arguments={"name": "absent"})[
        "result"
    ]["isError"]
    plan = json.loads(
        msg("tools/call", name="scopeaudit_guard_plan")["result"]["content"][0]["text"]
    )
    assert plan["runs"] == 0
    source = io.BytesIO(b'no\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
    sink = io.BytesIO()
    assert serve(cart, source, sink) == 0
    a, b = map(json.loads, sink.getvalue().splitlines())
    assert a["error"]["code"] == -32700 and b["id"] == 2


def test_safe_comment_create_update_skip_stale_and_foreign(cart):
    helper = runpy.run_path(str(ROOT / "tools/pr_comment.py"))
    (cart / "test_cart.py").write_text(BAD)
    git(cart, "commit", "-qam", "change")
    d = prepare_review(cart, "HEAD^", "HEAD", repository="a/b")
    d["signals"][0]["message"] = "danger\n# @everyone <img> `|"
    known = [
        {"user": {"login": "reader", "type": "User"}, "body": helper["MARKER"] + "\nx", "id": 7}
    ]
    calls = []
    current = {
        "state": "open",
        "head": {"sha": d["head"]},
        "base": {"sha": d["policy"]["revision"]},
    }

    def request(path, method="GET", body=None):
        calls.append((path, method, body))
        if method == "GET":
            return known if "comments" in path else current
        assert body
        if method == "POST":
            known.append(
                {"user": {"type": "Bot", "login": "github-actions[bot]"}, "id": 13, **body}
            )
        else:
            known[-1].update(body)

    def run(**kw):
        return helper["sync"](d, "a/b", 8, d["head"], request=request, **kw)

    d["triage"]["plan"] = "malicious arbitrary command"
    assert "@everyone" not in run() and "<img>" not in run() and not calls
    assert "malicious" not in run() and "scopeaudit prove --auto" in run()
    assert d["signals"][0]["id"] in run()
    assert "non-blocking" in run()
    assert run(publish=True) == "Created"
    assert run(publish=True) == "Already current"
    d["signals"][0]["message"] = "different"
    assert run(publish=True) == "Updated"
    assert calls[-1][0].endswith("/13")
    current["head"]["sha"] = "0" * 40
    assert run(publish=True).startswith("Stale")
    assert [c[1] for c in calls if c[1] != "GET"] == ["POST", "PATCH"]


@pytest.mark.parametrize(
    "kind,path",
    [
        ("codex", ".codex/hooks.json"),
        ("claude", ".claude/settings.local.json"),
        ("cursor", ".cursor/hooks.json"),
    ],
)
def test_install_local_never_replaces_settings(cart, kind, path):
    from scopeaudit.agent import install

    result = install(cart, kind, "directional")
    assert result["path"] == path and json.loads((cart / path).read_bytes()) == configuration(
        kind, "directional"
    )
    (cart / path).write_text("preserve")
    with pytest.raises(InputError):
        install(cart, kind, "directional")
    assert (cart / path).read_text() == "preserve"


def test_agent_rearms_after_clean_stop_without_replacing_snapshot(cart):
    event = {"session_id": "long-task"}
    name = guard_name("codex", event)

    def call(op):
        return hook(cart, "codex", op, event, "directional")

    call("start")
    initial = session(cart, "status", name=name)[0]["snapshot_id"]
    for _ in range(2):
        (cart / "test_cart.py").write_text(BAD)
        assert call("stop")["decision"] == "block"
        assert call("stop") == {}
        (cart / "test_cart.py").write_text(GOOD)
        assert call("stop") == {}
        call("start")
        assert session(cart, "status", name=name)[0]["snapshot_id"] == initial


def test_staged_reads_commit_specific_index(cart, monkeypatch):
    # Git prepares a different index while committing selected paths.
    target = cart / ".git" / "next-index-1111.lock"
    path = cart / "test_cart.py"
    path.write_text(BAD)
    git(cart, "add", ".")
    shutil.copyfile(cart / ".git/index", target)
    path.write_text(GOOD)
    git(cart, "add", ".")
    assert staged(cart)[1] == 0
    for alt in (target, target.relative_to(cart)):
        monkeypatch.setenv("GIT_INDEX_FILE", str(alt))
        assert staged(cart)[1] == 1
    monkeypatch.setenv("GIT_INDEX_FILE", str(path))
    with pytest.raises(InputError, match="commit index"):
        staged(cart)

"""Offline release rehearsals. No Zenodo write, token or real release is needed."""

import copy
import io
import shutil
import sys
import urllib.error
import zipfile
from pathlib import Path

import pytest

from tools import zenodo_release as sync

from .test_git_review import git

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="Requires Git")
PROJECT = Path(__file__).resolve().parents[1]
DOI = "10.5281/zenodo.900000001"


@pytest.fixture
def released(tmp_path, monkeypatch):
    for path in ("CITATION.cff", *sync.README):
        shutil.copyfile(PROJECT / path, tmp_path / path)
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "core.autocrlf", "false")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="pytest-scopeaudit"\nversion="90.1.0"\nlicense="MIT"\n'
    )
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Stable version")
    git(tmp_path, "tag", "v90.1.0")
    sha = git(tmp_path, "rev-parse", "HEAD").decode().strip()
    (tmp_path / "README.md").write_bytes(
        (tmp_path / "README.md").read_bytes() + b"\nUnrelated edit.\n"
    )
    git(tmp_path, "add", "README.md")
    git(tmp_path, "commit", "-qm", "Later README change")
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    monkeypatch.delenv("SOURCE_EVENT", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    return sync.Release("90.1.0", sha, "2031-02-03")


class Service:
    def __init__(self, item):
        self.calls = []
        self.item = item
        self.gh = {
            "tag_name": item.tag,
            "draft": False,
            "prerelease": False,
            "published_at": "2031-02-03T01:01:00Z",
        }
        self.parent = {"id": sync.PARENT, "pids": {"doi": {"identifier": sync.CONCEPT}}}
        self.current = {
            **sync.metadata(sync.Release("1.3.0", "a" * 40, "2026-12-29")),
            "id": sync.FIRST,
            "parent": self.parent,
            "versions": {"is_latest": True},
            "is_published": True,
        }
        self.entries = []
        self.create = 0
        self.published = 0
        self.payload = None
        self.draft = None
        self.fail = None

    def request(
        self, path, method="GET", payload=None, *, service="zenodo", auth=False, binary=False
    ):
        self.calls.append((method, path))
        if service == "github":
            assert path == "/releases/tags/" + self.item.tag
            return self.gh
        assert service == "zenodo"
        if path == "/records/25783892/versions?size=25&sort=version":
            assert not auth
            return {"hits": {"hits": [copy.deepcopy(self.current)]}}
        if path == "/deposit/depositions/" + self.current["id"]:
            assert auth
            return {"id": int(self.current["id"]), "submitted": True}
        if path == "/records/900000001/files/" + self.item.filename + "/content":
            assert not auth and binary and self.published
            return self.payload
        assert auth
        if path == "/records/25783892/versions" and method == "POST":
            assert self.draft is None
            self.create += 1
            self.draft = {
                "id": "900000001",
                "parent": self.parent,
                "is_published": False,
                "metadata": {},
                "files": {"enabled": True},
            }
            return copy.deepcopy(self.draft)
        prefix = "/records/900000001/draft"
        assert path.startswith(prefix)
        tail = path.removeprefix(prefix)
        if not tail:
            if method == "PUT":
                assert not self.entries
                self.draft.update(payload)
            return copy.deepcopy(self.draft)
        if tail == "/files":
            if method == "POST":
                assert not self.entries and payload == [{"key": self.item.filename}]
                self.entries = [{"key": self.item.filename, "status": "pending"}]
            return {"entries": self.entries}
        if tail == f"/files/{self.item.filename}/content":
            if method == "PUT":
                self.payload = payload
                return {}
            assert binary
            return b"bad" if self.fail == "bytes" else self.payload
        if tail == f"/files/{self.item.filename}/commit":
            assert method == "POST"
            self.entries[0].update(
                status="completed",
                size=len(self.payload),
                checksum=sync.file_digest(self.payload),
            )
            if self.fail == "checksum":
                self.entries[0]["checksum"] = "wrong"
            return self.entries[0]
        if tail == "/actions/publish":
            assert method == "POST" and self.entries[0]["status"] == "completed"
            if self.fail == "offline":
                raise sync.SyncError("offline")
            self.published += 1
            self.current = {
                **self.draft,
                "is_published": True,
                "versions": {"is_latest": True},
                "pids": {"doi": {"identifier": DOI}},
                "files": {"entries": {self.item.filename: self.entries[0]}},
            }
            return self.current
        raise AssertionError((method, path))


@pytest.fixture
def api(released, monkeypatch):
    fake = Service(released)
    monkeypatch.setattr(sync, "request", fake.request)
    return fake


def test_whole_release_and_idempotent_repair(api, released, tmp_path):
    item = sync.release(released.tag, released.commit)
    assert item == released
    assert sync.reconcile(item, False) is None
    assert all(method == "GET" for method, _ in api.calls)
    assert sync.reconcile(item, True) == DOI
    assert api.create == api.published == 1
    with zipfile.ZipFile(io.BytesIO(api.payload)) as z:
        assert z.comment.decode() == item.commit
        assert b"Unrelated edit" not in z.read("ScopeAudit-90.1.0/README.md")
    # A GitHub failure after publication must need no second Zenodo write.
    api.calls.clear()
    assert sync.reconcile(item, True) == DOI
    sync.update_main(item, DOI)
    assert sync.reconcile(item, True) is None
    assert all(method == "GET" for method, _ in api.calls)
    cff = (tmp_path / "CITATION.cff").read_text(encoding="utf-8")
    for text in (
        item.commit,
        DOI,
        "2031-02-03",
        sync.CONCEPT,
        "/releases/tag/v90.1.0",
        "/pytest-scopeaudit/90.1.0/",
    ):
        assert text in cff
    for name in sync.README:
        text = (tmp_path / name).read_text(encoding="utf-8")
        assert text.count(DOI) == 4 and sync.CONCEPT in text and "Version 90.1.0" in text
        assert "Xu, Z. (2031)" in text
    assert "Unrelated edit" in (tmp_path / "README.md").read_text(encoding="utf-8")


def test_existing_draft_never_replaced(api, released):
    api.fail = "offline"
    with pytest.raises(sync.SyncError, match="offline"):
        sync.reconcile(released, True)
    old = copy.deepcopy(api.draft)
    api.fail = None
    api.draft["metadata"]["version"] = "other"
    with pytest.raises(sync.SyncError, match="version"):
        sync.reconcile(released, True, "900000001")
    api.draft = old
    assert sync.reconcile(released, True, "900000001") == DOI
    assert api.published == api.create == 1
    assert not any(method == "DELETE" for method, _ in api.calls)


@pytest.mark.parametrize("fault", ["bytes", "checksum"])
def test_corrupt_upload_cannot_publish(api, released, fault):
    api.fail = fault
    with pytest.raises(sync.SyncError):
        sync.reconcile(released, True)
    assert not api.published


@pytest.mark.parametrize(
    "case",
    [
        "wrong-parent",
        "license",
        "tag-moved",
        "draft-release",
        "layout",
        "archived-other-commit",
    ],
)
def test_closed_before_writes(api, released, tmp_path, case):
    if case == "wrong-parent":
        api.parent["id"] = "123"
    if case == "license":
        api.current["metadata"]["rights"] = [{"id": "cc-by-4.0"}]
    if case == "draft-release":
        api.gh["draft"] = True
    if case == "layout":
        (tmp_path / "README.zh-CN.md").write_text("missing")
    if case == "archived-other-commit":
        api.current["metadata"].update(
            version=released.version, publication_date=released.published
        )
    with pytest.raises(sync.SyncError):
        item = sync.release(released.tag, "f" * 40 if case == "tag-moved" else released.commit)
        sync.reconcile(item, True)
    assert all(method == "GET" for method, _ in api.calls)


def test_skip_pre_releases_and_never_regress(api, released, monkeypatch):
    api.gh["prerelease"] = True
    assert sync.release(released.tag) is None
    monkeypatch.setenv("SOURCE_EVENT", "workflow_run")
    assert sync.release("v90.2.0rc1") is None
    assert sync.release("v90.2.0-beta.1") is None
    assert sync.reconcile(sync.Release("1.2.0", "a" * 40, "2026-12-27"), True) is None
    assert all(method == "GET" for method, _ in api.calls)
    assert sync.version_key("1.10.0") > sync.version_key("1.9.0")


def test_action_outputs_and_preview(api, released, monkeypatch, tmp_path):
    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": sync.REPO,
        "GITHUB_REF": "refs/heads/main",
        "RELEASE_TAG": released.tag,
        "RELEASE_SHA": released.commit,
        "SOURCE_EVENT": "workflow_run",
        "ORIGIN_REPO": sync.REPO,
        "SOURCE_WORKFLOW": ".github/workflows/publish.yml",
        "GITHUB_OUTPUT": str(tmp_path / "out"),
        "RESUME_DRAFT": "",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["zenodo_release.py", "archive"])
    monkeypatch.setenv("APPLY", "false")
    sync.main()
    assert not api.create and not (tmp_path / "out").exists()
    monkeypatch.setenv("GITHUB_REF", "refs/heads/untrusted")
    with pytest.raises(sync.SyncError):
        sync.main()
    assert not api.create
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("APPLY", "true")
    sync.main()
    lines = dict(line.split("=", 1) for line in (tmp_path / "out").read_text().splitlines())
    assert lines == {"doi": DOI, "tag": released.tag, "sha": released.commit}


def test_no_credentials_in_redirects_or_errors(monkeypatch):
    monkeypatch.setenv("ZENODO_TOKEN", "dummy-example-only")

    class Endpoint:
        def open(self, req, timeout):
            assert req.full_url == "https://zenodo.org/api/records/123"
            assert req.get_header("Authorization") == "Bearer dummy-example-only"
            raise urllib.error.HTTPError(req.full_url, 302, "dummy-example-only", {}, None)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: Endpoint())
    with pytest.raises(sync.SyncError, match="HTTP 302") as error:
        sync.request("/records/123", auth=True)
    assert "dummy-example-only" not in str(error.value)
    assert sync.NoRedirect().redirect_request(None) is None


@pytest.mark.parametrize("field", ["doi", "commit"])
def test_citation_sync_rejects_duplicate_markers(released, tmp_path, field):
    path = tmp_path / "CITATION.cff"
    original = path.read_text(encoding="utf-8")
    assert sync.CONCEPT in original
    path.write_text(original + f"\n# {field}: zenodo-sync\n", encoding="utf-8")
    with pytest.raises(sync.SyncError, match=field):
        sync.citation_patch(released, DOI)

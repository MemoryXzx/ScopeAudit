"""Archive public ScopeAudit releases in one Zenodo series and refresh main.

Run from the trusted default branch using Python -I -S. Release files are data,
never imported or executed. A local invocation only reads public metadata.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REPO = "MemoryXzx/ScopeAudit"
URL = f"https://github.com/{REPO}"
GH = f"https://api.github.com/repos/{REPO}"
ZEN = "https://zenodo.org/api"
PARENT = "25783891"
FIRST = "25783892"
CONCEPT = f"10.5281/zenodo.{PARENT}"
ROOT = Path(__file__).resolve().parents[1]
README = ("README.md", "README.en.md", "README.zh-CN.md")
TAG = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", re.ASCII)
MAX_SIZE = 64 * 1024 * 1024
RDM = "application/vnd.inveniordm.v1+json"


class SyncError(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise SyncError(reason)


def record_id(number):
    require(re.fullmatch(r"[1-9][0-9]{0,15}", str(number)), "Invalid Zenodo record ID")
    return str(number)


def version_key(version):
    match = TAG.fullmatch("v" + version)
    require(match, "Expected a numeric release version")
    return tuple(int(part) for part in match.groups())


def git(*args):
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "ZENODO_TOKEN")}
    return subprocess.check_output(["git", *args], cwd=ROOT, env=env)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(path, method="GET", payload=None, *, service="zenodo", auth=False, binary=False):
    """Use fixed origins, never follow a redirect with credentials or log an API body."""
    github = service == "github"
    host = GH if github else ZEN
    require(path.startswith("/") and not path.startswith("//") and ".." not in path, "Bad path")
    media = "application/vnd.github+json" if github else RDM
    if path.startswith("/deposit/"):
        media = "application/json"
    headers = {
        "User-Agent": "ScopeAudit release automation (+https://github.com/MemoryXzx/ScopeAudit)",
        "Accept": "*/*" if binary else media,
        "Cache-Control": "no-cache",
    }
    if auth:
        var = "GH_TOKEN" if github else "ZENODO_TOKEN"
        token = os.environ.get(var, "")
        require(token and not any(c.isspace() for c in token), f"Missing or invalid {var}")
        headers["Authorization"] = "Bearer " + token
    body = None
    if isinstance(payload, bytes):
        body = payload
        headers["Content-Type"] = "application/octet-stream"
    elif payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    elif method == "POST":
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(host + path, data=body, method=method, headers=headers)
    for attempt in range(4):
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=65) as resp:
                raw = resp.read(MAX_SIZE + 1)
                require(len(raw) <= MAX_SIZE, "Unexpected response size")
                return raw if binary else json.loads(raw or b"{}")
        except urllib.error.HTTPError as exc:
            reason = f"HTTP {exc.code}"
            retry = exc.code in (408, 429, 500, 502, 503, 504)
        except (OSError, ValueError) as exc:
            reason, retry = type(exc).__name__, True
        # Ambiguous mutations are reconciled on the next run, never blindly repeated.
        if not retry or method != "GET" or attempt == 3:
            raise SyncError(f"{service} {method} {path} failed ({reason})") from None
        time.sleep(4 * (attempt + 1))
    raise SyncError("Request exhausted")


@dataclass(frozen=True)
class Release:
    version: str
    commit: str
    published: str

    @property
    def tag(self):
        return "v" + self.version

    @property
    def filename(self):
        return f"ScopeAudit-{self.version}-source.zip"

    def archive(self):
        data = git(
            "archive", "--format=zip", f"--prefix=ScopeAudit-{self.version}/", self.commit
        )
        require(0 < len(data) <= MAX_SIZE, "Release archive outside supported bounds")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            require(z.comment.decode() == self.commit, "Wrong source commit")
        return data


def release(tag, expected=""):
    if not TAG.fullmatch(tag):
        if os.getenv("SOURCE_EVENT") == "workflow_run":
            print("Skipping non-stable tag. Only vMAJOR.MINOR.PATCH is eligible.")
            return None
        raise SyncError("Use a stable release tag like v1.4.0")
    obj = request("/releases/tags/" + tag, service="github", auth=bool(os.getenv("GH_TOKEN")))
    require(obj["tag_name"] == tag and not obj["draft"], "Expected a published release")
    if obj["prerelease"]:
        print("Skipping pre-release")
        return None
    when = obj["published_at"]
    require(when and when.endswith("Z"), "Missing GitHub publication date")
    day = date.fromisoformat(when[:10]).isoformat()
    commit = git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}").decode().strip()
    require(not expected or commit == expected, "Release tag no longer matches the trigger")
    require(re.fullmatch("[a-f0-9]{40}", commit), "Invalid Git commit")
    git("merge-base", "--is-ancestor", commit, "HEAD")
    package = tomllib.loads(git("show", commit + ":pyproject.toml").decode())["project"]
    require(
        package["name"] == "pytest-scopeaudit" and package["version"] == tag[1:],
        "Tag and package disagree",
    )
    require(package["license"] == "MIT", "Review the licensing before publication")
    return Release(tag[1:], commit, day)


def only(pattern, source, field):
    values = re.findall(pattern, source, re.MULTILINE)
    require(len(values) == 1, f"Expected one {field}")
    return values[0]


def citation_patch(rel, doi):
    """Edit only controlled CFF fields and bounded citation blocks. Fail on layout drift."""
    require(
        re.fullmatch(r"10\.5281/zenodo\.[1-9][0-9]*", doi) and doi != CONCEPT,
        "Expected a version DOI",
    )
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    require(CONCEPT in cff and "title: ScopeAudit\n" in cff, "Unexpected citation project")
    require(
        re.findall(r"^  - family-names: (.+)$", cff, re.MULTILINE) == ["Xu"]
        and "    given-names: Zixuan\n    affiliation: Soochow University\n" in cff
        and "\nlicense: MIT\n" in cff,
        "Review changes to authors, affiliation or license before archiving",
    )
    current = only(r'^version: "([^"]+)"$', cff, "software version")
    require(version_key(current) <= version_key(rel.version), "Refusing to roll back main")
    fields = {
        "version": f'"{rel.version}"',
        "commit": rel.commit,
        "date-released": f'"{rel.published}"',
        "doi": f'"{doi}"',
        "repository-artifact": f'"https://pypi.org/project/pytest-scopeaudit/{rel.version}/"',
        "url": f'"{URL}/releases/tag/{rel.tag}"',
    }
    for field, value in fields.items():
        regex = f"^{field}: .+$"
        if field in {"commit", "doi"}:
            # A tagged release cannot know its own SHA or its new DOI.
            regex += f"|^# {field}: zenodo-sync$"
        only(regex, cff, field)
        cff = re.sub(regex, f"{field}: {value}", cff, flags=re.MULTILINE)
    updates = {"CITATION.cff": cff}
    link = "https://doi.org/" + doi
    for filename in README:
        text = (ROOT / filename).read_text(encoding="utf-8")
        badge = f"[![DOI](https://zenodo.org/badge/DOI/{doi}.svg)]({link})"
        regex = r"^\[!\[DOI\]\(https://zenodo\.org/badge/DOI/.+$"
        only(regex, text, f"{filename} DOI badge")
        text = re.sub(regex, badge, text, flags=re.MULTILINE)
        start = "<!-- scopeaudit-citation:start -->"
        end = "<!-- scopeaudit-citation:end -->"
        require(
            text.count(start) == text.count(end) == 1 and text.index(start) < text.index(end),
            f"Check the citation markers in {filename}",
        )
        require("https://doi.org/" + CONCEPT in text, "Missing all-versions DOI")
        label = (
            f"Xu, Z. ({rel.published[:4]}). *ScopeAudit* (Version {rel.version}) "
            f"[Computer software]. Zenodo. [{link}]({link})"
        )
        updates[filename] = (
            text.split(start)[0] + start + "\n" + label + "\n" + end + text.split(end)[1]
        )
    return updates


def metadata(rel):
    # RDM creates a version in the same parent without copying the old files.
    description = (
        "<p>ScopeAudit reviews changes to Python tests, flags weakened assertions, "
        "and audits pytest runs for omitted tests and changes to observed inputs. "
        "It ranks missed tests using dependency paths and previously executed lines. "
        "Dynamic verification is experimental and requires explicit trust.</p>"
        f"<p>Original source tree for version {rel.version}. Git tag {rel.tag}, "
        f"commit {rel.commit}. "
        f'<a href="{URL}/releases/tag/{rel.tag}">Release and documentation</a>.</p>'
    )
    return {
        "access": {"record": "public", "files": "public"},
        "files": {"enabled": True},
        "metadata": {
            "title": "ScopeAudit",
            "resource_type": {"id": "software"},
            "version": rel.version,
            "publication_date": rel.published,
            "publisher": "Zenodo",
            "creators": [
                {
                    "person_or_org": {
                        "type": "personal",
                        "given_name": "Zixuan",
                        "family_name": "Xu",
                    },
                    "affiliations": [{"id": "05t8y2r12"}],
                }
            ],
            "rights": [{"id": "mit"}],
            "copyright": "Copyright (c) 2026 MemoryXzx",
            "subjects": [
                {"subject": kw}
                for kw in (
                    "Python",
                    "pytest",
                    "software testing",
                    "regression testing",
                    "test selection",
                    "mutation testing",
                )
            ],
            "description": description,
        },
        "custom_fields": {
            "code:codeRepository": URL,
            "code:programmingLanguage": [{"id": "python"}],
        },
    }


def check_series(row):
    require(str(row["parent"]["id"]) == PARENT, "Record belongs to another project")
    m = row["metadata"]
    require(
        m["title"] == "ScopeAudit" and m["resource_type"]["id"] == "software",
        "Review changed Zenodo project metadata",
    )
    require(row["custom_fields"]["code:codeRepository"] == URL, "Unexpected source repository")
    require([x["id"] for x in m["rights"]] == ["mit"], "Review changed Zenodo license")
    creators = m["creators"]
    require(len(creators) == 1, "Review the Zenodo author list")
    who = creators[0]["person_or_org"]
    require(
        who["given_name"] == "Zixuan"
        and who["family_name"] == "Xu"
        and [item.get("id") for item in creators[0]["affiliations"]] == ["05t8y2r12"],
        "Review Zenodo authorship and affiliation",
    )


def check_meta(row, rel):
    check_series(row)
    m = row["metadata"]
    require(
        m["version"] == rel.version and m["publication_date"] == rel.published,
        "The Zenodo release version or date does not match GitHub",
    )
    require(
        f"commit {rel.commit}" in m["description"]
        and f"Git tag {rel.tag}," in m["description"],
        "The Zenodo release source does not match Git",
    )
    require(
        row["access"]["files"] == row["access"]["record"] == "public",
        "Unexpected access policy",
    )


def latest():
    # Avoid the HTTP redirect on /versions/latest. Never send credentials to a link
    # from a response, and never use the concept ID to create a new version.
    candidates = request(f"/records/{FIRST}/versions?size=25&sort=version")["hits"]["hits"]
    rows = [r for r in candidates if r["is_published"] and r["versions"]["is_latest"]]
    require(len(rows) == 1, "Cannot establish the latest public version")
    entry = rows[0]
    check_series(entry)
    require(entry["parent"]["pids"]["doi"]["identifier"] == CONCEPT, "Wrong concept DOI")
    return entry


def file_digest(data):
    # Zenodo exposes this checksum for transfer integrity.
    return "md5:" + hashlib.md5(data, usedforsecurity=False).hexdigest()


def verify_public(row, rel):
    check_meta(row, rel)
    rid = record_id(row["id"])
    doi = row["pids"]["doi"]["identifier"]
    require(
        row["is_published"] and doi == f"10.5281/zenodo.{rid}" and doi != CONCEPT,
        "Expected a published Zenodo version DOI",
    )
    entries = row["files"]["entries"]
    require(list(entries) == [rel.filename], "Unexpected archived file list")
    raw = request(f"/records/{rid}/files/{rel.filename}/content", binary=True)
    require(entries[rel.filename]["checksum"] == file_digest(raw), "Public checksum mismatch")
    # Different Git versions can compress identical sources differently.
    with (
        zipfile.ZipFile(io.BytesIO(raw)) as got,
        zipfile.ZipFile(io.BytesIO(rel.archive())) as want,
    ):
        require(
            got.comment == want.comment and got.namelist() == want.namelist(),
            "Public source archive is not the release snapshot",
        )
        for item in want.infolist():
            require(
                got.getinfo(item.filename).file_size == item.file_size
                and got.read(item.filename) == want.read(item),
                "Archived source mismatch",
            )
    return doi


def publish_version(previous, rel, resume=""):
    base_id = record_id(previous["id"])
    source = rel.archive()
    fields = metadata(rel)
    if resume:
        rid = record_id(resume)
    else:
        draft = request(f"/records/{base_id}/versions", "POST", auth=True)
        rid = record_id(draft["id"])
        print(f"New draft https://zenodo.org/uploads/{rid}", flush=True)
        require(
            rid not in (PARENT, base_id)
            and str(draft["parent"]["id"]) == PARENT
            and draft.get("is_published") is False
            and not draft["metadata"].get("version")
            and not draft["files"].get("entries"),
            "Refusing to overwrite an existing draft",
        )
    require(rid not in (PARENT, base_id), "Invalid new version ID")
    url = f"/records/{rid}/draft"
    draft = request(url, auth=True)
    require(
        str(draft["id"]) == rid
        and draft.get("is_published") is False
        and str(draft["parent"]["id"]) == PARENT,
        "Expected an unpublished version in this series",
    )
    if resume:
        # Only a maintainer can explicitly resume an identified draft. Do not
        # repurpose drafts that lack the same tag, source and version.
        check_meta(draft, rel)
    else:
        require(
            not draft["metadata"].get("version") and not draft["files"].get("entries"),
            "The new draft has been modified",
        )
        request(url, "PUT", fields, auth=True)
    files = url + "/files"
    path = files + "/" + rel.filename
    existing = request(files, auth=True)["entries"]
    if not existing:
        request(files, "POST", [{"key": rel.filename}], auth=True)
        request(path + "/content", "PUT", source, auth=True)
        request(path + "/commit", "POST", auth=True)
    ready = request(url, auth=True)
    check_meta(ready, rel)
    require(
        ready.get("is_published") is False and not ready.get("errors"),
        "Incomplete draft, review the validation feedback in Zenodo",
    )
    entries = request(files, auth=True)["entries"]
    require(
        len(entries) == 1
        and entries[0]["key"] == rel.filename
        and entries[0]["status"] == "completed"
        and entries[0]["size"] == len(source)
        and entries[0]["checksum"] == file_digest(source),
        "Review the draft contents. No files were deleted.",
    )
    require(
        request(path + "/content", binary=True, auth=True) == source, "Draft byte check failed"
    )
    require(record_id(latest()["id"]) == base_id, "The latest version changed during upload")
    request(url + "/actions/publish", "POST", auth=True)
    # Allow time for the public version list to be indexed. Never publish twice.
    for delay in (1, 3, 5, 10, 20, 40, 60):
        time.sleep(delay)
        current = latest()
        if record_id(current["id"]) == rid:
            return verify_public(current, rel)
    raise SyncError(f"Check record {rid} for indexing or moderation before rerunning")


def reconcile(rel, apply, resume="", authenticated=True):
    current = latest()
    if authenticated:
        # A private deposit read tests the configured credential even in dry-run mode.
        rid = record_id(current["id"])
        owned = request(f"/deposit/depositions/{rid}", auth=True)
        require(
            str(owned["id"]) == rid and owned.get("submitted") is True,
            "Zenodo deposit access check failed",
        )
        print("Verified authenticated access to Zenodo deposit", rid)
    before = version_key(current["metadata"]["version"])
    after = version_key(rel.version)
    if after < before:
        print("Older release. Keeping the latest Zenodo version and citations.")
        return None
    if after == before:
        doi = verify_public(current, rel)
        print("Verified existing archive", doi)
    else:
        # Check all citation targets before the first write to Zenodo.
        citation_patch(rel, "10.5281/zenodo.1")
        if not apply:
            print(f"Preview: would archive {rel.tag} in {CONCEPT}, no changes made")
            return None
        doi = publish_version(current, rel, resume)
        print("Verified published archive", doi)
    changes = citation_patch(rel, doi)
    if all((ROOT / p).read_text(encoding="utf8") == s for p, s in changes.items()):
        print("Citations are already current.")
        return None
    return doi


def update_main(rel, doi):
    # The write job independently checks public metadata. It never sees a
    # Zenodo token or downloads code from another workflow.
    current = latest()
    require(verify_public(current, rel) == doi, "The latest Zenodo DOI changed")
    result = citation_patch(rel, doi)
    for name, body in result.items():
        (ROOT / name).write_text(body, encoding="utf8", newline="\n")
    print("Updated citation metadata for", rel.tag, doi)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "preview":
        item = release(sys.argv[2])
        if item:
            reconcile(item, False, authenticated=False)
        return
    require(
        os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("GITHUB_REPOSITORY") == REPO
        and os.environ.get("GITHUB_REF") == "refs/heads/main",
        "Run the workflow from main",
    )
    mode = sys.argv[1]
    require(mode in ("archive", "update"), "Use preview vX.Y.Z locally")
    tag = os.environ["RELEASE_TAG"]
    if os.getenv("SOURCE_EVENT") == "workflow_run":
        require(
            os.environ.get("SOURCE_WORKFLOW") == ".github/workflows/publish.yml"
            and os.environ.get("ORIGIN_REPO") == REPO
            and os.environ.get("RELEASE_SHA"),
            "Missing trusted release context",
        )
    item = release(tag, os.getenv("RELEASE_SHA", ""))
    if not item:
        return
    print("Verified GitHub release", item.tag, item.commit, item.published)
    if mode == "update":
        update_main(item, os.environ["VERSION_DOI"])
        return
    apply = os.getenv("APPLY") == "true"
    doi = reconcile(item, apply, os.getenv("RESUME_DRAFT", ""))
    if doi and apply:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print(f"doi={doi}\ntag={item.tag}\nsha={item.commit}", file=output)


if __name__ == "__main__":
    try:
        main()
    except (SyncError, KeyError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        raise SystemExit(f"Zenodo synchronization stopped: {error}") from None

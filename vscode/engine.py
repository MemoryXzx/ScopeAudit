"""Private launcher for the bundled ScopeAudit engine. No installation required."""

import io
import json
import sys
import tokenize
from pathlib import Path

root = Path(__file__).resolve().parent
lib = root / "engine" / "src"
if not lib.is_dir():
    lib = root.parent / "src"
sys.path.insert(0, str(lib))


def serve():
    """Read a private stdin pipe. Only the static parser is reachable in this mode."""
    from contextlib import redirect_stderr, redirect_stdout

    from scopeaudit.ci import main as review
    from scopeaudit.file_review import FileCache

    cache = FileCache()
    for request in sys.stdin.buffer:
        try:
            if len(request) > 65536:
                raise ValueError("Too many input paths")
            args = json.loads(request)
            if (
                not isinstance(args, list)
                or args[:1] != ["--repo"]
                or not all(isinstance(x, str) for x in args)
                or any(x in {"--workflow", "--help", "-h"} for x in args)
            ):
                raise ValueError("Expected static review arguments")
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                review(args, cache=cache)
            payload = out.getvalue().strip()
            if not payload or "\n" in payload:
                raise ValueError("Unexpected static response")
        except (ValueError, SystemExit, RecursionError):
            payload = json.dumps(
                {
                    "status": "ERROR",
                    "error": "Invalid static review options. Check the file and branch.",
                }
            )
        print(payload, flush=True)
    return 0


def main():
    mode, *args = sys.argv[1:]
    if mode == "serve":
        return serve()
    if mode == "static":
        from scopeaudit.ci import main as review

        return review(args)
    if mode == "guard":
        # Non-executing workspace actions are separate from the trusted,
        # confirm-every-time replay route below.
        from scopeaudit.__main__ import main as invoke

        if (
            len(args) < 2
            or args[0] != "guard"
            or args[1] not in ("start", "check", "clear", "status", "prove")
            or any(x.split("=")[0] == "--trust" for x in args)
        ):
            print(json.dumps({"status": "ERROR", "error": "Invalid static guard operation"}))
            return 2
        return invoke(args)
    if mode == "dynamic":
        try:
            from scopeaudit.__main__ import main as invoke

            return invoke(args)
        except ImportError as exc:
            print(
                json.dumps(
                    {
                        "status": "ERROR",
                        "error": f"Select a Python 3.11+ interpreter with pytest. {exc}",
                    }
                )
            )
            return 2
    if mode == "snapshot":
        from scopeaudit.gitio import InputError, read_tree, relative, tree

        try:
            repo, commit, file = args
            here = Path(repo)
            file = relative(file)
            if commit.startswith("GUARD/") and "@" in commit:
                from scopeaudit.gitio import root_path
                from scopeaudit.guard import _load, _location

                here = root_path(here)
                name, _, snapshot = commit[6:].partition("@")
                record, files = _load(_location(here, name, False), here, name)
                if record["checksum"] != snapshot or file not in files:
                    raise InputError("Guard snapshot expired or file not captured")
                raw = files[file]
                revision = commit
            else:
                t = tree(here, None, staged=True) if commit == "INDEX" else tree(here, commit)
                if file not in t.entries:
                    raise InputError("File not in snapshot")
                raw = read_tree(here, t, [file])[file]
                revision = t.name
            enc = tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
            print(
                json.dumps({"source": raw.decode(enc, errors="replace"), "revision": revision})
            )
            return 0
        except (InputError, ValueError, OSError, LookupError, SyntaxError) as exc:
            print(json.dumps({"status": "ERROR", "error": str(exc)}))
            return 2
    raise ValueError("Unknown command")


if __name__ == "__main__":
    raise SystemExit(main())

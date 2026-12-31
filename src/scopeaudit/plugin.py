"""The pytest11 entry point. No hooks beyond option registration unless requested."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from . import _supports_pytest

# A static-only install may share an environment with an older pytest.
_SUPPORTED = _supports_pytest(pytest)

if TYPE_CHECKING:
    from collections.abc import Generator
    from typing import Any


def pytest_addoption(parser: pytest.Parser) -> None:
    if not _SUPPORTED:
        return
    parser.addini(
        "scopeaudit_baseline",
        "Opt in to checking a named baseline on ordinary pytest runs",
        default="",
    )
    group = parser.getgroup("scopeaudit", "ScopeAudit (opt-in test inventory checks)")
    group.addoption(
        "--scope-no-case-index",
        action="store_true",
        help="Save file-only evidence without line observations",
    )
    group.addoption(
        "--scope-data",
        action="append",
        default=[],
        metavar="FILE",
        help="Include a local input file in evidence. Repeat for additional files.",
    )
    group.addoption(
        "--scope-trace",
        action="store_true",
        help="Record project Python calls per test (experimental)",
    )
    group.addoption(
        "--scope-xdist",
        action="store_true",
        help="Merge observations from local xdist workers (experimental)",
    )
    group.addoption(
        "--scope-save",
        metavar="NAME",
        help="Save a successful baseline without replacing any existing name",
    )
    group.addoption(
        "--scope-check", metavar="NAME", help="Compare this run with an existing baseline"
    )
    group.addoption(
        "--scope-focus",
        action="store_true",
        help="Mark --scope-check as intentional partial development testing",
    )
    group.addoption(
        "--scope-lang",
        choices=("en", "zh"),
        default="en",
        help="Language of ScopeAudit terminal and HTML reports",
    )
    group.addoption(
        "--scope-html",
        action="store_true",
        help="Also write a self-contained HTML report alongside the JSON",
    )


def pytest_configure(config: pytest.Config) -> None:
    if not _SUPPORTED:
        return
    config.addinivalue_line(
        "markers", "scope_depends(*nodeids): prerequisites for scopeaudit graph selection"
    )
    opt = config.option
    if opt.scope_save is None and opt.scope_check is None:
        opt.scope_check = config.getini("scopeaudit_baseline") or None
    if (
        opt.scope_save is None
        and opt.scope_check is None
        and not opt.scope_focus
        and not opt.scope_html
    ):
        if opt.scope_trace or opt.scope_data or opt.scope_xdist:
            raise pytest.UsageError(
                "ScopeAudit evidence options require --scope-save or --scope-check"
            )
        return
    if opt.scope_save is not None and opt.scope_check is not None:
        raise pytest.UsageError("--scope-save and --scope-check are mutually exclusive")
    if opt.scope_focus and opt.scope_check is None:
        raise pytest.UsageError("--scope-focus requires --scope-check")
    if opt.scope_html and opt.scope_save is None and opt.scope_check is None:
        raise pytest.UsageError("--scope-html requires --scope-check or --scope-save")
    name = opt.scope_save if opt.scope_save is not None else opt.scope_check
    from .store import NAME

    if not NAME.fullmatch(name):
        raise pytest.UsageError("scope name must match [A-Za-z0-9][A-Za-z0-9_-]{0,63}")
    from .evidence import valid

    if not all(valid(x) for x in opt.scope_data):
        raise pytest.UsageError("--scope-data requires project-relative files")
    if hasattr(config, "workerinput") and not opt.scope_xdist:
        return
    from .collector import Observer

    audit = Audit(config, name)
    config.pluginmanager.register(
        Observer(audit.run, audit.sources, audit.base, audit.execution.inputs.captured)
    )
    config.pluginmanager.register(audit.execution)
    if opt.scope_trace or audit.execution.inputs.index:
        from .execution import Trace

        config.pluginmanager.register(Trace(audit.execution.inputs))
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(audit)


class Audit:
    def __init__(self, config: pytest.Config, name: str) -> None:
        from uuid import uuid4

        from .collector import observe_config
        from .model import Baseline, timestamp
        from .store import StoreError, load

        self.start = timestamp()
        self.run_id = uuid4().hex
        self.name = name
        self.root = config.rootpath
        self.intent = (
            "save"
            if config.option.scope_save is not None
            else ("focus" if config.option.scope_focus else "check")
        )
        self.run = observe_config(config)
        self.sources: dict[str, Any] = {}
        from .execution import Execution

        self.base: Baseline | None = None
        self.problem = "baseline_missing"
        if self.intent != "save":
            try:
                self.base = load(self.root, name)
            except StoreError as error:
                self.problem = str(error)
        if self.base and isinstance(self.base.structure, dict):
            prior = self.base.structure.get("inputs")
            if isinstance(prior, dict):
                from .evidence import valid

                names = prior.get("declared", [])
                if isinstance(names, list) and all(
                    isinstance(n, str) and valid(n) for n in names
                ):
                    config.option.scope_data = list(
                        dict.fromkeys([*config.option.scope_data, *names])
                    )
        self.execution = Execution(config, self.run, self.sources)
        if self.base and self.base.context.python == self.run.context.python:
            recipes = (self.base.structure or {}).get("import_syntax_v1")
            if isinstance(recipes, dict):
                self.execution.inputs.prior = recipes

    @(pytest.hookimpl(wrapper=True, tryfirst=True) if _SUPPORTED else pytest.hookimpl())
    def pytest_sessionfinish(self, session: pytest.Session) -> Generator[None, object, object]:
        # Let pytest and other finishers settle exitstatus, even with --no-summary.
        result = yield
        from .render import summary
        from .store import StoreError, publish_report

        self.run.exit_code = int(session.exitstatus)
        self.run.early_stop = bool(session.shouldfail or session.shouldstop) and any(
            key not in self.run.phases for key in self.run.selected
        )
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        # Never mask failures or a successful pytest exit with an audit I/O error.
        try:
            payload = self._finalize()
            lang = session.config.option.scope_lang
            payload["lang"] = lang
            if lang == "zh" and payload["static"]["findings"]:
                from .static import rule_text

                for item in payload["static"]["findings"]:
                    _, item["title"], item["advice"] = rule_text(item["rule"], lang)
            from .identities import fingerprint

            payload["checksum"] = fingerprint(payload)
            try:
                path = publish_report(self.root, self.run_id, payload)
            except StoreError:
                path = None
            lines = summary(payload, path)
            if path and session.config.option.scope_html:
                try:
                    html_path = publish_report(self.root, self.run_id, payload, html=True)
                    lines.append(
                        ("离线报告  " if lang == "zh" else "Offline report  ") + html_path
                    )
                except StoreError:
                    lines.append(
                        "HTML 写入失败，JSON 记录仍可用"
                        if lang == "zh"
                        else "HTML could not be saved. The JSON report is available."
                    )
        except Exception as error:
            lines = [
                f"ScopeAudit UNKNOWN | audit failed ({type(error).__name__}), do not use an old report"
            ]
        if reporter is not None:
            import sys

            encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
            for line in ["", *lines]:
                reporter.write_line(
                    line.encode(encoding, errors="backslashreplace").decode(encoding)
                )
        return result

    def _finalize(self) -> dict[str, Any]:
        from collections import Counter
        from dataclasses import asdict

        from . import __version__
        from .compare import ERRORS, compare, issues, outcomes, save_assessment
        from .model import SCHEMA, Assessment, Baseline, timestamp
        from .snapshot import review_snapshot
        from .store import StoreError, save

        run = self.run
        from .evidence import summarize
        from .selection import audit

        graph = self.execution.finish()
        run.unsupported = issues(run)
        states = outcomes(run)
        graph = summarize(graph, states)
        self.sources["inputs"] = graph
        issue = {"DRIFT": "input_drift", "INCOMPLETE": "input_incomplete"}.get(graph["status"])
        end = timestamp()
        if self.intent == "save":
            assessment = save_assessment(run, states)
            if assessment.verdict == "SAVED" and issue:
                assessment = Assessment("NOT_SAVED", issue)
            if assessment.verdict == "SAVED":
                inputs = self.execution.inputs
                if inputs.index:
                    self.sources["case_lines_v1"] = inputs.index.export()
                self.sources["import_syntax_v1"] = {
                    name: [inputs.start[name], recipe]
                    for name, recipe in inputs.recipes.items()
                }
                candidate = Baseline(
                    self.name, self.run_id, end, run.context, states, self.sources
                )
                try:
                    save(self.root, candidate)
                except StoreError as error:
                    assessment = Assessment("NOT_SAVED", str(error))
                else:
                    self.base = candidate
        else:
            assessment = compare(
                run,
                states,
                self.base,
                focus=self.intent == "focus",
                missing_reason=self.problem,
            )
        if issue and assessment.verdict == "VERIFIED":
            assessment.verdict, assessment.reason = "INCOMPLETE", issue
        selection = audit(run, states, self.base, graph, self.root)
        if self.intent != "save" and selection["failed"] and assessment.verdict == "UNKNOWN":
            assessment = Assessment("FAILED", "test_failure")
        review = review_snapshot(self.base, self.sources, self.intent, assessment)
        totals = Counter(states.values())
        return {
            "schema_version": SCHEMA,
            "plugin_version": __version__,
            "pytest_version": pytest.__version__,
            "run_id": self.run_id,
            "intent": self.intent,
            "baseline_id": self.name,
            "baseline_run_id": self.base.run_id if self.base else None,
            "baseline_created_at": self.base.created_at if self.base else None,
            "baseline_targets": self.base.context.targets if self.base else None,
            "required_ids": sorted(self.base.required)
            if self.base and assessment.required_total
            else None,
            "started_at": self.start,
            "ended_at": end,
            "session_finished": True,
            # Finalization is read-only. Avoid deep-copying every phase record.
            "run": {
                **vars(run),
                "context": vars(run.context),
                "phases": {k: [vars(p) for p in phases] for k, phases in run.phases.items()},
            },
            "outcomes": states,
            "observed": {
                "selected": len(run.selected),
                "deselected": len(set(run.deselected)),
                "called": sum(
                    any(p.when == "call" for p in phases) for phases in run.phases.values()
                ),
                "passed": totals["passed"],
                "errors": sum(totals[x] for x in ERRORS),
                "by_outcome": dict(totals),
            },
            "assessment": asdict(assessment),
            "static": review,
            "selection": selection,
            "evidence": graph,
            "limits": [
                "single_run_only",
                "syntax_is_not_a_semantic_proof",
                "no_business_correctness_claim",
            ],
        }

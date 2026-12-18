"""Local effect adapters for the durable workflow."""
from __future__ import annotations

from dataclasses import replace
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from typing import Any

from .adapters.command import CommandBackend, CommandConfig
from .adapters.demo import DemoBackend
from .adapters.process import environment, execute
from .adapters.providers import CliProvider
from .config import Settings
from .domain import AgentRequest, Role
from .ports import AgentFailure
from .workflow import EffectResult, Stage, WorkflowError
from .workspace import Snapshot, Workspace, WorkspaceError, changes, digest, enforce_scope, manifest


class LocalEffects:
    def __init__(self, workspace: Workspace, *, allow_external: bool = False):
        self.workspace = workspace
        self.allow_external = allow_external

    def settings(self, state: dict[str, Any]) -> Settings:
        config = Settings.from_dict(state["config"])
        if config.external and not self.allow_external:
            raise WorkflowError("External agents and checks require explicit operator opt-in")
        return config

    def agent(self, state: dict[str, Any], request: AgentRequest, timeout: float) -> EffectResult:
        settings = self.settings(state)
        deadline = time.monotonic() + timeout
        source = Snapshot.from_dict(state["candidate"])
        baseline = Snapshot.from_dict(state["baseline"])
        self.workspace.inspect(baseline)
        with TemporaryDirectory(dir=self.workspace.scratch, prefix=f"{request.role.value}-") as directory:
            cwd = Path(directory)
            self.workspace.checkout(source, cwd)
            config = settings.roles[request.role]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AgentFailure("Workflow deadline exhausted")
            backend: Any
            if config is None:
                backend = DemoBackend()
            elif isinstance(config, CommandConfig):
                backend = CommandBackend(replace(config, timeout_seconds=min(config.timeout_seconds, remaining)),
                                         cwd=cwd)
            else:
                backend = CliProvider(config, cwd=cwd, timeout=remaining,
                                      verification=state["verification"] if request.role is Role.REVIEWER else None)
            answer = backend.invoke(request)
            after = manifest(cwd)
            if request.role is not Role.IMPLEMENTER:
                if digest(after) != source.digest:
                    raise AgentFailure("Read-only role changed its working copy")
                return EffectResult(answer, metrics=getattr(backend, "metrics", None))
            diff = changes(self.workspace.inspect(baseline), after)
            try:
                enforce_scope(diff, settings.allowed_paths)
            except WorkspaceError as exc:
                raise AgentFailure("Candidate scope violation") from exc
            candidate = self.workspace.save(cwd)
            return EffectResult(answer, candidate.to_dict(), tuple(diff),
                                getattr(backend, "metrics", None))

    def verify(self, state: dict[str, Any], timeout: float) -> dict[str, Any]:
        config = self.settings(state)
        snapshot = Snapshot.from_dict(state["candidate"])
        self.workspace.inspect(snapshot)
        results = []
        deadline = time.monotonic() + timeout
        for index, check in enumerate(config.checks, 1):
            with TemporaryDirectory(dir=self.workspace.scratch, prefix="check-") as directory:
                cwd = Path(directory)
                self.workspace.checkout(snapshot, cwd)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AgentFailure("Verification deadline exhausted")
                result = execute(check.argv, cwd=cwd, env=environment(check.env_allowlist),
                                 timeout=min(check.timeout_seconds, remaining))
                results.append({
                    "index": index, "returncode": result.returncode,
                    "passed": result.returncode == 0,
                    "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
                    "duration_seconds": round(result.elapsed_seconds, 6),
                })
        self.workspace.inspect(snapshot)
        return {"candidate_digest": snapshot.digest, "passed": all(r["passed"] for r in results),
                "kind": "operator_checks" if results else "synthetic_snapshot_only",
                "checks": results}

    def validate_approval(self, state: dict[str, Any]) -> None:
        # Approval does not run commands, contact a provider, or mutate the source.
        settings = Settings.from_dict(state["config"])
        baseline = self.workspace.inspect(Snapshot.from_dict(state["baseline"]))
        candidate = self.workspace.inspect(Snapshot.from_dict(state["candidate"]))
        diff = changes(baseline, candidate)
        enforce_scope(diff, settings.allowed_paths)
        if diff != state["changes"]:
            raise WorkspaceError("Candidate changes do not match the recorded evidence")
        verification = state.get("verification")
        review = state.get("review")
        if (not verification or verification["passed"] is not True or
                verification["candidate_digest"] != state["candidate"]["digest"] or
                not review or review["decision"] != "accept"):
            raise WorkflowError("Candidate lacks matching verification and review")
        if settings.external and (
            verification["kind"] != "operator_checks" or
            len(verification["checks"]) != len(settings.checks) or
            not all(check["passed"] is True and check["returncode"] == 0
                    for check in verification["checks"])
        ):
            raise WorkflowError("External candidate requires successful operator checks")

    def export_approved(self, state: dict[str, Any], destination: Path) -> None:
        if (state["stage"] != Stage.APPROVED or not state.get("approval") or
                state["approval"]["decision"] != "approve" or
                state["approval"]["candidate_digest"] != state["candidate"]["digest"]):
            raise WorkflowError("Only an approved candidate can be exported")
        self.validate_approval(state)
        if destination.resolve().is_relative_to(self.workspace.root):
            raise WorkspaceError("Export cannot modify private state")
        self.workspace.export(Snapshot.from_dict(state["candidate"]), destination)

"""Promote chosen inputs and observed event counts to a replayable SCRIBE living run."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from . import Session
from .authoring import Command, Project, Row, compile_project


@dataclass
class Result:
    project: Project
    reports: list[Row]
    steps: list[Row]
    until: int
    fingerprint: str

    def count(self, event_type: str) -> int:
        return sum(e["type"] == event_type for r in self.reports for e in r["world_events"])

    def publish(self, directory: str | Path, run_id: str, *, watch: list[str],
                scribe: str | Path | None = None) -> Path:
        """Write local source and packages only after SCRIBE independently reproduces the checks."""
        if self.project.fingerprint() != self.fingerprint:
            raise ValueError("Source changed since simulation")
        if not run_id or run_id.startswith("-") or run_id in self.project.rows("living_runs"):
            raise ValueError(f"Invalid or existing run id: {run_id}")
        if not watch or len(set(watch)) != len(watch):
            raise ValueError("Choose distinct events to check")
        candidate = self.project.edit()
        events = candidate.rows("event_types")
        checks = []
        for n, name in enumerate(watch):
            if name not in events:
                raise ValueError(f"Undeclared event: {name}")
            count = self.count(name)
            checks.append(dict(id=f"count_{n}", kind="event_count", event_type=name, min=count, max=count))
        candidate.source.setdefault("living_runs", []).append(dict(
            id=run_id, label=run_id, graphs=[], steps=deepcopy(self.steps),
            until=self.until, expect=checks,
        ))
        destination = Path(directory).resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise FileExistsError(destination)
        with TemporaryDirectory(dir=destination.parent) as tmp:
            stage = Path(tmp) / "project"
            candidate.export(stage, scribe=scribe)
            compile_project(stage, "run", run_id, "--json", scribe=scribe)
            stage.rename(destination)
        return destination / "dist"


class Experiment:
    """Schedule external commands against a private copy of a self-contained source project."""
    def __init__(self, project: Project):
        self.project = project.edit()
        self.steps: list[Row] = []

    def at(self, tick: int, command: Command) -> Experiment:
        if type(tick) is not int or tick <= 0:
            raise ValueError("Expected a positive integer tick")
        if command.fingerprint is not None and command.fingerprint != self.project.fingerprint():
            raise ValueError("Generated command belongs to a different project revision")
        action = self.project.world_actions[command.type]
        validated = action(**command.params)
        self.steps.append(dict(tick=tick, command=command.type, params=validated.params))
        return self

    def run(self, until: int, *, scribe: str | Path | None = None) -> Result:
        if type(until) is not int or until <= 0 or any(s["tick"] > until for s in self.steps):
            raise ValueError("Choose a positive end tick covering all commands")
        snapshot = self.project.edit()
        meta = snapshot.source["project"]
        steps = sorted(deepcopy(self.steps), key=lambda step: step["tick"])
        with TemporaryDirectory() as tmp:
            export = snapshot.export(tmp, scribe=scribe)
            with Session.open(export, meta["world_id"], meta.get("seed", 0)) as sim:
                sim.set_action_route("performs")
                if snapshot.source.get("perceive_setup"):
                    sim.perceive_setup()
                for i, step in enumerate(steps):
                    sim.submit_at(step["tick"], dict(id=f"input-{i}", type=step["command"], params=step["params"]))
                reports = sim.advance_to(until)
        return Result(snapshot, reports, steps, until, snapshot.fingerprint())

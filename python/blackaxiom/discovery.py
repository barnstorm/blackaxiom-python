"""Investigate learned goal preferences using SCRIBE recordings and controlled edits."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .authoring import Project, Resource, Row, compile_project


@dataclass
class Trial:
    source: Project
    report: Row
    beliefs: dict[tuple[str, str], object]
    observed_at: int
    fingerprint: str

    def events(self, name: str) -> list[Row]:
        return [event for tick in self.report["ticks"] for event in tick["events"]
                if event["type"] == name]

    def decision(self, actor: str) -> Row:
        """Require one completed decision with a corresponding committed world event."""
        choices = [(t["tick"], intent) for t in self.report["ticks"] for intent in t["intents"]
                   if intent["actor"] == actor and intent["status"] == "committed"]
        if len(choices) != 1:
            raise ValueError(f"{actor}: expected one committed decision, found {len(choices)}")
        tick, intent = choices[0]
        if tick <= self.observed_at:
            raise ValueError("Measure beliefs before the decision")
        events = [e["type"] for t in self.report["ticks"] for e in t["events"]
                  if e.get("intent") == intent["intent"]]
        if not events:
            raise ValueError("Missing world confirmation for " + intent["intent"])
        return dict(intent, tick=tick, events=events)

    def discover(self, actor: str) -> list[Candidate]:
        """Follow actual score terms through cited evidence into local declarations."""
        if self.source.fingerprint() != self.fingerprint:
            raise ValueError("Trial source changed")
        intent = self.decision(actor)
        basis = intent["basis"]
        goal = self.source.rows("goals")[basis["goal"]]
        terms = {t["term"]: t["value"] for t in basis["terms"]}
        results = []
        for item in basis["goal_beliefs"]:
            fact = item["belief"]
            evidence = item.get("evidence") or {}
            rule = self.source.rows("learning").get(evidence.get("rule"))
            weights = [w for w in goal.get("weights", []) if w["belief"] == fact]
            contribution = terms.get("belief:" + fact)
            if not rule or len(weights) != 1 or not contribution:
                continue
            if (item["updated_tick"] > self.observed_at
                    or self.beliefs.get((actor, fact)) != item["value"]
                    or rule["event_type"] != evidence.get("event_type")
                    or not any(e["id"] == evidence.get("event") for e in self.events(rule["event_type"]))):
                continue
            results.append(Candidate(deepcopy(rule), goal["id"], deepcopy(weights[0]),
                                     contribution, actor, intent["intent"], self.fingerprint))
        return results


@dataclass(frozen=True)
class Candidate:
    """A proposed learning rule and one scoring term, independent of the selected action."""
    rule: Row
    goal: str
    weight: Row
    contribution: int
    actor: str
    intent: str
    fingerprint: str

    def explain(self) -> str:
        return (f"ANIMUS  {self.rule['event_type']} -> {self.rule['id']} -> "
                f"{self.weight['belief']} -> {self.goal} ({self.contribution:+} utility). "
                f"Observed for {self.actor} in {self.intent}. Test by removing each link.")

    def without(self, project: Project, *, learning=True, weight=True) -> Project:
        """Produce a control, leaving the original project untouched."""
        copy = project.edit()
        if learning:
            copy.source["learning"].remove(self.rule)
        if weight:
            copy.rows("goals")[self.goal]["weights"].remove(self.weight)
        return copy

    def install(self, target: Project, *, goal: str, event: str, rule_id: str) -> Project:
        """Copy the mechanism into a compatible domain. The target supplies goals and actions."""
        copy = target.edit()
        if event not in copy.rows("event_types"):
            raise ValueError(f"Missing evidence event {event}")
        weights = copy.rows("goals")[goal].setdefault("weights", [])
        if any(w["belief"] == self.weight["belief"] for w in weights):
            raise ValueError("Target already weights this belief")
        copy.add("learning", Resource(dict(self.rule, id=rule_id, event_type=event)))
        weights.append(deepcopy(self.weight))
        return copy


class Study:
    """Record external inputs and inspect actor beliefs at a preselected frontier."""
    def __init__(self, *, until: int, observe_at: int, actors: list[str], facts: list[str],
                 scribe: str | Path | None = None):
        if not 0 < observe_at < until or not actors or not facts:
            raise ValueError("Specify actors, beliefs and an observation tick before the end")
        self.until = until
        self.observe_at = observe_at
        self.queries = [(actor, fact) for actor in actors for fact in facts]
        self.scribe = scribe

    def run(self, project: Project, steps: list[Row], *, seed: int) -> Trial:
        source = project.edit()
        source.source["project"]["seed"] = seed
        if any(not 0 < step["tick"] <= self.until for step in steps):
            raise ValueError("Input outside study window")
        for step in steps:
            source.world_actions[step["command"]](**step["params"])
        # No expected decisions or outcomes go into the simulation.
        source.source["living_runs"] = [dict(id="run:study", graphs=[], steps=deepcopy(steps),
                                             until=self.until, expect=[])]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            record = folder / "record.json"
            source.write(folder / "project.json")
            report = json.loads(compile_project(folder, "run", "run:study", "--record", str(record),
                                                "--json", scribe=self.scribe))
            receipts = [s for tick in report["ticks"] for s in tick["steps"]]
            if (len(receipts) != len(steps) or any(s["status"] != "completed" for s in receipts)
                    or report["seed"] != seed):
                raise ValueError(f"Study inputs did not commit as requested: {receipts}")
            flags = [arg for actor, fact in self.queries for arg in ("--belief", f"{actor}={fact}")]
            snapshot = json.loads(compile_project(record, "inspect", "state", "--tick",
                                                  str(self.observe_at), *flags, "--json", scribe=self.scribe))
            beliefs = {(a["query"]["actor"], a["query"]["fact"]): a["value"]
                       for a in snapshot["state"]["answers"]}
            if snapshot["tick"] != self.observe_at or set(beliefs) != set(self.queries):
                raise ValueError("Incomplete observation")
            return Trial(source, report, beliefs, self.observe_at, source.fingerprint())

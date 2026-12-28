"""Intent-specific constructors. Every edit goes into the ordinary SCRIBE source."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .authoring import Action, Declaration, Entity, Graph, Project, Reference, Resource, Row


@dataclass
class Scope:
    project: Project

    def _put(self, section: str, id: str, values: Row) -> Resource:
        if not isinstance(id, str) or not id or "id" in values:
            raise ValueError(f"Invalid {section} id")
        self.project.add(section, Resource(dict(id=id, **values)))
        return Declaration(self.project.rows(section)[id], section)


class World(Scope):
    def declare(self, id: str, *, type: str, attrs: Row) -> Entity:
        """Seed an entity's initial authoritative attributes."""
        self._put("entities", id, dict(type=type, attrs=attrs))
        return self.project.entities[id]

    def permits(self, id: str, *, command: str, inputs: list[str], **options: Any) -> Action:
        """Define a world command. Author its guard with the returned Action."""
        self._put("world_actions", id, dict(command=command, inputs=inputs, **options))
        return self.project.world_actions[id]


class Actor(Scope):
    def believes(self, actor: str, fact: str, value: Any):
        """Seed one actor's initial belief. Later observations use perception rules."""
        row = self.project.rows("actors")[actor]
        row.setdefault("knows", {})[fact] = deepcopy(value)

    def needs(self, id: str, *, rate_per_tick: int, threshold: int, **options: Any) -> Resource:
        """Declare a need. Assign it through an archetype or actor."""
        return self._put("needs", id, dict(rate_per_tick=rate_per_tick, threshold=threshold, **options))

    def pursues(self, id: str, *, wants: Row, **options: Any) -> Resource:
        """Declare a goal. Include its ID in the appropriate archetype."""
        return self._put("goals", id, dict(wants=wants, **options))

    def plans(self, id: str, *, requires: Row, produces: Row, **options: Any) -> Resource:
        """Describe predicted effects. Use performs to request actual execution."""
        return self._put("actions", id, dict(requires=requires, produces=produces, **options))

    def decides(self, id: str, *, goal: Row | None = None, plan: Row | None = None,
                **selectors: Any) -> Resource:
        """Choose evaluation stages. Omitted stages retain the kernel defaults."""
        if goal is not None:
            selectors["goal"] = goal
        if plan is not None:
            selectors["plan"] = plan
        return self._put("decision_profiles", id, selectors)


@dataclass
class Trigger(Scope):
    event: str

    def opens(self, graph: str, *, id: str):
        """Add an activation trigger to an existing graph."""
        row = self.project.graphs[graph].source
        triggers = row.setdefault("activation_triggers", [])
        if not id or any(t["id"] == id for t in triggers):
            raise ValueError(f"Invalid or duplicate trigger {id}")
        triggers.append(dict(id=id, event_type=self.event))


class Story(Scope):
    def declare(self, id: str, *, nodes: list[Row], **options: Any) -> Graph:
        """Define a conditional progression and its nodes."""
        self._put("graphs", id, dict(nodes=nodes, **options))
        return self.project.graphs[id]

    def when(self, event: str) -> Trigger:
        return Trigger(self.project, event)


class Asset(Scope):
    def represents(self, reference: Reference, mark: str, *, scope: str):
        """Associate a persistent placement with a mark for discovery."""
        self.project.mark(reference, mark, scope=scope)

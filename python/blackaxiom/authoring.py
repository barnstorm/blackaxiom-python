"""Editable views over SCRIBE source. Compilation belongs to SCRIBE."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TYPE_CHECKING

from .guidance import Explanation, MISPLACED, describe

if TYPE_CHECKING:
    from .intents import World, Actor, Story, Asset

Row = dict[str, Any]


# NEXUS fixed values are scaled integers. SCRIBE supplies no element schema
# for lists or maps, so only their outer type and map keys are declared.
FIELD_TYPES = {
    "bool": bool, "boolean": bool, "integer": int, "int": int, "fixed": int,
    "string": str, "entity": str, "symbol": str, "list": list, "map": dict,
}


def checked(kind: str, value: Any, path: str) -> Any:
    expected = FIELD_TYPES.get(kind)
    if expected and type(value) is not expected:
        raise TypeError(f"{path}: expected {kind}")
    if kind in ("entity", "symbol") and not value:
        raise ValueError(f"{path}: empty {kind}")
    if kind == "map" and any(not isinstance(key, str) for key in value):
        raise TypeError(f"{path}: expected string keys")
    if type(value) is int and not -(2**63) <= value < 2**63:
        raise OverflowError(path)
    return value


def index(rows: list[Row]) -> dict[str, Row]:
    result = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(f"Invalid or duplicate id {key!r}")
        result[key] = row
    return result


@dataclass(frozen=True, eq=False)
class Expr:
    tree: Any

    def same_tree(self, other: Expr) -> bool:
        return json.dumps(self.tree, sort_keys=True) == json.dumps(other.tree, sort_keys=True)

    def __bool__(self):
        raise TypeError("A symbolic predicate cannot decide a Python branch")

    def __and__(self, other: Expr) -> Expr:
        return Expr({"op": "and", "args": [self.tree, other.tree]})

    def __or__(self, other: Expr) -> Expr:
        return Expr({"op": "or", "args": [self.tree, other.tree]})


@dataclass(frozen=True, eq=False)
class Field:
    entity: str
    key: str
    kind: str

    def eq(self, value: Any) -> Expr:
        checked(self.kind, value, self.entity + "." + self.key)
        return Expr({"op": "eq", "args": [{"attr": {"entity": self.entity, "key": self.key}}, value]})

    __eq__ = eq


class Attributes:
    def __init__(self, entity: Entity, symbolic: bool):
        self._entity = entity
        self._symbolic = symbolic

    def __getitem__(self, key: str) -> Any:
        entity = self._entity
        if self._symbolic:
            return Field(entity.id, key, entity.types[key])
        return entity.source["attrs"][key]

    def __getattr__(self, key: str) -> Any:
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setitem__(self, key: str, value: Any):
        if self._symbolic:
            raise TypeError("Edit attrs, not fields")
        entity = self._entity
        entity.source.setdefault("attrs", {})[key] = checked(entity.types[key], value, entity.id + "." + key)

    def __setattr__(self, key: str, value: Any):
        if key.startswith("_"):
            object.__setattr__(self, key, value)
        else:
            self[key] = value


@dataclass
class Resource:
    source: Row

    @property
    def id(self) -> str:
        return self.source["id"]


@dataclass
class Entity(Resource):
    types: dict[str, str]

    @property
    def attrs(self) -> Attributes:
        return Attributes(self, False)

    @property
    def fields(self) -> Attributes:
        return Attributes(self, True)


@dataclass
class Command:
    type: str
    params: Row
    fingerprint: str | None = None

    def wire(self, *, id: str | None = None) -> Row:
        data = {"type": self.type, "params": deepcopy(self.params)}
        if id is not None:
            data["id"] = id
        return data


@dataclass
class Declaration(Resource):
    section: str


class Action(Resource):
    @property
    def precondition(self) -> Expr:
        return Expr(deepcopy(self.source.get("precondition", True)))

    @precondition.setter
    def precondition(self, predicate: Expr):
        self.source["precondition"] = deepcopy(predicate.tree)

    @property
    def inputs(self) -> dict[str, str]:
        kinds = self.source.get("parameter_types", {})
        names = self.source.get("inputs", [])
        if len(set(names)) != len(names):
            raise ValueError(f"{self.id}: duplicate inputs")
        return {name: kinds.get(name, "any") for name in names}

    def __call__(self, /, **params: Any) -> Command:
        kinds = self.inputs
        if params.keys() != kinds.keys():
            raise TypeError(f"{self.id}: expected {list(kinds)}, got {list(params)}")
        for name, kind in kinds.items():
            checked(kind, params[name], self.id + "." + name)
        return Command(self.id, deepcopy(params))


class Node(Resource):
    def request(self, command: Command):
        self.source.setdefault("start_effects", []).append({
            "type": "request_world_action", "action": command.type,
            "parameters": deepcopy(command.params),
        })


class Graph(Resource):
    @property
    def nodes(self) -> dict[str, Node]:
        return {k: Node(v) for k, v in index(self.source.get("nodes", [])).items()}


@dataclass(frozen=True)
class Reference:
    instance_id: str
    namespace: str
    local_id: str


def compile_project(directory: Path, *args: str, scribe: str | Path | None = None) -> str:
    tool = scribe or os.environ.get("BLACKAXIOM_SCRIBE", "scribe")
    proc = subprocess.run([tool, args[0], directory, *args[1:]], capture_output=True, encoding="utf8")
    if proc.returncode:
        raise ValueError(proc.stdout + proc.stderr)
    return proc.stdout


def _unique(items):
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError(f"Duplicate JSON key {name}")
        result[name] = value
    return result


class Project:
    def __init__(self, source: Row):
        if source.get("format") != "scribe.project" or type(source.get("format_version")) is not int or source["format_version"] != 1:
            raise ValueError("Expected scribe.project version 1")
        self.source = deepcopy(source)

    @classmethod
    def read(cls, path: str | Path) -> Project:
        return cls(json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique))

    def edit(self) -> Project:
        return Project(self.source)

    @property
    def world(self) -> World:
        from .intents import World
        return World(self)

    @property
    def actor(self) -> Actor:
        from .intents import Actor
        return Actor(self)

    @property
    def story(self) -> Story:
        from .intents import Story
        return Story(self)

    @property
    def asset(self) -> Asset:
        from .intents import Asset
        return Asset(self)

    def explain(self, key: str | None = None) -> Explanation:
        """Show all matching IDs, source paths, sections or default owners."""
        return describe(self).select(key)

    def write(self, path: str | Path):
        text = json.dumps(self.source, indent=2, ensure_ascii=False, allow_nan=False)
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text + "\n", encoding="utf8")

    def export(self, directory: str | Path, *, scribe: str | Path | None = None) -> Path:
        """Keep the source alongside the official compiled artifacts in a fresh directory."""
        folder = Path(directory).resolve()
        if folder.exists() and any(folder.iterdir()):
            raise FileExistsError(folder)
        self.write(folder / "project.json")
        compile_project(folder, "validate", "--json", scribe=scribe)
        compile_project(folder, "export", scribe=scribe)
        return folder / "dist"

    def rows(self, section: str) -> dict[str, Row]:
        return index(self.source.get(section, []))

    def add(self, section: str, resource: Resource):
        """Copy a named declaration into another project without sharing mutable state."""
        if isinstance(resource, Declaration) and section != resource.section:
            raise ValueError(f"{resource.id} belongs in {resource.section}")
        for cls, target in ((Entity, "entities"), (Action, "world_actions"), (Graph, "graphs"), (Node, "graphs/nodes")):
            if isinstance(resource, cls) and target != section:
                raise ValueError(f"{resource.id} belongs in {target}, not {section}")
        for field, target in MISPLACED.get(section, {}).items():
            if field in resource.source:
                raise ValueError(f"{section}/{resource.id}/{field} belongs in {target}")
        if resource.id in self.rows(section):
            raise ValueError(f"{section}: duplicate id {resource.id}")
        self.source.setdefault(section, []).append(deepcopy(resource.source))

    @property
    def entities(self) -> dict[str, Entity]:
        schemas = self.rows("entity_types")
        return {key: Entity(row, {a["key"]: a["type"] for a in
                schemas.get(row["type"], {}).get("attributes", [])})
                for key, row in self.rows("entities").items()}

    @property
    def world_actions(self) -> dict[str, Action]:
        return {k: Action(v) for k, v in self.rows("world_actions").items()}

    @property
    def graphs(self) -> dict[str, Graph]:
        return {k: Graph(v) for k, v in self.rows("graphs").items()}

    def mark(self, ref: Reference, symbol: str, *, scope: str):
        key = vars(ref).copy()
        refs = self.source.setdefault("references", [])
        old = next((r for r in refs if all(r.get(k) == v for k, v in key.items())), None)
        if old is None:
            refs.append(dict(key, scope=scope))
        elif old.get("scope") != scope or old.get("retired"):
            raise ValueError("Reference unavailable in this scope")
        marks = self.source.setdefault("marks", [])
        if not any((m if isinstance(m, str) else m["id"]) == symbol for m in marks):
            marks.append(symbol)
        link = dict(reference=key, scope=scope, symbol=dict(kind="mark", id=symbol))
        links = self.source.setdefault("associations", [])
        if link not in links:
            links.append(link)

    def fingerprint(self) -> str:
        text = json.dumps(self.source, sort_keys=True, allow_nan=False)
        return hashlib.sha256(text.encode()).hexdigest()

    def generate(self, path: str | Path):
        from .generate import generate
        generate(self, Path(path))

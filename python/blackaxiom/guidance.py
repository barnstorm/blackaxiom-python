"""Source-level explanations for SCRIBE v1 and the default BlackAxiom providers."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .authoring import Project


# These are authoring destinations. The runtime can replace any slot.
GROUPS = {
    "EDICT": ("world", "edictpack.json", "The world validates changes and owns committed facts.",
              "entity_types relationship_kinds resources event_types entities relationships society offers holds reports rules checks world_actions projections conditions collections procedures stabilization invariants"),
    "ANIMUS": ("actors", "animuspack.json", "The actor retains its own knowledge, motivations and activity.",
               "needs goals actions archetypes actors perception inference_rules learning belief_decay collectives promotions activities routines decision_profiles actor_settings fidelity"),
    "OMEN": ("narrative", "cngpack.json", "Narrative progress depends on conditions and confirmed outcomes.",
             "graphs nodes"),
    "NEXUS": ("", "symbols.json", "Shared vocabulary identifies the same declaration across providers.",
              "host_actions observer_policies predicates attributes units capabilities result_types time_types authority_scopes transitions"),
    "SIGIL": ("", "sigil.json", "Discovery associates persistent references with symbols. The host resolves objects and the world checks permission.",
              "marks references associations private_scopes"),
    "SCRIBE": ("", "", "An authoring check or scenario exercises behavior without adding a runtime rule.",
               "scenarios trials living_runs actor_runs calibrations"),
}
OWNER = {section: owner for owner, (_, _, _, sections) in GROUPS.items() for section in sections.split()}
WHY = {
    "entities": "Initial authoritative state. Change live state through a permitted world action.",
    "world_actions": "The world checks the guard and commits or refuses a requested change.",
    "event_types": "Shared event signature. An emitted event is evidence, not automatic actor knowledge.",
    "perception": "Observation updates recipients' beliefs subject to visibility.",
    "learning": "Experience changes an actor's estimates.",
    "needs": "A persistent drive belongs to an actor.",
    "goals": "An actor ranks desired states when eligible. A goal alone grants no permission.",
    "actions": "A plan predicts effects. The executor must obtain the actual outcome.",
    "decision_profiles": "ANIMUS selects a decision provider per stage. ORACLE is optional. A custom provider requires host registration.",
    "nodes": "OMEN tracks eligibility and outcomes. A request still needs the designated authority.",
    "host_actions": "Shared signature for work carried out and reported by the host.",
    "promotions": "Host bindings describe how a world individual becomes an actor.",
}


@dataclass(frozen=True)
class Entry:
    path: str
    id: str
    owner: str
    why: str
    artifact: str
    triggers: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Explanation:
    entries: tuple[Entry, ...]

    def to_dict(self) -> list[dict]:
        return [asdict(row) for row in self.entries]

    def select(self, key: str | None = None) -> Explanation:
        if key is None:
            return self
        found = tuple(r for r in self.entries if key in (r.id, r.path, r.owner, r.path.split("/")[0]))
        if not found:
            raise KeyError(key)
        return Explanation(found)

    def __str__(self) -> str:
        lines = []
        for row in self.entries:
            lines.append(f"{row.path} → {row.owner} ({row.artifact})  {row.why}")
            for title, values in (("When", row.triggers), ("Uses", row.dependencies), ("Check", row.warnings)):
                if values:
                    lines.append(f"  {title}  " + ", ".join(values))
        return "\n".join(lines)


def walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def describe(project: Project) -> Explanation:
    doc = project.source
    world = doc["project"]["world_id"]
    modules = doc.get("modules", {})
    entries = []
    world_ids = set(project.world_actions)
    host_ids = set(project.rows("host_actions"))
    individuals = {r["params"]["id"]: f"society/{r.get('id', i)}"
                   for i, r in enumerate(doc.get("society", []))
                   if r.get("command") == "core:create_individual" and "id" in r.get("params", {})}

    def add(section, path, key, row):
        owner = OWNER[section]
        slot, suffix, why, _ = GROUPS[owner]
        artifact = f"{world}.{suffix}" if suffix else "project.json"
        triggers, deps, warnings = [], [], []
        if slot and modules.get(slot) is False:
            warnings.append(f"{slot} disabled. Check module selection before export")
            artifact = "disabled"
        elif section == "promotions":
            artifact = f"{world}.actorbindings.json"
        if section in ("actions", "nodes"):
            def request(name):
                if name in world_ids:
                    deps.append("world_actions/" + name)
                elif name in host_ids:
                    deps.append("host_actions/" + name)
                else:
                    warnings.append(f"Check command {name!r} against imports and host bindings")
            if section == "actions":
                binding = row.get("performs")
                if isinstance(binding, dict) and binding.get("command"):
                    request(binding["command"])
                    deps.append(f"{world}.actorbindings.json")
                triggers.extend("requires " + k for k in row.get("requires", {}))
            else:
                for part in walk(row):
                    if part.get("type") == "request_world_action" and part.get("action"):
                        request(part["action"])
                    if part.get("event_type"):
                        triggers.append("event " + part["event_type"])
                    if part.get("op") == "request_result_is":
                        triggers.append("request " + str(part.get("value")))
        if section == "graphs":
            for rule in row.get("activation_triggers", []):
                if rule.get("event_type"):
                    triggers.append("event " + rule["event_type"])
            for node in row.get("nodes", []):
                deps.append(path + "/nodes/" + node["id"])
        if section in ("learning", "perception", "promotions") and row.get("event_type"):
            triggers.append("event " + row["event_type"])
            deps.append("event_types/" + row["event_type"])
        if section == "goals":
            triggers.extend("eligible on " + k for k in row.get("only_if", {}))
            deps.extend("belief " + w["belief"] for w in row.get("weights", []) if "belief" in w)
            if row.get("need"):
                deps.append("needs/" + row["need"])
        if section == "decision_profiles":
            for stage in ("goal", "plan"):
                provider = (row.get(stage) or {}).get("provider", "reference")
                deps.append(f"{stage} → {provider}")
                if provider != "reference":
                    warnings.append(f"Verify host registration for {provider}")
        if section == "world_actions":
            for item in walk(row.get("precondition")):
                attr = item.get("attr")
                if isinstance(attr, dict) and isinstance(attr.get("entity"), str):
                    deps.append(f"entities/{attr['entity']}.{attr.get('key')}")
        if section == "actors":
            for field, target in (("entity", "entities"), ("archetype", "archetypes")):
                if row.get(field):
                    path_ref = f"{target}/{row[field]}"
                    deps.append(individuals.get(row[field], path_ref) if field == "entity" else path_ref)
        if section == "archetypes":
            for group in ("actions", "goals"):
                deps.extend(f"{group}/{v}" for v in row.get(group, []))
        if section == "entities" and row.get("type"):
            deps.append("entity_types/" + row["type"])
        if section == "living_runs":
            triggers.extend(f"tick {s.get('tick')} → {s['command']}" for s in row.get("steps", []) if "command" in s)
        if section == "nodes" and ("wants" in row or "urgency" in row):
            warnings.append("Check actor.pursues for ongoing motivation. Keep only narrative progress here")
        if section == "actions" and "produces" in row and "performs" not in row:
            warnings.append("If a world change is intended, check execution bindings. Predictions alone do not commit facts")
        for foreign, hint in MISPLACED.get(section, {}).items():
            if foreign in row:
                warnings.append(f"{foreign} belongs in {hint}")
        entries.append(Entry(path, key, owner, WHY.get(section, why), artifact,
                             tuple(dict.fromkeys(triggers)), tuple(dict.fromkeys(deps)), tuple(warnings)))

    for section in sorted(doc.keys() & OWNER.keys()):
        rows = doc[section]
        if section == "nodes" or not rows:
            continue
        if not isinstance(rows, list) or section in ("references", "associations", "private_scopes"):
            # Avoid exposing private reference identities in generated help.
            add(section, section, section, {})
            continue
        for i, item in enumerate(rows):
            row = item if isinstance(item, dict) else {}
            key = str(row.get("id", item if isinstance(item, str) else i))
            path = f"{section}/{key}"
            add(section, path, key, row)
            if section == "graphs":
                for node in row.get("nodes", []):
                    add("nodes", path + "/nodes/" + node["id"], node["id"], node)
    return Explanation(tuple(entries))


# Only fields known to have another authoring destination. SCRIBE owns full validation.
MISPLACED = {
    "goals": {"performs": "actions (actor.plans)", "start_effects": "graphs/nodes (story)",
              "provider": "decision_profiles (actor.decides)"},
    "actions": {"precondition": "world_actions (world.permits)", "wants": "goals (actor.pursues)"},
    "world_actions": {"wants": "goals (actor.pursues)", "produces": "actions (actor.plans)"},
    "graphs": {"wants": "goals (actor.pursues)", "performs": "actions (actor.plans)"},
    "decision_profiles": {"wants": "goals (actor.pursues)", "effects": "world_actions (world.permits)"},
}

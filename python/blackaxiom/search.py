"""Find single-input decision contrasts and reduce their SCRIBE reproducer."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from itertools import combinations
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .authoring import Project, Row, compile_project

RULES = ("learning", "perception", "graphs", "inference_rules", "belief_decay", "rules", "stabilization")
SUPPORT = ("actors", "archetypes", "actions", "goals", "society", "world_actions",
           "event_types", "entities", "entity_types", "predicates", "needs", "attributes")
TESTS = ("scenarios", "trials", "actor_runs", "calibrations", "living_runs")


class InvalidVariant(ValueError):
    """The authoring compiler rejected this particular subset."""


class RejectedInput(ValueError):
    """A trial cannot proceed because a scheduled command was refused."""


def _run(project, cases, seed, scribe):
    """Run only our schedules. Preserve the original project and avoid test leakage."""
    copy = project.edit()
    for name in TESTS:
        copy.source.pop(name, None)
    copy.source["project"]["seed"] = seed
    copy.source["living_runs"] = [
        dict(id=f"run:probe{i}", graphs=[], until=c["until"], steps=c["steps"], expect=[])
        for i, c in enumerate(cases)
    ]
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        copy.write(path / "project.json")
        try:
            data = compile_project(path, "run", "--json", scribe=scribe)
        except ValueError as exc:
            # A later rejection follows the JSON output of earlier successful runs.
            message = str(exc).rstrip().split("\n")[-1]
            if message.startswith("error: step at tick ") and "was rejected:" in message:
                raise RejectedInput(message) from exc
            if "unresolved reference(s) must be declared before export" in message:
                raise InvalidVariant(str(exc)) from exc
            # Treat only confirmed authoring errors as invalid subsets. An execution
            # error, broken CLI or malformed output must abort the proof.
            try:
                compile_project(path, "validate", "--json", scribe=scribe)
            except ValueError as diagnostic:
                parsed = json.loads(str(diagnostic))
                if parsed.get("errors", 0) > 0:
                    raise InvalidVariant(str(exc)) from exc
            raise
    decoder = json.JSONDecoder()
    reports = {}
    cursor = 0
    while cursor < len(data):
        if data[cursor].isspace():
            cursor += 1
            continue
        report, cursor = decoder.raw_decode(data, cursor)
        if report["seed"] != seed or report["failed"] or report["run"] in reports:
            raise RuntimeError("Unexpected SCRIBE result")
        reports[report["run"]] = report
    if len(reports) != len(cases):
        raise RuntimeError("Incomplete SCRIBE batch")
    return [_trace(reports[f"run:probe{i}"], c) for i, c in enumerate(cases)]


def _trace(report, case):
    ticks = report["ticks"]
    receipts = [step for t in ticks for step in t["steps"]]
    if len(receipts) != len(case["steps"]) or any(r["status"] != "completed" for r in receipts):
        return None
    events = {}
    for tick in ticks:
        for event in tick["events"]:
            if event.get("intent"):
                events.setdefault(event["intent"], []).append((tick["tick"], event["type"]))
    choices = []
    for tick in ticks:
        for intent in tick["intents"]:
            if intent["status"] != "committed":
                continue
            confirmation = events.get(intent["intent"])
            if not confirmation:
                return None
            choices.append((tick["tick"], intent["actor"], intent["action"], tuple(sorted(confirmation))))
    return tuple(sorted(choices))


@dataclass
class Contrast:
    cases: list[Row]
    omitted: Row
    before: tuple
    after: tuple
    changed: tuple
    source: str
    seeds: tuple[int, ...]

    def explain(self):
        return " / ".join(f"{actor} at tick {tick}: {a} -> {b}" for tick, actor, a, b in self.changed)

    def summary(self) -> Row:
        return dict(change=self.explain(), added=self.omitted, context=self.cases[0],
                    seeds=self.seeds, source=self.source)


def _flips(left, right):
    if not left or not right:
        return ()
    def group(trace):
        result = {}
        for tick, actor, action, _ in trace:
            result.setdefault((tick, actor), []).append(action)
        return result
    a, b = group(left), group(right)
    return tuple((tick, actor, a[tick, actor][0], b[tick, actor][0])
                 for tick, actor in sorted(a.keys() & b.keys())
                 if len(a[tick, actor]) == len(b[tick, actor]) == 1 and a[tick, actor] != b[tick, actor])


def scan(project: Project, *, seeds=(7, 31), scribe=None, max_cases=100) -> list[Contrast]:
    """Rank reproducible choice reversals, without a target actor or action."""
    seeds = tuple(dict.fromkeys(seeds))
    if not seeds:
        raise ValueError("At least one seed is required")
    cases, lookup, pairs = [], {}, {}

    def insert(until, steps):
        case = dict(until=until, steps=deepcopy(steps))
        key = json.dumps(case, sort_keys=True)
        if key not in lookup:
            if len(cases) >= max_cases:
                raise ValueError("Input search exceeds max_cases")
            lookup[key] = len(cases)
            cases.append(case)
        return lookup[key]

    for run in project.source.get("living_runs", []):
        if run.get("host") or run.get("graphs"):
            continue
        steps = run.get("steps", [])
        if not steps or any(set(step) - {"tick", "command", "params"} or "command" not in step for step in steps):
            continue
        full = insert(run["until"], steps)
        for i, step in enumerate(steps):
            short = insert(run["until"], steps[:i] + steps[i+1:])
            pairs[short, full] = step
    if not cases:
        raise ValueError("No supported external command schedules")
    def batch(schedules, seed):
        try:
            return _run(project, schedules, seed, scribe)
        except RejectedInput:
            # A deleted prerequisite can invalidate a single schedule.
            if len(schedules) == 1:
                return [None]
            mid = len(schedules) // 2
            return batch(schedules[:mid], seed) + batch(schedules[mid:], seed)

    runs = [batch(cases, seed) for seed in seeds]
    matches = []
    for (a, b), step in pairs.items():
        before, after = runs[0][a], runs[0][b]
        changed = _flips(before, after)
        if changed and all(r[a] == before and r[b] == after for r in runs[1:]):
            matches.append(Contrast([cases[a], cases[b]], step, before, after, changed,
                                    project.fingerprint(), seeds))
    return sorted(matches, key=lambda m: (-len(m.changed), len(m.cases[1]["steps"]),
                                          json.dumps(m.cases, sort_keys=True)))


def _pool(project, groups):
    for section in groups:
        for row in project.source.get(section, []):
            if "id" in row:
                yield f"{section}/{row['id']}"
    if groups == RULES:
        for goal in project.source.get("goals", []):
            for n, _ in enumerate(goal.get("weights", [])):
                yield f"goals/{goal['id']}/weights/{n}"


def _subset(project, removed):
    copy = project.edit()
    for section in RULES + SUPPORT:
        if section in copy.source:
            copy.source[section] = [r for r in copy.source[section]
                                    if "id" not in r or f"{section}/{r['id']}" not in removed]
    for goal in copy.source.get("goals", []):
        if "weights" in goal:
            goal["weights"] = [w for i, w in enumerate(goal["weights"])
                               if f"goals/{goal['id']}/weights/{i}" not in removed]
    if "graphs" in project.source and not copy.source["graphs"]:
        copy.source["modules"]["narrative"] = False
    return copy


@dataclass
class Reduction:
    project: Project
    evidence: Row

    def summary(self) -> Row:
        """A short answer for tools. Keep full measurements in the evidence file."""
        e = self.evidence
        return dict(change=e["changed"], added=e["omitted"], seeds=e["seeds"],
                    exact_rule_minimum=e["minimum_with_original_support"],
                    original_rule_count=len(e["rule_pool"]), rule_tests=e["rule_tests"],
                    single_deletion_minimum=len(e["single_deletion_checks"]),
                    subsets_evaluated=e["unique_subsets"],
                    limits="Exact for rule subsets with original support. Other rows tested one deletion at a time.")

    def export(self, directory: Path, *, scribe=None):
        """Verify the retained scenarios once more before exposing any output."""
        destination = Path(directory).resolve()
        if destination.exists():
            raise FileExistsError(destination)
        if self.project.fingerprint() != self.evidence["reduced"]:
            raise ValueError("Reduced source changed")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as tmp:
            stage = Path(tmp) / "reproducer"
            self.project.export(stage, scribe=scribe)
            for name in self.project.rows("living_runs"):
                compile_project(stage, "run", name, "--json", scribe=scribe)
            (stage / "reduction.json").write_text(json.dumps(self.evidence, indent=2), encoding="utf8")
            (stage / "summary.json").write_text(json.dumps(self.summary(), indent=2), encoding="utf8")
            stage.rename(destination)


def minimize(project: Project, contrast: Contrast, *, scribe=None, max_rules=10) -> Reduction:
    """Exact minimum for a bounded rule pool, then single-deletion reduction of support."""
    if project.fingerprint() != contrast.source:
        raise ValueError("Contrast belongs to a different project revision")
    rules = tuple(_pool(project, RULES))
    support = tuple(_pool(project, SUPPORT))
    if len(rules) > max_rules or len(set(rules + support)) != len(rules + support):
        raise ValueError("Rule budget exceeded or ambiguous declaration paths")
    expected = [contrast.before, contrast.after]
    cache = {}

    def verdict(dropped):
        key = frozenset(dropped)
        if key not in cache:
            variant = _subset(project, key)
            result = "match"
            for seed in contrast.seeds:
                try:
                    observed = _run(variant, contrast.cases, seed, scribe)
                except InvalidVariant:
                    result = "invalid source"
                    break
                except RejectedInput:
                    result = "input rejected"
                    break
                if observed != expected:
                    result = "input refused or unconfirmed" if None in observed else "different decisions"
                    break
            cache[key] = result
        return cache[key]

    if verdict(set()) != "match":
        raise ValueError("Original contrast did not reproduce")
    tested = Counter()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as pool:
        for size in range(len(rules) + 1):
            level = [set(rules).difference(kept) for kept in combinations(rules, size)]
            outcomes = list(pool.map(verdict, level))
            tested.update(outcomes)
            if "match" in outcomes:
                removed = level[outcomes.index("match")]
                break
    exact = sorted(set(rules) - removed)
    # Remove support only after establishing the bound in the original context.
    # Retry all surviving declarations after each pass to handle dependencies.
    while True:
        witnesses = {}
        previous = len(removed)
        for name in support + rules:
            if name in removed:
                continue
            status = verdict(removed | {name})
            if status == "match":
                removed.add(name)
            else:
                witnesses[name] = status
        if len(removed) == previous:
            break
    reduced = _subset(project, removed)
    for section in TESTS:
        reduced.source.pop(section, None)
    reduced.source["project"]["seed"] = contrast.seeds[0]
    runs = []
    for label, case, trace in zip(("before", "after"), contrast.cases, expected):
        counts = Counter((actor, action) for _, actor, action, _ in trace)
        checks = [dict(id=f"choice{i}", kind="intent_count", actor=actor, action=action,
                       status="committed", min=n, max=n)
                  for i, ((actor, action), n) in enumerate(counts.items())]
        runs.append(dict(id="run:" + label, graphs=[], expect=checks, **deepcopy(case)))
    reduced.source["living_runs"] = runs
    return Reduction(reduced, dict(source=contrast.source, reduced=reduced.fingerprint(),
        seeds=contrast.seeds, omitted=contrast.omitted, changed=contrast.changed,
        traces=expected, rule_pool=rules, minimum_with_original_support=exact,
        rule_tests=dict(tested), support_pool=support, removed=sorted(removed),
        single_deletion_checks=witnesses, unique_subsets=len(cache)))


def main():
    """Report JSON on stdout so agents can select a finding without reading source JSON."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--extract", type=Path, help="Write one verified reproducer to a fresh directory")
    parser.add_argument("--seed", action="append", type=int)
    args = parser.parse_args()
    project = Project.read(args.project)
    matches = scan(project, seeds=args.seed or (7, 31))
    if args.extract is None:
        print(json.dumps([dict(index=i, **m.summary()) for i, m in enumerate(matches)]))
        return
    if not 0 <= args.index < len(matches):
        parser.error("No matching contrast at this index")
    result = minimize(project, matches[args.index])
    result.export(args.extract)
    print(json.dumps(result.summary()))


if __name__ == "__main__":
    main()

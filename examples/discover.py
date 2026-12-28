"""Investigate quality control, then test the proposed mechanism on a patrol."""
from dataclasses import asdict
import json
from pathlib import Path
import sys

from blackaxiom.authoring import Project, compile_project
from blackaxiom.discovery import Study


def patrol():
    """An independent target domain with two choices and no initial learning."""
    p = Project({
        "format": "scribe.project", "format_version": 1,
        "project": dict(id="ford:patrol", label="Patrol", version="0.1.0", world_id="ford",
                        seed=41, profile="persistent_society"),
        "modules": dict(world=True, actors=True, narrative=False),
        "predicates": [dict(id=k, label=k, type="int" if k == "risk" else "bool")
                       for k in ("risk", "ready", "scouted", "crossed")],
        "society": [dict(id="setup:ranger", command="core:create_individual",
                         params=dict(id="individual:ranger", display_name="Ranger"))],
        "event_types": [], "perception": [], "actor_settings": {"goal_hysteresis": 0},
        "archetypes": [dict(id="role:patrol", label="Patrol", goals=["goal:scout", "goal:cross"],
                            actions=["action:scout", "action:cross"])],
        "actors": [dict(id="agent:ranger", archetype="role:patrol", entity="individual:ranger")],
    })
    for event in ("warning", "arrive", "scout", "cross"):
        name = "ford:" + event
        p.source["event_types"].append(dict(id=name, label=event, fields=[dict(name="who", kind="entity")]))
        guard = {}
        if event in ("scout", "cross"):
            guard["precondition"] = dict(op="eq", args=[dict(event_field="actor_id"), dict(event_field="who")])
        p.world.permits(name, label=event, command="core:emit", inputs=["who"],
                        parameter_types={"who": "string"}, **guard)
        if event != "warning":
            p.source["perception"].append(dict(id="observe:" + event, label=event, event_type=name,
                subject={"value": "agent"}, predicate={"value": "ready"}, value={"value": event == "arrive"},
                recipients={"payload": "agents.who"}))
    for action, urgency in (("scout", 0), ("cross", 680)):
        effect = {"agent." + action + "ed": True}
        p.actor.pursues("goal:" + action, label=action, wants=effect, urgency=urgency, only_if={"agent.ready": True})
        p.actor.plans("action:" + action, label=action, requires={"agent.ready": True}, produces=effect,
                      performs=dict(command="ford:" + action, params={"who": "$actor"}))
    return p


def step(tick, command, who="controller"):
    return dict(tick=tick, command=command, params={"who": "individual:" + who})


def investigate(source: Path, output: Path):
    project = Project.read(source)
    controller, peer = "agent:controller", "agent:peer"
    study = Study(until=20, observe_at=15, actors=[controller, peer], facts=["agent.risk"])
    two = [step(2, "quality:return"), step(9, "quality:return"), step(16, "quality:lot_ready")]
    observed = study.run(project, two, seed=7)
    candidate, = observed.discover(controller)
    print(candidate.explain())
    measurements = []

    def measure(label, trial, *actors):
        decisions = {}
        for actor in actors:
            intent = trial.decision(actor)
            decisions[actor] = dict(risk=trial.beliefs[actor, "agent.risk"], action=intent["action"],
                                    tick=intent["tick"], events=intent["events"], basis=intent["basis"])
        measurements.append(dict(case=label, seed=trial.report["seed"], source=trial.fingerprint,
                                 world_hash=trial.report["world_hash"], inputs=trial.source.rows("living_runs")["run:study"]["steps"],
                                 notices=len(trial.events("quality:notice")), decisions=decisions))
        print(label, trial.report["seed"], [(a, d["risk"], d["action"]) for a, d in decisions.items()])
        return tuple((d["risk"], d["action"]) for d in decisions.values())

    slow, fast = project.edit(), project.edit()
    slow.rows("learning")[candidate.rule["id"]]["rate"] = 250
    fast.rows("learning")[candidate.rule["id"]]["rate"] = 800
    cases = [
        ("two", project, two),
        ("one", project, [two[0], two[2]]),
        ("suspended", project, [two[0], step(8, "quality:suspend"), *two[1:]]),
        ("no learning", candidate.without(project, weight=False), two),
        ("no weight", candidate.without(project, learning=False), two),
        ("slow learning, two", slow, two),
        ("fast learning, one", fast, [two[0], two[2]]),
    ]
    # Record responses first. Expectations below qualify the hypothesis after simulation.
    checks = []
    for seed in (7, 31):
        for label, variant, commands in cases:
            trial = observed if label == "two" and seed == 7 else study.run(variant, commands, seed=seed)
            actual, = measure(label, trial, controller)
            checks.append(actual == {"two": (750, "action:test"), "one": (500, "action:release"),
                                      "suspended": (500, "action:release"), "no learning": (None, "action:release"),
                                      "no weight": (750, "action:release"),
                                      "slow learning, two": (actual[0], "action:release"),
                                      "fast learning, one": (800, "action:test")}[label])
            if label == "slow learning, two":
                checks.append(250 < actual[0] < 600)
        for recipient in ("controller", "peer"):
            commands = [step(t, "quality:notice", recipient) for t in (2, 9)] + [step(16, "quality:shift")]
            pair = measure("inform " + recipient, study.run(project, commands, seed=seed), controller, peer)
            expected = ((750, "action:test"), (None, "action:release"))
            checks.append(pair == (expected if recipient == "controller" else expected[::-1]))

    target = patrol()
    adapted = candidate.install(target, goal="goal:scout", event="ford:warning", rule_id="ford:lesson")
    ranger = "agent:ranger"
    transfer = Study(until=20, observe_at=15, actors=[ranger], facts=["agent.risk"])
    runs = []
    for name, variant, times in [("control", target, [3, 10]), ("single", adapted, [3]),
                                 ("double", adapted, [3, 10])]:
        commands = [step(t, "ford:warning", "ranger") for t in times] + [step(16, "ford:arrive", "ranger")]
        trial = transfer.run(variant, commands, seed=41)
        actual, = measure(name, trial, ranger)
        checks.append(actual == {"control": (None, "action:cross"), "single": (500, "action:cross"),
                                 "double": (750, "action:scout")}[name])
        if name != "control":
            runs.append(dict(id="run:" + name, graphs=[], until=20, steps=commands, expect=[
                dict(id="choice", kind="intent_count", actor=ranger, action=actual[1], status="committed", min=1, max=1),
                dict(id="evidence", kind="belief", actor=ranger, fact="agent.risk", equals=actual[0]),
            ]))
    output.mkdir(parents=True, exist_ok=False)
    report = dict(candidate=asdict(candidate), measurements=measurements, qualified=False)
    evidence = output / "evidence.json"
    evidence.write_text(json.dumps(report, indent=2), encoding="utf8")
    if not all(checks):
        raise ValueError("Qualification failed. See evidence.json")
    adapted.source["living_runs"] = runs
    destination = output / "patrol"
    adapted.export(destination)
    for run in runs:
        compile_project(destination, "run", run["id"], "--json")
    report["qualified"] = True
    evidence.write_text(json.dumps(report, indent=2), encoding="utf8")
    return report


if __name__ == "__main__":
    investigate(Path(sys.argv[1]), Path(sys.argv[2]))

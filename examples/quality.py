"""Run two authored scenarios, restoring each at its checkpoint."""
import json
from collections import Counter
from pathlib import Path
import sys

from blackaxiom import Session


def simulate(folder, name):
    source = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    project = source["project"]
    run = next(r for r in source["living_runs"] if r["id"] == name)
    export, world = folder / "dist", project["world_id"]
    with Session.open(export, world, project["seed"], graphs=run["graphs"]) as sim:
        sim.set_action_route("performs")
        if source["perceive_setup"]:
            sim.perceive_setup()
        for index, step in enumerate(run["steps"]):
            sim.submit_at(step["tick"], {
                "id": f"input-{index}", "type": step["command"], "params": step["params"]
            })
        reports = sim.advance_to(run["save_load_at"])
        checkpoint = sim.save().require_complete()

    with Session.load(export, world, checkpoint) as resumed:
        reports.extend(resumed.advance_to(run["until"]))
    return Counter(event["type"] for report in reports for event in report["world_events"])


if __name__ == "__main__":
    folder = (Path(sys.argv[1]) if len(sys.argv) > 1 else
              Path(__file__).resolve().parents[1] / "target/experience")
    for scenario in ("run:two", "run:refused"):
        counts = simulate(folder, scenario)
        print(scenario, {k: counts["quality:" + k] for k in ("notice", "test", "release")})

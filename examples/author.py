"""Compare two initial states and keep the one that leads to a test."""
from pathlib import Path
import sys

from blackaxiom.authoring import Project, Reference
from blackaxiom.experiment import Experiment


def choose(source: Path, output: Path):
    base = Project.read(source)
    base.mark(Reference("art", "placement", "bench7"), "quality:inspection", scope="quality:assets")
    winner = None
    for cleared in (False, True):
        trial = base.edit()
        office = trial.entities["office:quality"]
        office.attrs.cleared = cleared
        trial.world_actions["quality:notice"].precondition = office.fields.cleared.eq(True)
        actions = trial.world_actions
        who = "individual:controller"
        result = (Experiment(trial)
                  .at(2, actions["quality:return"](who=who))
                  .at(9, actions["quality:return"](who=who))
                  .at(16, actions["quality:lot_ready"](who=who))
                  .run(20))
        print("cleared", cleared, "tests", result.count("quality:test"),
              "releases", result.count("quality:release"))
        if result.count("quality:test") == 1 and not result.count("quality:release"):
            winner = result
    if winner is None:
        raise RuntimeError("No trial satisfied the selection rule")
    dist = winner.publish(output, "run:selected",
                          watch=["quality:notice", "quality:test", "quality:release"])
    Project.read(output / "project.json").generate(output / "quality.py")
    print("Verified export", dist)


if __name__ == "__main__":
    choose(Path(sys.argv[1]), Path(sys.argv[2]))

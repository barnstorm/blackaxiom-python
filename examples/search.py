"""Find input-sensitive choices without naming an actor, action, event or score."""
import json
from pathlib import Path
import sys

from blackaxiom.authoring import Project
from blackaxiom.search import scan, minimize


def search(source, output):
    project = Project.read(source)
    matches = scan(project)
    if not matches:
        raise ValueError("No reproducible choice reversals in these schedules")
    for match in matches:
        print(match.explain(), "when adding", match.omitted, flush=True)
    result = minimize(project, matches[0])
    result.export(output)
    (output / "contrasts.json").write_text(json.dumps([
        dict(cases=m.cases, added=m.omitted, changed=m.changed) for m in matches
    ], indent=2), encoding="utf8")
    print("Minimum with original support", result.evidence["minimum_with_original_support"])
    print("Retained", result.evidence["single_deletion_checks"])


if __name__ == "__main__":
    search(Path(sys.argv[1]), Path(sys.argv[2]))

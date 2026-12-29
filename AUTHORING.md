# From a SCRIBE project to Python and back

Install the [wheel](README.md) in a Python 3.11 environment. Reading source,
generating a module, editing and constructing commands work with the wheel
alone. Simulation from source and export also need the matching SCRIBE CLI.
Set `BLACKAXIOM_SCRIBE` to its absolute path or put `scribe` on PATH.

## Run a complete experiment

From the binding directory after running `python verify.py` and installing
the wheel in `.venv` as described in the README, use PowerShell.

```powershell
$env:BLACKAXIOM_SCRIBE = (Resolve-Path target/authoring/debug/scribe.exe).Path
.venv/Scripts/python.exe examples/author.py fixtures/experience/project.json selected
```

Use a fresh output directory. The [example](examples/author.py) compares
two initial states with identical external inputs. The cleared office issues
two notices, and the controller tests the lot. The other office issues none
and the controller releases the lot. Python selects the first behavior. SCRIBE
runs the selected inputs again and checks the observed counts before the
directory becomes visible.

| File in selected | Reuse |
| --- | --- |
| project.json | Editable project including the new run and its expectations |
| quality.py | Importable Python API for this revision |
| dist/quality.edictpack.json | Compiled world |
| dist/quality.cngpack.json and quality.cngb | OMEN narrative |
| dist/quality.animuspack.json | Agency |
| dist/quality.sigil.json | Public catalog with the marked placement |

Keep the manifest, symbols, bindings, locks and packages together when opening
a session. Each package still needs its declared dependencies. The source can
include private material even when SCRIBE filters the public catalog.

## Find the owner before writing a rule

Use `project.explain()` on live source or `quality.explain()` in a generated
module. The generated guide is a snapshot. Use `quality.author(project)` to
verify the source fingerprint and get an editable copy.

Run this block from the repository root after creating `selected` above.
It loads the generated module from that folder. Run generated Python only
from a trusted source.

```python
import sys
sys.stdout.reconfigure(encoding="utf-8")  # Also support redirected Windows output.
sys.path.insert(0, "selected")
import quality
from blackaxiom.authoring import Project, Reference

draft = quality.author(Project.read("selected/project.json"))
print(quality.explain("quality:notice"))  # event and command share an ID
print(draft.explain("graphs/quality:review/nodes/quality:issue"))
print(draft.explain("ANIMUS"))
draft.actor.believes("agent:controller", "agent.ready", False)
draft.asset.represents(Reference("art", "placement", "bench8"),
                       "quality:inspection", scope="quality:assets")
for entry in draft.explain().entries:
    if entry.warnings:
        print(entry.path, entry.warnings)
```

| What you want to express | Use | Where it lands by default |
| --- | --- | --- |
| Initial facts and permitted changes | `world.declare`, `world.permits` | EDICT |
| Initial belief, recurring need, desired state | `actor.believes`, `actor.needs`, `actor.pursues` | ANIMUS |
| Predicted effects and execution binding | `actor.plans` | ANIMUS and host bindings |
| Which evaluator and budget a stage uses | `actor.decides` | ANIMUS profile. ORACLE is optional |
| Conditional development | `story.declare`, `story.when(event).opens(graph, id=...)` | OMEN |
| Discoverable placement | `asset.represents` | SIGIL |

An actor sensing a fire may decide to flee without any story graph. Use a
graph for a development such as a subsequent investigation. A plan can
predict safety, but the world still determines whether an exit opens.
Provider selection alone never authorizes a world change.

Select by exact ID, full path, top-level section or owner. Use
`explain().to_dict()` for tooling. A path disambiguates IDs shared by multiple
declarations. The guide describes intended destinations for recognized local
sections and common direct dependencies. It does not observe execution,
resolve imported symbols or guarantee compilation. Catalog references and
links are summarized by section. Keep generated files with trusted authors.
Inspect warnings on imported source before exporting. Intent methods reject
known misplaced fields and typed declarations copied into the wrong section.
Raw source editing remains available. SCRIBE performs full validation.

## Generate and use typed commands

```powershell
.venv/Scripts/python.exe -m blackaxiom.generate fixtures/experience/project.json plant.py
```

Run the Python below from the same folder as `plant.py`, with
`BLACKAXIOM_SCRIBE` set as above. Use a fresh `verified` output path.
For your own project, substitute your source path in both places and
look up the generated identifiers in `plant.NAMES`.

```python
import plant
from blackaxiom.authoring import Project
from blackaxiom.experiment import Experiment

p = Project.read("fixtures/experience/project.json")
plant.verify(p)
office = plant.resources.office_quality.bind(p)
assert office.cleared is True
who = plant.entities.individual_controller
returned = plant.actions.quality_return(who=who)
result = (Experiment(p)
          .at(2, returned).at(9, returned)
          .at(16, plant.actions.quality_lot_ready(who=who))
          .run(20))

for report in result.reports:
    for event in report["world_events"]:
        if event["type"] == "quality:notice":
            print(plant.events.quality_notice.decode(event).who)

if result.count("quality:test") == 1:
    result.publish("verified", "run:checked", watch=["quality:test", "quality:release"])
```

These names assume the quality example. `NAMES` maps original IDs to Python
names. Keyword escapes and collision suffixes are deterministic. Generation
requires a new file. Regenerate after editing source. The fingerprint covers
the local source document. It does not certify dependency locks, installed
engine versions or saves. Calling `command.wire(id="input-1")` yields an ordinary
Host command for direct use with Session. Verify the matching source yourself
when bypassing Experiment.

## Compose with source objects

Continue with `p` from the previous block. `edit()` returns a separate
project, so this export leaves the original intact.

```python
from blackaxiom.authoring import Reference

draft = p.edit()
office = draft.entities["office:quality"]
office.attrs.cleared = False
notice = draft.world_actions["quality:notice"]
notice.precondition = office.fields.cleared.eq(True)
draft.mark(Reference("art", "placement", "bench7"), "quality:inspection",
           scope="quality:assets")
draft.export("closed-office")
```

Use `&` and `|` between parenthesized symbolic expressions. Python truth
testing raises an error. A graph node's `request(command)` appends a
request to its start effects. Use `target.add("graphs", draft.graphs[key])`
to copy one definition into another project. This copies only that declaration.
Bring the referenced vocabulary and dependencies too. SCRIBE checks the
composition on export. `write(path)` saves just the source and overwrites that
file. Unknown sections survive as ordinary source data.

## Scope

This version targets self-contained SCRIBE v1 projects. It exposes typed
entity attributes, declared action inputs and event fields, graph and node
views, and placement marks. Generated `fixed` fields take signed 64-bit integers in the declared units,
`symbol` takes a nonempty string, `list` takes a list and `map` takes a
dictionary with string keys. Container elements remain generic. Undeclared
types stay generic. The dynamic
`source` dictionaries are an escape hatch. Treat project data as trusted
when invoking external tools. Use fresh output paths for each trial.

Experiment uses the project's seed, default graph selection, performs routing
and optional setup perception. It captures scheduled external commands and
selected event counts through an absolute end tick. It keeps the original
rules, including any authored randomness. Reproduction checks those counts
only. Ordering, timing, causal equivalence, arbitrary Python callbacks, live
save conversion and inference of new rules from observations are outside
this check. Use existing SCRIBE tests for stronger authored constraints.
The simulation retains every tick report, so keep trials bounded.

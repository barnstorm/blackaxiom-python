# Finding a reusable decision mechanism

## Let the tool choose the actor and action

Follow the [source setup](README.md#build-from-a-fresh-clone) and run
these commands from the repository root. The first command emits JSON for agent
inspection. The second reruns the search and extracts a selected contrast.

```powershell
$env:BLACKAXIOM_SCRIBE = (Resolve-Path target/authoring/debug/scribe.exe).Path
$source = "fixtures/experience/project.json"
.venv/Scripts/python.exe -m blackaxiom.search $source
.venv/Scripts/python.exe -m blackaxiom.search $source --index 0 --extract reduced
```

Pick an index from the first command. The second writes `reduced/project.json`,
its compiled export, `summary.json` and the detailed evidence in `reduction.json`.
Use a fresh destination. Alternatively, keep the Python objects to avoid
rescanning.

```python
from pathlib import Path
from blackaxiom.authoring import Project
from blackaxiom.search import scan, minimize

project = Project.read("fixtures/experience/project.json")
matches = scan(project, seeds=(7, 31))
if matches:
    print(matches[0].summary())
    result = minimize(project, matches[0])
    print(result.summary())
    result.export(Path("reduced-python"))
```

For an agent, start with the change and added input. Check the context,
then inspect `summary.json` and use `result.project.explain(path)` to see
who owns a retained rule. Use `reduction.json` to check the traces and the
reason each surviving declaration was kept. A broken reference shows a
structural dependency. A refused input means the comparison could not run.
Neither demonstrates a change in the actor's preference.

The search uses external command schedules from local living runs with
default graphs and no custom host. It drops expectations and reload
instructions and tries every single command omission. It requires a
different committed action by the same actor at the same tick, with a
correlated world event. Missing decisions do not count. Both schedules'
complete committed action and event-type traces must repeat across the
requested seeds. Results rank more simultaneous switches first, then
shorter inputs, then canonical schedule text. They describe contrasts,
not probabilities, proof of novelty or a complete account of causality.

### What minimum means

The search tests subsets by increasing size, including the empty set, until
it has checked the entire first successful size. The default cap is ten
rule units. Each local named learning, perception, inference, decay, world
or stabilization rule, whole story graph and individual goal weight counts
once. Removing all story graphs disables narrative. Other declarations stay
fixed for this exact comparison. The first working subset at that size wins.

Then the reducer repeatedly tries removing individual support rows and
remaining rules until no single deletion in the listed pools works. This
second result does not guarantee a globally smallest project. It preserves
the two schedules' committed actor/action IDs, ticks and associated world
event types and ticks. Unobserved beliefs, payloads, other scenarios and
unrelated side effects can change. Keep the original project. The output
is a focused reproducer for analysis. SCRIBE rechecks its actor action
counts when exporting. For a new domain, test the proposed mechanism
separately as below.

### What the quality example revealed

With seeds 7 and 31 the search found 13 distinct pairs of input schedules.
Several pairs exposed the same behavior through different upstream events.
Two examples illustrate why a tool should explain its boundaries.

| Single added input | Choice at tick 17 | Smallest working rule subset | Subsets checked through that size |
| --- | --- | ---: | ---: |
| A second direct notice at tick 9 | Release to test | 5 of 9 | 382 |
| Suspend the office at tick 8 between two returns | Test to release | 6 of 9 | 466 |

Only one subset matched in each search through the first successful size.
Both retained the risk learning rule, the testing goal's risk weight, the
readiness perception and both end perceptions. Dropping either end rule
caused the respective action to repeat at ticks 17 through 21. The office
case also needed the review graph that requests a notice. The direct case
already supplies notices as inputs.

After support reduction, 25 and 30 counted units remained respectively,
including those rules. On a held-out check with seed 53, readiness at tick
14 and observation through tick 31, both pairs reproduced the corresponding
original actions and world events at tick 15. These checks describe this
example and its measured behavior only.

## Investigate a specific decision

The [experiment](examples/discover.py) asks why a controller sometimes tests
a lot and sometimes releases it. Then it gives a ranger the same way of
learning from evidence. The ranger already has two choices, scouting and
crossing, and a different incentive to continue. Python supplies warnings
and arrival at a ford. It never sends either choice as input.

After [setup](README.md), with the installed wheel and SCRIBE available,
choose an unused output path.

```powershell
$env:BLACKAXIOM_SCRIBE = (Resolve-Path target/authoring/debug/scribe.exe).Path
.venv/Scripts/python.exe examples/discover.py fixtures/experience/project.json discovery
```

The run writes a local evidence file and an ordinary SCRIBE project under
`discovery/patrol`. A qualified result requires both the controlled comparisons
and a separate SCRIBE run of the exported project's two acceptance scenarios.
The export remains useful without the Python discovery code.

## Read the decision before proposing an explanation

```python
from blackaxiom.authoring import Project
from blackaxiom.discovery import Study

project = Project.read("fixtures/experience/project.json")
study = Study(until=20, observe_at=15, actors=["agent:controller"], facts=["agent.risk"])
steps = project.rows("living_runs")["run:two"]["steps"]
trial = study.run(project, steps, seed=7)
candidate, = trial.discover("agent:controller")
print(candidate.explain())
print(trial.decision("agent:controller")["basis"])
```

A study creates a new living run with just the external steps. It does not
inherit the original expectations, reload schedule or custom host responses.
SCRIBE records the session and inspects beliefs at the requested tick. The
study refuses incomplete inputs and ambiguous decisions. Extraction requires
a committed intent with a world event, a nonzero scoring term, a matching
pre-decision belief and an evidence event named by a local learning rule.
The candidate contains that rule and the matching goal weight. Its actor
and intent identify the observation and are never installed as target rules.

## Test both links

Continue in the same Python session.

```python
no_learning = candidate.without(project, weight=False)
no_scoring = candidate.without(project, learning=False)
for variant in (no_learning, no_scoring):
    control = study.run(variant, steps, seed=7)
    print(control.beliefs, control.decision("agent:controller")["action"])
```

Removing the learning rule should prevent the estimate from being formed.
Removing the weight should preserve the estimate while eliminating its
contribution to the choice. The example also changes the learning rate,
swaps the recipient, and prevents an upstream authority from issuing a notice.

## Reuse the mechanism

Run `examples/discover.py` above first to produce the evidence file.

```python
from examples.discover import patrol
import json
from pathlib import Path
from blackaxiom.discovery import Candidate

data = json.loads(Path("discovery/evidence.json").read_text(encoding="utf8"))
if data["qualified"]:
    learned = Candidate(**data["candidate"])
    target = patrol()  # Fresh project with its own goal, actor and world.
    adapted = learned.install(target, goal="goal:scout",
                              event="ford:warning", rule_id="ford:lesson")
```

The target must support the same belief semantics, evidence payload and
recipient mapping. Recompile and retest every new target. The example uses
`agent.risk` and the `who` payload in both domains. Its patrol has no story
graph, and does not copy the original controller's goals or actions.

This is a targeted investigation of a learned preference. The author selects
the actor, observed facts, timing and trial inputs. The software follows the
record to find the contributing rule and weight. It does not search arbitrary
histories for novelty or prove uniqueness. The source fingerprint is for
the exact study document including the input schedule. Keep the original
project and experiment code with the evidence for reproducibility.

# BlackAxiom for Python

Run an exported world in the Python process. Python chooses the inputs, inspects
reports and handles external work. The Rust Host coordinates EDICT, ANIMUS and
OMEN. The wheel embeds these providers and needs no game engine or server.

| What you have | Where to start | What you get |
| --- | --- | --- |
| A compiled export | [Run a session](#run-a-session) | Tick reports, queries and restorable checkpoints |
| A SCRIBE `project.json` | [Author in Python](AUTHORING.md) | Typed commands, editable declarations and verified exports |
| An interesting decision | [Discover a behavior](DISCOVERY.md) | Contrasting runs, supporting rules and evidence for reuse |
| A running integration | [Session reference](SESSION.md) | Methods grouped by task, including retries and external execution |

## Install a published wheel

Download the Windows x64 `.whl` and matching `quality-*.zip` from [GitHub Releases](https://github.com/barnstorm/blackaxiom-python/releases).
Place both files in a fresh directory. In PowerShell there, use uv and
CPython 3.11 to run the compiled example without building any engines.

```powershell
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe (Get-Item ./blackaxiom-*.whl).FullName
.venv/Scripts/python.exe -c "import blackaxiom as ba; print(ba.__version__, ba.FEATURES)"
Expand-Archive -LiteralPath (Get-Item ./quality-*.zip).FullName -DestinationPath quality
.venv/Scripts/python.exe quality/quality.py quality
```

The two runs should print these counts after saving and restoring.

```text
run:two {'notice': 2, 'test': 1, 'release': 0}
run:refused {'notice': 1, 'test': 0, 'release': 1}
```

Both runs use the same rules. Suspending the office prevents a second notice,
so the controller releases the lot. [See the two scenarios](examples/quality.py).

Use the docs at the tag matching the installed version. The examples here
target **0.8.0**. If that wheel is unavailable, build this checkout below.
Running an existing export needs only the wheel. Compiling source also
requires the matching SCRIBE executable.

## Build from a fresh clone

To run the bundled examples, start in an empty parent directory with Git,
Rust, the Windows MSVC toolchain, uv and CPython 3.11 available.

```powershell
git clone https://github.com/barnstorm/blackaxiom-python.git
cd blackaxiom-python
python bootstrap.py
python verify.py --out dist/verified
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe (Get-Item dist/verified/blackaxiom-*.whl).FullName
$env:BLACKAXIOM_SCRIBE = (Resolve-Path target/authoring/debug/scribe.exe).Path
.venv/Scripts/python.exe examples/quality.py
```

`bootstrap.py` checks out seven sibling repositories at the commits in
[revisions.json](revisions.json). It stops if an existing checkout differs.
`verify.py` builds SCRIBE and the wheel, exports the quality fixture, then
runs tests and examples in an isolated environment. `--out` keeps the tested
wheel. Use a fresh output directory so the install selects only that build.

## Run a session

Run this from the repository root with `.venv/Scripts/python.exe` after
verification. If you unpacked the release example instead, change the
export path to `"quality/dist"` here and in the replay example. For your own project use its `dist` directory and the value of
`project.world_id` from its source. The commands and actor names below
belong to the quality fixture.

```python
from blackaxiom import Session

export = "target/experience/dist"
with Session.open(export, "quality", seed=7) as sim:
    sim.set_action_route("performs")
    sim.perceive_setup()
    sim.submit_at(2, {
        "id": "return-1", "type": "quality:return",
        "params": {"who": "individual:controller"},
    })
    for report in sim.advance_to(7):
        for event in report["world_events"]:
            print(event["type"])
    block = sim.save().require_complete()

with Session.load(export, "quality", block) as resumed:
    print(resumed.tick(), resumed.state_hashes())
```

## Working with a live world

Use the [Session reference](SESSION.md) to choose a method and the
[typed signatures](python/blackaxiom/__init__.pyi) for exact arguments.
The wheel targets the CPython 3.11 stable ABI. In the full development
workspace, `bazel test //checks:python_bindings` runs the verifier.

## Host controls and replay

To check reproducibility, capture a run and replay it against the same export.
This example uses the fixture from the previous section.

```python
from blackaxiom import Session

path, world = "target/experience/dist", "quality"
with Session.open(path, world, 7) as sim:
    sim.set_limits({**sim.limits(), "max_due_commands": 128})
    sim.start_recording()
    sim.step()
    recording = sim.export_recording()  # export before stopping
    sim.stop_recording()

report = Session.replay_recording(path, world, recording)
assert report["identical"], report["divergence"]
```

`Session.compare_recordings(a, b)` compares two runs without opening a world.
Check the returned `identical` flag even when the call succeeds. Direct provider
calls (`hand_off`, `submit_agency`, `start_activity`, `acquire_reservation` and
`release_reservation`) are outside Host's recorded input stream. Make those
changes before starting a recording if replay needs them in the initial save.

## Upgrading from 0.6

Version 0.7 adds 39 Host methods. See [Session](SESSION.md) for profiles,
clock ownership, queue limits, reservations, handoffs and cohort changes.
Python callbacks and external provider timeouts remain unavailable.
The optional ORACLE provider stays separate.

Generated source now types and checks `fixed` as a signed 64-bit integer,
`symbol` as a nonempty string, `list` as `list[Any]` and `map` as
`dict[str, Any]`. Regenerate existing modules for updated annotations.
Previously unchecked values with incompatible types will now fail validation.

## Releasing with the SDK

A wheel is released as part of an SDK release, never by itself.

### On GitHub

The Release workflow runs every night and from the Actions tab. No repository
writes to another, so it takes three turns:

1. Here, when an engine's `main` or this package has changed: move the pins,
   raise the version if it was already released, then build and test the wheel.
   If everything passes, commit the pins to `main`.
2. In the SDK: name that commit in the manifest, run the SDK and Godot checks,
   and commit the manifest to `main`.
3. Here again: draft a GitHub release with the wheel from step 1 and notes
   listing the commits. If an unpublished draft of this version exists, it moves
   to the new build. Notes you have edited stay, with the newer commits listed
   below them.

**Read the draft, edit its notes and publish it.** Nothing is public before
that. A failure opens an issue that says what broke, and the next good run
closes it. Raise the minor version yourself when you add to the API. Start the
workflow with "rehearse" ticked to test it without changing anything. GitHub
stops scheduled runs after 60 days without a commit. Start one by hand to resume.

### By hand

`release.py` does each step and pushes, tags and publishes nothing.

1. Land the engines. In the SDK, generate the candidate manifest.
2. `python release.py pins --sdk ../blackaxiom-sdk` rewrites `revisions.json`
   from it. Commit that here, then generate the manifest again so that it names
   the new Python commit.
3. `python release.py build --sdk ../blackaxiom-sdk --out dist/release` clones
   the pinned commits into a temporary workspace, runs the verifier there and
   keeps the wheel that passed with its digest in `release.json`. In the
   development workspace this is `bazel test //checks:python_release`. Copy
   `python/` from its test outputs to `dist/release`, because the next run
   replaces it.
4. Commit the SDK. `python release.py seal --sdk ../blackaxiom-sdk --out dist/release`
   checks that nothing has moved since the test and records the SDK commit.

The build fails when the engines offer something this package neither covers nor
lists. [capabilities.json](capabilities.json) holds the list, and the notes at
the top of [capabilities.py](capabilities.py) explain its groups. An `unbound`
entry with `"blocks": true` stops a release until it is bound.

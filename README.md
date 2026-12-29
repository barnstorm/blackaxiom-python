# BlackAxiom for Python

Run an exported world in the Python process. Python chooses the inputs, inspects
reports and handles external work. The Rust Host coordinates EDICT, ANIMUS and
OMEN. The wheel embeds these providers and needs no game engine or server.

[Behavior discovery](DISCOVERY.md) traces a choice to its evidence, tests
alternative explanations and transfers a learned preference into another project.

## Build from a fresh clone

Use a new workspace with Git, Rust, a native linker, uv and CPython 3.11
installed. The Windows build uses the MSVC toolchain.

```powershell
git clone https://github.com/barnstorm/blackaxiom-python.git
cd blackaxiom-python
python bootstrap.py
python verify.py
```

`bootstrap.py` checks out the tested revisions of seven companion repositories,
listed in `revisions.json`, as siblings of this directory. Existing checkouts
stay untouched. Cargo uses these local paths. ORACLE remains disabled in the
wheel. SCRIBE compiles the test projects in `fixtures/`, which are copies of the
SDK's examples. The verifier builds SCRIBE and the
release wheel, installs the wheel in a temporary environment and runs the
examples and the test suite.

## Try it

After verification, run the following in PowerShell from this directory.

```powershell
uv venv --python 3.11 .venv
uvx --from maturin==1.12.6 maturin build --release --locked -j 2 --interpreter .venv/Scripts/python.exe --out dist
uv pip install --python .venv/Scripts/python.exe dist/blackaxiom-0.7.0-cp311-abi3-win_amd64.whl
.venv/Scripts/python.exe examples/quality.py
```

The verifier compiles `fixtures/experience` into `target/experience`.
Pass another exported project directory with the same scenarios as an
argument to override it. Two returns normally lead to two notices and
a test. Suspend the office just after reloading and it cannot issue the second
notice. The controller releases the lot instead. Both runs use the same export.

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

## Using the API

See the [typed signatures](python/blackaxiom/__init__.pyi). Use the export
directory containing the manifest. See [authoring](AUTHORING.md) to generate
project-specific Python classes and turn a simulation into a reusable project.
ORACLE is outside this build. Check `blackaxiom.FEATURES` for the linked parts.

* Use one caller per session. Each session owns one Rust thread. Calls are
  synchronous and release the GIL during native work. Independent sessions can
  run concurrently. Use a context manager or call `close()` to join the worker.
* Batch with `advance_to(tick)` to avoid one Python call per tick. It returns
  all reports, so use bounded intervals. A failed advance can already have
  committed earlier ticks. Inspect `BlackAxiomError.operation`, `.code` and
  `.details` (including partial reports and the failed tick) before retrying.
* Records are detached dictionaries. Values include strings, signed 64-bit
  integers, booleans, lists, string-keyed dictionaries, `None` and the distinct
  `blackaxiom.UNKNOWN` singleton. Test unknowns with `is`. Tuples become lists.
  Floats and cyclic inputs are rejected. Keep checkpoint values intact across
  restore. Plain JSON has no representation for the unknown singleton.
* The caller has host authority. For scoped reads pass an explicit trusted
  observer to `query` or `events`. Omitting it selects the host view.
* For external execution, claim an actor, read `host_intents()` and carry
  the intent's executor and epoch through progress and outcome reports.
  Reconcile outstanding work on load before repeating outside effects.
  `require_complete()` rejects saves with unsaved components. The restore
  path disables silent restart. Read `load_info` for Host diagnostics.
* To open a save in a changed export, pass the archived packages that changed
  to `Session.load_migrated`, for example `{"previous_world": old_world}`. The
  SDK's host integration guide lists the changes the Host accepts. Check
  `load_info["mismatched"]` and keep the original save until the new one loads.
* `host_requests()` lists what a story is waiting for the game to do. Answer
  with `report_outcome`. `narrative_requests()` also lists the requests the
  Host routes to the world. `narrative_input` sends an OMEN command directly,
  such as `core:instantiate_graph`.

In the full BlackAxiom development workspace, `bazel test //checks:python_bindings`
invokes the same verifier. The initial test platform is Windows x64 with CPython 3.11. The
wheel targets the CPython 3.11 stable ABI.

## Host controls and replay

Use `Session.open_with_profile(path, world, profile, seed=0, graphs=...)` to
select a NEXUS profile. Pass a dictionary such as one returned by `profile()`.
Read `slots()` and `clock_owner()` before taking over the clock. After
`set_clock_owner("driver")`, step with `step_tick_as("driver", sim.tick() + 1)`.

```python
with Session.open(path, world, 7) as sim:
    sim.set_limits({**sim.limits(), "max_due_commands": 128})
    sim.start_recording()
    sim.step()
    recording = sim.export_recording()  # export before stopping
    sim.stop_recording()

report = Session.replay_recording(path, world, recording)
if not report["identical"]:
    print(report["divergence"])
```

`Session.compare_recordings(a, b)` compares two runs without opening a world.
Check the returned `identical` flag even when the call succeeds. Direct provider
calls (`hand_off`, `submit_agency`, `start_activity`, `acquire_reservation` and
`release_reservation`) are outside Host's recorded input stream. Make those
changes before starting a recording if replay needs them in the initial save.

* Inspect `due_commands()`, `coordinator_limits()` and `suspended_parts()`.
  Suspend or resume `"agency"` or `"narrative"` with `suspend_part` and
  `resume_part`.
* `open_intents(prefix)` filters by action name. Use `execution_checkpoint(actor)`
  before `hand_off(request)`. Pass NEXUS intent, handoff and reservation
  dictionaries intact, including the lease epoch on release. Check the
  returned receipt for the provider's decision.
* `start_activity(activity)` reads an ANIMUS activity record with
  `activity_id`, `definition_id` and `subject_id`. `set_promotion_rules(rules)`
  accepts declarative rules. `clear_promotion_callback()` clears these too.
  `representation_changes()` lists pending cohort contractions and expansions.
* This wheel has no Python callback registration or external provider timeouts.
  Raw Rust engine handles and the optional ORACLE provider stay separate.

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
   listing the commits.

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

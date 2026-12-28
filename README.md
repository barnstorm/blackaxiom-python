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

`bootstrap.py` checks out the tested revisions of eight companion repositories
as siblings of this directory. Existing checkouts stay untouched. Cargo uses
these local paths. ORACLE remains disabled in the wheel. SCRIBE and the SDK
provide the compiler and test fixtures. The verifier builds SCRIBE and the
release wheel, installs the wheel in a temporary environment and runs the
examples and the test suite.

## Try it

After verification, run the following in PowerShell from this directory.

```powershell
uv venv --python 3.11 .venv
uvx --from maturin==1.12.6 maturin build --release --locked -j 2 --interpreter .venv/Scripts/python.exe --out dist
uv pip install --python .venv/Scripts/python.exe dist/blackaxiom-0.5.0-cp311-abi3-win_amd64.whl
.venv/Scripts/python.exe examples/quality.py
```

The verifier compiles the SDK's `examples/experience` into `target/experience`.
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

In the full BlackAxiom development workspace, `bazel test //checks:python_bindings`
invokes the same verifier. The initial test platform is Windows x64 with CPython 3.11. The
wheel targets the CPython 3.11 stable ABI.

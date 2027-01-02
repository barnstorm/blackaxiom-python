# Python Session reference

A `Session` owns a running world. Use the [quick start](README.md#run-a-session)
for setup and the [type stubs](python/blackaxiom/__init__.pyi) for exact
signatures, defaults and return types. This guide covers the embedded 0.8.0
providers. Check `blackaxiom.FEATURES` and `blackaxiom.__version__` at runtime.

| Goal | Use | Keep |
| --- | --- | --- |
| Resume a game | `save().require_complete()` and `Session.load` | The complete checkpoint and matching export |
| Diagnose a different outcome | `start_recording` and `export_recording` | The start state and inputs captured in the recording |
| Reuse behavior in another world | [Author](AUTHORING.md) or [discover](DISCOVERY.md) | Source declarations, dependencies and acceptance examples |

## Open and inspect

Pass the export directory containing the manifest to `Session.open`.
The world argument is the authored world ID. The seed controls the run.
Use `Session.open_with_profile` with a NEXUS profile dictionary for an
explicit composition. Inspect `profile()` and `slots()` on the running session.

Use `with` or call `close()` to join the session's Rust worker. Check `closed`
before reusing a handle. Use one caller per session. Native work releases
the GIL while the caller waits. Independent sessions can run concurrently.

| Question | Read |
| --- | --- |
| What names and action mappings does this export define? | `describe()`, `symbols()`, `action_bindings()` |
| Who owns a part or an actor? | `ownership()`, `actors()` |
| Where is the world in simulated time? | `tick()`, `world_frontier()` |
| Did content or state change? | `export_hash()` identifies the export. Compare `world_hash()` or `state_hashes()` for state. |
| What is waiting? | `due_commands()`, `actor_backlog()`, `telemetry()` |

`query(target, query)` and `events(after=0, limit=256, target="world")`
default to privileged host reads. Pass a trusted `observer=` record for
player or client views. Pass a journal cursor as `after`. Tick numbers use a separate sequence.

Results are detached. Records use string keys. Values include strings,
signed 64-bit integers, booleans, lists, dictionaries, `None` and
`blackaxiom.UNKNOWN`. Compare unknowns by identity. Plain JSON cannot
represent the singleton. Tuples become lists. Floats and cyclic inputs
are rejected.

## Submit, step and recover

1. On a fresh session, use `set_action_route("performs")` to apply declared
   world action mappings or `"actor"` to route the actor's action symbol.
   Call `perceive_setup()` before advancing if actors should observe setup.
   A restored session already has its saved cursor.
2. Use `submit(command)` for a Host command or `submit_at(tick, command)`
   to schedule it. Keep a stable ID and identical payload for a retry.
   A scheduling receipt alone cannot tell you whether an action succeeded.
3. Use `step()` for one tick or `advance_to(target)` for an absolute end
   tick. The latter returns every report, so bound the interval. Inspect
   `report["world_events"]` to see what actually happened.

The following example runs against the [quality fixture](README.md#build-from-a-fresh-clone).
It verifies that retrying a scheduled input leaves one pending command.

```python
from blackaxiom import Session

command = {"id": "return-1", "type": "quality:return",
           "params": {"who": "individual:controller"}}
with Session.open("target/experience/dist", "quality", 7) as sim:
    sim.set_action_route("performs")
    sim.perceive_setup()
    receipt = sim.submit_at(2, command)
    assert receipt == sim.submit_at(2, command)
    assert len(sim.due_commands()) == 1
    reports = sim.advance_to(7)
    assert any(event["type"] == "quality:notice"
               for row in reports for event in row["world_events"])
```

When Host raises `BlackAxiomError`, inspect `operation`, `code` and `details`.
A failed batch can leave earlier ticks committed. For a step failure in
`advance_to`, inspect `details["failed_tick"]`, `details["reports"]` and
the current tick before retrying. Reconcile external effects separately.

## Control the clock and workload

| Task | Calls and behavior |
| --- | --- |
| Delegate time | Read `clock_owner()`, then `set_clock_owner("driver")`. Advance with `step_tick_as("driver", sim.tick() + 1)`. |
| Change cadence | Read `schedules()`. For `"agency"` or `"narrative"`, use `set_schedule(part, every_n_ticks, offset=0)`. An interval of one runs every tick. |
| Run early | `set_wake_policy(part, event_types)` requests a run on the tick after a matching world event. Inspect `wake_policy()` or use `wake(part, reason)` once. |
| Pause a part | `suspend_part(part)`, `suspended_parts()`, `resume_part(part)` |
| Bound queues | Edit a copy of `limits()` and pass the full record to `set_limits`. Use `coordinator_limits()`, `set_coordinator_limits(max_in_flight, max_queue_depth)` and `set_agency_queue_depth(max_queue_depth)` for the other queues. |
| Bound history | Inspect `retention_policy()`. `set_retention_policy(changes)` updates supplied fields only. `None` restores a field's default. |

## Handle external work

For an actor the application will execute, `claim(actor, executor)` returns
a lease. Read `host_intents()` for pending work. Keep the intent ID,
executor and epoch together. To hand a performed action to the world,
call `sim.submit({"intent": intent["id"], "executor": intent["executor"], "epoch": intent["epoch"]})`.

After loading a checkpoint, match each `host_intent_receipts()` entry's
`operation_id` to the `id` in `host_intents()` before dispatching work.
This read-only list covers world submissions still awaiting an executor report.

| Receipt for the held intent | Executor action |
| --- | --- |
| Absent | Check the physical executor's saved progress and reconcile any external effects before continuing. |
| `queued`, `accepted`, `running` or `reconciling` | Wait for a final answer. Inspect later tick reports under `host_receipts`. Do not resubmit or repeat the action. |
| `completed`, `failed`, `rejected`, `cancelled` or `expired` | Report the actual outcome once under the current lease. The intent and its receipt leave these lists on a successful report. |

- `report_progress_as(id, executor, epoch, progress)` takes 0–1000 for held
  intents or confirmed units for persistent activities.
- `report_outcome(id, ok, code, executor=..., epoch=..., measures=...)`
  completes work. Supply executor and epoch together. A stale epoch is refused.
- `release(actor)` gives up an actor lease. `release_execution_authority(operation, actor)`
  revokes an existing operation grant. These are different permissions.
- `host_requests()` lists story work for the host. Answer it with
  `report_outcome(id, ok, code)`. `narrative_requests()` includes work routed
  to the world. `narrative_input(operation_id, input_type, payload)` sends
  an OMEN command such as `core:instantiate_graph`.

### Agency and representation

| Task | Methods |
| --- | --- |
| Inspect a choice | `open_intents(action_prefix)`, `explain(intent_id)`, `decision_providers()` and `decisions()`. `clear_decision_point()` removes an installed decision point. |
| Adjust observation | `set_observation_demand(actor, demand)` and `wanted_event_types()` |
| Promote actors | `set_promotion_rules(rules)`, `promotions()` and `clear_promotion_callback()`. Clearing removes declarative rules too. |
| Transfer execution | Obtain `execution_checkpoint(actor)` before `hand_off(request)`. Preserve the NEXUS checkpoint version and lease information. |
| Start work | `start_activity(activity)` takes an ANIMUS record with `activity_id`, `definition_id` and `subject_id`. `submit_agency(intent)` submits a NEXUS intent directly. |
| Reserve resources | `acquire_reservation(request)` and `release_reservation(reservation_id, lease_epoch)`. Inspect the returned receipt. |
| Group or separate subjects | `contract_cohort(request)` and `expand_cohort(request)`. Inspect `representation_changes()` for transitions awaiting the world. |

Python callback registration and external provider timeouts are unavailable
in 0.8.0. See the [capability inventory](capabilities.json) for the precise gaps.

## Restore and replay

Use `save().require_complete()` to reject saves with unsaved components.
`Session.load` requires the matching export and disables silent restarts.
Keep the original save and archived packages when changing an export.
For a compatible migration, use `Session.load_migrated(path, world, checkpoint, migration)`.
For example, when the world package changed, pass `{"previous_world": old_world}`
with the archived package data. Inspect `load_info["mismatched"]` on the
restored session. See the [migration tests](tests/test_host.py) for examples.

Start with `start_recording()`, check `is_recording()`, then call
`export_recording()` **before** `stop_recording()`. Use
`Session.replay_recording` to rerun against an export or
`Session.compare_recordings` to compare two existing recordings. Inspect
`identical` and `divergence` in the result. [Runnable replay example](README.md#host-controls-and-replay).

Direct calls to `hand_off`, `start_activity`, `submit_agency`,
`acquire_reservation` and `release_reservation` bypass the recorded input
stream. If a recording needs their effects in its starting state, make
those calls before starting it. Replay can diverge if they occur mid-run.

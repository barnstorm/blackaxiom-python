//! In-process Python adapter. Host owns the simulation and all protocol decisions.
mod values;
mod worker;

use nexus::{NexusError, Observer, Value};
use pyo3::{
    exceptions::{PyException, PyRuntimeError, PyTypeError, PyValueError},
    prelude::*,
    types::PyBool,
};
use std::path::PathBuf;
use values::{input, output, Object};
use worker::Worker;

pyo3::create_exception!(blackaxiom, BlackAxiomError, PyException);

fn error(py: Python<'_>, op: &str, e: NexusError) -> PyErr {
    let err = BlackAxiomError::new_err(format!("{}: {}: {}", op, e.code.as_str(), e.message));
    let attach = || -> PyResult<()> {
        let exc = err.value(py);
        exc.setattr("operation", op)?;
        exc.setattr("code", e.code.as_str())?;
        exc.setattr("details", output(py, &e.details)?)
    };
    match attach() {
        Ok(()) => err,
        Err(other) => other,
    }
}

fn number<T>(arg: &Bound<'_, PyAny>) -> PyResult<T>
where
    T: for<'a, 'py> FromPyObject<'a, 'py, Error = PyErr>,
{
    if arg.is_instance_of::<PyBool>() {
        return Err(PyTypeError::new_err("expected an integer, not bool"));
    }
    arg.extract()
}

// Host records these sizes in signed NEXUS integers. Reject values that
// would wrap when a recording or a limits report is written.
fn size(arg: &Bound<'_, PyAny>) -> PyResult<usize> {
    usize::try_from(number::<i64>(arg)?)
        .map_err(|_| PyValueError::new_err("expected a nonnegative size"))
}

fn directory(path: PathBuf) -> PyResult<String> {
    path.into_os_string()
        .into_string()
        .map_err(|_| PyValueError::new_err("expected a Unicode export path"))
}

#[pyclass(module = "blackaxiom")]
struct Session {
    worker: Option<Worker>,
    #[pyo3(get)]
    load_info: Object,
}

impl Session {
    fn worker(&self) -> PyResult<&Worker> {
        self.worker
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("session is closed"))
    }

    fn run(
        &mut self,
        py: Python<'_>,
        name: &'static str,
        job: impl FnOnce(&mut host::Session) -> nexus::Result<Value> + Send + 'static,
    ) -> PyResult<Object> {
        let result = self.worker()?.call(py, name, job)?;
        output(py, &result)
    }
}

#[pymethods]
impl Session {
    /// Open an exported world with the embedded providers.
    #[staticmethod]
    #[pyo3(signature=(path,world,seed=0,*,graphs=None))]
    fn open(
        py: Python<'_>,
        path: PathBuf,
        world: String,
        #[pyo3(from_py_with=number)] seed: u64,
        graphs: Option<Vec<String>>,
    ) -> PyResult<Self> {
        let dir = directory(path)?;
        let (worker, _) = Worker::start(py, "open", move || {
            host::Session::open(&dir, &world, seed, None, &graphs.unwrap_or_default())
                .map(|s| (s, Value::Null))
        })?;
        Ok(Self {
            worker: Some(worker),
            load_info: py.None(),
        })
    }

    #[staticmethod]
    #[pyo3(signature=(path,world,profile,seed=0,*,graphs=None))]
    fn open_with_profile(
        py: Python<'_>,
        path: PathBuf,
        world: String,
        profile: &Bound<'_, PyAny>,
        #[pyo3(from_py_with=number)] seed: u64,
        graphs: Option<Vec<String>>,
    ) -> PyResult<Self> {
        let dir = directory(path)?;
        let profile = input(profile)?;
        let (worker, _) = Worker::start(py, "open_with_profile", move || {
            host::Session::open_with_profile(
                &dir,
                &world,
                seed,
                None,
                &graphs.unwrap_or_default(),
                nexus::Profile::from_value(&profile)?,
            )
            .map(|s| (s, Value::Null))
        })?;
        Ok(Self {
            worker: Some(worker),
            load_info: py.None(),
        })
    }

    #[staticmethod]
    fn replay_recording(
        py: Python<'_>,
        path: PathBuf,
        world: String,
        recording: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let dir = directory(path)?;
        let recording = input(recording)?;
        let result = py
            .detach(move || host::Session::replay_recording(&dir, &world, &recording, None))
            .map_err(|e| error(py, "replay_recording", e))?;
        output(py, &result)
    }

    #[staticmethod]
    fn compare_recordings(
        py: Python<'_>,
        a: &Bound<'_, PyAny>,
        b: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let (a, b) = (input(a)?, input(b)?);
        let result = py
            .detach(move || host::Session::compare_recordings(&a, &b))
            .map_err(|e| error(py, "compare_recordings", e))?;
        output(py, &result)
    }

    fn slots(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "slots", move |s| Ok(s.slots()))
    }

    fn due_commands(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "due_commands", move |s| Ok(s.due_commands()))
    }

    fn decisions(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "decisions", move |s| Ok(s.decisions()))
    }

    fn decision_providers(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(
            py,
            "decision_providers",
            move |s| Ok(s.decision_providers()),
        )
    }

    fn promotions(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "promotions", move |s| Ok(s.promotions()))
    }

    fn representation_changes(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "representation_changes", move |s| {
            Ok(s.representation_changes())
        })
    }

    fn world_hash(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "world_hash", move |s| Ok(s.world_hash().into()))
    }

    fn export_hash(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "export_hash", move |s| Ok(s.export_hash().into()))
    }

    fn is_recording(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "is_recording", move |s| Ok(s.is_recording().into()))
    }

    fn suspended_parts(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "suspended_parts", move |s| {
            Ok(Value::List(
                s.suspended_parts().into_iter().map(Value::from).collect(),
            ))
        })
    }

    fn wanted_event_types(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "wanted_event_types", move |s| {
            Ok(Value::List(
                s.wanted_event_types()
                    .into_iter()
                    .map(Value::from)
                    .collect(),
            ))
        })
    }

    fn profile(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "profile", move |s| Ok(s.profile().to_value()))
    }

    fn limits(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "limits", move |s| Ok(s.limits().to_value()))
    }

    fn world_frontier(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "world_frontier", move |s| {
            Ok(s.world_frontier()?.to_value())
        })
    }

    fn set_limits(&mut self, py: Python<'_>, limits: &Bound<'_, PyAny>) -> PyResult<Object> {
        let limits = input(limits)?;
        self.run(py, "set_limits", move |s| {
            s.set_limits(host::SessionLimits::from_value(&limits)?)
        })
    }

    fn coordinator_limits(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "coordinator_limits", move |s| {
            let c = s.coordinator_limits();
            Ok(Value::map([
                ("max_in_flight", (c.max_in_flight as i64).into()),
                ("max_queue_depth", (c.max_queue_depth as i64).into()),
            ]))
        })
    }

    fn set_coordinator_limits(
        &mut self,
        py: Python<'_>,
        #[pyo3(from_py_with=size)] max_in_flight: usize,
        #[pyo3(from_py_with=size)] max_queue_depth: usize,
    ) -> PyResult<Object> {
        self.run(py, "set_coordinator_limits", move |s| {
            s.set_coordinator_limits(max_in_flight, max_queue_depth)
        })
    }

    fn set_agency_queue_depth(
        &mut self,
        py: Python<'_>,
        #[pyo3(from_py_with=size)] max_queue_depth: usize,
    ) -> PyResult<Object> {
        self.run(py, "set_agency_queue_depth", move |s| {
            s.set_agency_queue_depth(max_queue_depth)
        })
    }

    fn clock_owner(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "clock_owner", move |s| {
            Ok(s.clock_owner().map_or(Value::Null, Value::from))
        })
    }

    fn set_clock_owner(&mut self, py: Python<'_>, owner: String) -> PyResult<Object> {
        self.run(py, "set_clock_owner", move |s| s.set_clock_owner(&owner))
    }

    #[pyo3(signature=(caller,target,budget=1000))]
    fn step_tick_as(
        &mut self,
        py: Python<'_>,
        caller: String,
        #[pyo3(from_py_with=number)] target: i64,
        #[pyo3(from_py_with=number)] budget: usize,
    ) -> PyResult<Object> {
        self.run(py, "step_tick_as", move |s| {
            s.step_tick_as(&caller, target, budget)
        })
    }

    fn suspend_part(&mut self, py: Python<'_>, part: String) -> PyResult<Object> {
        self.run(py, "suspend_part", move |s| s.suspend_part(&part))
    }

    fn resume_part(&mut self, py: Python<'_>, part: String) -> PyResult<Object> {
        self.run(py, "resume_part", move |s| s.resume_part(&part))
    }

    fn clear_decision_point(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "clear_decision_point", move |s| {
            s.clear_decision_point()
        })
    }

    fn clear_promotion_callback(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "clear_promotion_callback", move |s| {
            s.clear_promotion_callback()
        })
    }

    fn set_promotion_rules(
        &mut self,
        py: Python<'_>,
        rules: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let rules = input(rules)?;
        self.run(py, "set_promotion_rules", move |s| {
            s.set_promotion_rules(rules.as_list().ok_or_else(|| {
                NexusError::new(
                    nexus::ErrorCode::InvalidSchema,
                    "expected a list of promotion rules",
                )
            })?)
        })
    }

    fn set_observation_demand(
        &mut self,
        py: Python<'_>,
        actor: String,
        #[pyo3(from_py_with=number)] demand: i64,
    ) -> PyResult<Object> {
        self.run(py, "set_observation_demand", move |s| {
            s.set_observation_demand(&actor, demand)
                .map(|()| Value::Null)
        })
    }

    fn execution_checkpoint(&mut self, py: Python<'_>, actor: String) -> PyResult<Object> {
        self.run(py, "execution_checkpoint", move |s| {
            s.execution_checkpoint(&actor)
        })
    }

    #[pyo3(signature=(operation,actor=None))]
    fn release_execution_authority(
        &mut self,
        py: Python<'_>,
        operation: String,
        actor: Option<String>,
    ) -> PyResult<Object> {
        self.run(py, "release_execution_authority", move |s| {
            s.release_execution_authority(&operation, actor.as_deref())
        })
    }

    fn hand_off(&mut self, py: Python<'_>, request: &Bound<'_, PyAny>) -> PyResult<Object> {
        let request = input(request)?;
        self.run(py, "hand_off", move |s| {
            s.hand_off(nexus::HandoffRequest::from_value(&request)?)
        })
    }

    fn submit_agency(&mut self, py: Python<'_>, intent: &Bound<'_, PyAny>) -> PyResult<Object> {
        let intent = input(intent)?;
        self.run(py, "submit_agency", move |s| {
            s.submit_agency(&nexus::Intent::from_value(&intent)?)
        })
    }

    fn start_activity(&mut self, py: Python<'_>, activity: &Bound<'_, PyAny>) -> PyResult<Object> {
        let activity = input(activity)?;
        self.run(py, "start_activity", move |s| {
            s.start_activity(
                animus::ActivityInstance::from_value(&activity).ok_or_else(|| {
                    NexusError::new(
                        nexus::ErrorCode::InvalidSchema,
                        "expected activity_id, definition_id and subject_id",
                    )
                })?,
            )
            .map(Value::from)
        })
    }

    fn acquire_reservation(
        &mut self,
        py: Python<'_>,
        request: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let request = input(request)?;
        self.run(py, "acquire_reservation", move |s| {
            s.acquire_reservation(nexus::Reservation::from_value(&request)?)
        })
    }

    fn release_reservation(
        &mut self,
        py: Python<'_>,
        reservation_id: String,
        #[pyo3(from_py_with=number)] lease_epoch: u64,
    ) -> PyResult<Object> {
        self.run(py, "release_reservation", move |s| {
            s.release_reservation(&reservation_id, lease_epoch)
        })
    }

    fn open_intents(&mut self, py: Python<'_>, action_prefix: String) -> PyResult<Object> {
        self.run(py, "open_intents", move |s| s.open_intents(&action_prefix))
    }

    fn expand_cohort(&mut self, py: Python<'_>, request: &Bound<'_, PyAny>) -> PyResult<Object> {
        let request = input(request)?;
        self.run(py, "expand_cohort", move |s| s.expand_cohort(&request))
    }

    fn contract_cohort(&mut self, py: Python<'_>, request: &Bound<'_, PyAny>) -> PyResult<Object> {
        let request = input(request)?;
        self.run(py, "contract_cohort", move |s| s.contract_cohort(&request))
    }

    /// Restore an embedded session without silently restarting unsaved providers.
    #[staticmethod]
    fn load(
        py: Python<'_>,
        path: PathBuf,
        world: String,
        checkpoint: &Bound<'_, PyAny>,
    ) -> PyResult<Self> {
        let dir = directory(path)?;
        let block = input(checkpoint)?;
        let (worker, info) = Worker::start(py, "load", move || {
            host::Session::load(&dir, &world, &block, None, false)
        })?;
        Ok(Self {
            worker: Some(worker),
            load_info: output(py, &info)?,
        })
    }

    /// Restore into a changed export, given the archived packages it replaces.
    #[staticmethod]
    fn load_migrated(
        py: Python<'_>,
        path: PathBuf,
        world: String,
        checkpoint: &Bound<'_, PyAny>,
        migration: &Bound<'_, PyAny>,
    ) -> PyResult<Self> {
        let dir = directory(path)?;
        let block = input(checkpoint)?;
        let evidence = input(migration)?;
        let (worker, info) = Worker::start(py, "load_migrated", move || {
            host::Session::load_migrated(&dir, &world, &block, None, false, &evidence)
        })?;
        Ok(Self {
            worker: Some(worker),
            load_info: output(py, &info)?,
        })
    }

    fn close(&mut self, py: Python<'_>) {
        let worker = self.worker.take();
        py.detach(move || drop(worker));
    }
    #[getter]
    fn closed(&self) -> bool {
        self.worker.as_ref().is_none_or(Worker::closed)
    }
    fn __enter__(slf: PyRef<'_, Self>) -> PyResult<PyRef<'_, Self>> {
        slf.worker()?;
        Ok(slf)
    }
    fn __exit__(
        &mut self,
        py: Python<'_>,
        _ty: &Bound<'_, PyAny>,
        _exc: &Bound<'_, PyAny>,
        _tb: &Bound<'_, PyAny>,
    ) {
        self.close(py);
    }

    fn save(&mut self, py: Python<'_>) -> PyResult<Object> {
        let block = self.run(py, "save", |s| s.save())?;
        Ok(py
            .import("blackaxiom")?
            .getattr("Checkpoint")?
            .call1((block,))?
            .unbind())
    }
    fn perceive_setup(&mut self, py: Python<'_>) -> PyResult<()> {
        self.worker()?.call(py, "perceive_setup", |s| {
            s.perceive_setup().map(|_| Value::Null)
        })?;
        Ok(())
    }
    fn tick(&mut self, py: Python<'_>) -> PyResult<i64> {
        self.worker()?
            .call(py, "tick", |s| Ok(Value::Int(s.tick())))?
            .as_int()
            .ok_or_else(|| PyRuntimeError::new_err("invalid clock value"))
    }
    #[pyo3(signature=(budget=1000))]
    fn step(
        &mut self,
        py: Python<'_>,
        #[pyo3(from_py_with=number)] budget: usize,
    ) -> PyResult<Object> {
        self.run(py, "step", move |s| {
            let target = s.tick().checked_add(1).ok_or_else(|| {
                NexusError::new(nexus::ErrorCode::InvalidTransition, "tick overflow")
            })?;
            s.step_tick(target, budget)
        })
    }
    #[pyo3(signature=(target,query,*,observer=None))]
    fn query(
        &mut self,
        py: Python<'_>,
        target: String,
        query: &Bound<'_, PyAny>,
        observer: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Object> {
        let query = input(query)?;
        let scope = observer.map(input).transpose()?;
        self.run(py, "query", move |s| match scope {
            None => s.query(&target, &query),
            Some(v) => s.query_as(&target, &query, &Observer::from_value(&v)?),
        })
    }
    #[pyo3(signature=(after=0,limit=256,*,target="world".to_string(),observer=None))]
    fn events(
        &mut self,
        py: Python<'_>,
        #[pyo3(from_py_with=number)] after: u64,
        #[pyo3(from_py_with=number)] limit: usize,
        target: String,
        observer: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Object> {
        let scope = observer.map(input).transpose()?;
        self.run(py, "events", move |s| match scope {
            None => s.provider_events(&target, after, limit),
            Some(v) => s.provider_events_as(&target, after, limit, &Observer::from_value(&v)?),
        })
    }

    #[pyo3(signature=(id,ok,code,*,executor=None,epoch=None,measures=None))]
    #[allow(clippy::too_many_arguments)]
    fn report_outcome(
        &mut self,
        py: Python<'_>,
        id: String,
        ok: bool,
        code: String,
        executor: Option<String>,
        epoch: Option<&Bound<'_, PyAny>>,
        measures: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Object> {
        let epoch = epoch.map(number::<u64>).transpose()?;
        if executor.is_some() != epoch.is_some() {
            return Err(PyValueError::new_err("supply executor and epoch together"));
        }
        let data = measures.map(input).transpose()?;
        self.run(py, "report_outcome", move |s| {
            match (executor, epoch, data) {
                (Some(who), Some(n), v) => {
                    s.report_outcome_as(&id, &who, n, ok, &code, v.unwrap_or(Value::Null))
                }
                (_, _, Some(v)) => s.report_outcome_measured(&id, ok, &code, v),
                _ => s.report_outcome(&id, ok, &code),
            }
        })
    }

    fn describe(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "describe", move |s| Ok(s.describe()))
    }

    fn actors(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "actors", move |s| Ok(s.actors()))
    }

    fn symbols(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "symbols", move |s| Ok(s.symbols()))
    }

    fn action_bindings(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "action_bindings", move |s| Ok(s.action_bindings()))
    }

    fn state_hashes(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "state_hashes", move |s| Ok(s.state_hashes()))
    }

    fn telemetry(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "telemetry", move |s| Ok(s.telemetry()))
    }

    fn ownership(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "ownership", move |s| Ok(s.ownership()))
    }

    fn host_intents(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "host_intents", move |s| Ok(s.host_intents()))
    }

    /// World receipts for submitted, still-held intents. Match operation_id to host_intents()[i]["id"].
    fn host_intent_receipts(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "host_intent_receipts", move |s| {
            Ok(s.host_intent_receipts())
        })
    }

    fn host_requests(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "host_requests", move |s| Ok(s.host_requests()))
    }

    fn narrative_requests(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "narrative_requests", move |s| {
            Ok(Value::List(s.narrative_requests()))
        })
    }

    fn narrative_input(
        &mut self,
        py: Python<'_>,
        operation_id: String,
        input_type: String,
        payload: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let payload = input(payload)?;
        self.run(py, "narrative_input", move |s| {
            s.narrative_input(&operation_id, &input_type, payload)
        })
    }

    fn retention_policy(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "retention_policy", move |s| Ok(s.retention_policy()))
    }

    fn schedules(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "schedules", move |s| Ok(s.schedules()))
    }

    fn wake_policy(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "wake_policy", move |s| Ok(s.wake_policy()))
    }

    fn actor_backlog(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "actor_backlog", move |s| s.actor_backlog())
    }

    fn start_recording(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "start_recording", move |s| s.start_recording())
    }

    fn stop_recording(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "stop_recording", move |s| s.stop_recording())
    }

    fn export_recording(&mut self, py: Python<'_>) -> PyResult<Object> {
        self.run(py, "export_recording", move |s| s.export_recording())
    }

    fn submit(&mut self, py: Python<'_>, command: &Bound<'_, PyAny>) -> PyResult<Object> {
        let command = input(command)?;
        self.run(py, "submit", move |s| s.submit(&command))
    }

    fn submit_at(
        &mut self,
        py: Python<'_>,
        #[pyo3(from_py_with=number)] tick: i64,
        command: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let command = input(command)?;
        self.run(py, "submit_at", move |s| s.submit_at(tick, &command))
    }

    #[pyo3(signature=(target,budget=1000))]
    fn advance_to(
        &mut self,
        py: Python<'_>,
        #[pyo3(from_py_with=number)] target: i64,
        #[pyo3(from_py_with=number)] budget: usize,
    ) -> PyResult<Object> {
        self.run(py, "advance_to", move |s| s.advance_to(target, budget))
    }

    fn set_retention_policy(
        &mut self,
        py: Python<'_>,
        changes: &Bound<'_, PyAny>,
    ) -> PyResult<Object> {
        let changes = input(changes)?;
        self.run(py, "set_retention_policy", move |s| {
            s.set_retention_policy(&changes)
        })
    }

    #[pyo3(signature=(part,every_n_ticks,offset=0))]
    fn set_schedule(
        &mut self,
        py: Python<'_>,
        part: String,
        #[pyo3(from_py_with=number)] every_n_ticks: u64,
        #[pyo3(from_py_with=number)] offset: i64,
    ) -> PyResult<Object> {
        self.run(py, "set_schedule", move |s| {
            s.set_schedule(&part, every_n_ticks, offset)
        })
    }

    fn set_wake_policy(
        &mut self,
        py: Python<'_>,
        part: String,
        event_types: Vec<String>,
    ) -> PyResult<Object> {
        self.run(py, "set_wake_policy", move |s| {
            s.set_wake_policy(&part, &event_types)
        })
    }

    fn wake(&mut self, py: Python<'_>, part: String, reason: String) -> PyResult<Object> {
        self.run(py, "wake", move |s| s.wake(&part, &reason))
    }

    fn set_action_route(&mut self, py: Python<'_>, route: String) -> PyResult<Object> {
        self.run(py, "set_action_route", move |s| s.set_action_route(&route))
    }

    fn claim(&mut self, py: Python<'_>, actor: String, executor: String) -> PyResult<Object> {
        self.run(py, "claim", move |s| s.claim(&actor, &executor))
    }

    fn release(&mut self, py: Python<'_>, actor: String) -> PyResult<Object> {
        self.run(py, "release", move |s| s.release(&actor))
    }

    fn explain(&mut self, py: Python<'_>, intent_id: String) -> PyResult<Object> {
        self.run(py, "explain", move |s| s.explain(&intent_id))
    }

    fn report_progress_as(
        &mut self,
        py: Python<'_>,
        id: String,
        executor: String,
        #[pyo3(from_py_with=number)] epoch: u64,
        #[pyo3(from_py_with=number)] progress: i64,
    ) -> PyResult<Object> {
        self.run(py, "report_progress_as", move |s| {
            s.report_progress_as(&id, &executor, epoch, progress)
        })
    }
}
#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Session>()?;
    m.add("BlackAxiomError", m.py().get_type::<BlackAxiomError>())?;
    m.add("FEATURES", host::features())?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}

//! Each Host, including its non-Send provider objects, lives on one thread.
//! The only values crossing the boundary are owned Rust arguments and results.
use host::Session;
use nexus::Value;
use pyo3::{exceptions::PyRuntimeError, prelude::*};
use std::sync::mpsc::{sync_channel, SyncSender};
use std::thread::{self, JoinHandle};

type Job = Box<dyn FnOnce(&mut Session) + Send>;

pub struct Worker {
    tx: Option<SyncSender<Job>>,
    thread: Option<JoinHandle<()>>,
}

fn stopped() -> PyErr {
    PyRuntimeError::new_err(
        "BlackAxiom worker stopped unexpectedly. Reconcile pending work before retrying.",
    )
}

impl Worker {
    pub fn start(
        py: Python<'_>,
        op: &'static str,
        init: impl FnOnce() -> nexus::Result<(Session, Value)> + Send + 'static,
    ) -> PyResult<(Self, Value)> {
        let (tx, rx) = sync_channel::<Job>(0);
        let (ready, status) = sync_channel(1);
        let thread = thread::Builder::new()
            .name("blackaxiom".into())
            .stack_size(8 * 1024 * 1024)
            .spawn(move || {
                let mut session = match init() {
                    Err(err) => {
                        let _ = ready.send(Err(err));
                        return;
                    }
                    Ok((session, info)) => {
                        if ready.send(Ok(info)).is_err() {
                            return;
                        }
                        session
                    }
                };
                while let Ok(job) = rx.recv() {
                    job(&mut session);
                }
            })?;
        let worker = Self {
            tx: Some(tx),
            thread: Some(thread),
        };
        let info = py
            .detach(move || status.recv())
            .map_err(|_| stopped())?
            .map_err(|err| crate::error(py, op, err))?;
        Ok((worker, info))
    }

    pub fn call(
        &self,
        py: Python<'_>,
        op: &'static str,
        run: impl FnOnce(&mut Session) -> nexus::Result<Value> + Send + 'static,
    ) -> PyResult<Value> {
        let tx = self
            .tx
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("session is closed"))?;
        let (reply, result) = sync_channel(1);
        py.detach(move || {
            tx.send(Box::new(move |s| {
                let _ = reply.send(run(s));
            }))
            .ok()?;
            result.recv().ok()
        })
        .ok_or_else(stopped)?
        .map_err(|err| crate::error(py, op, err))
    }

    pub fn closed(&self) -> bool {
        self.thread.as_ref().is_none_or(|t| t.is_finished())
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.tx.take();
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

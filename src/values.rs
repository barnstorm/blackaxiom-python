//! The binding accepts data only. It never evaluates a Python expression as content.
use nexus::Value;
use pyo3::{
    exceptions::{PyTypeError, PyValueError},
    prelude::*,
    types::{PyBool, PyDict, PyInt, PyList, PyString, PyTuple},
    IntoPyObjectExt,
};
use std::collections::{BTreeMap, HashSet};

pub type Object = Py<PyAny>;

pub fn input(obj: &Bound<'_, PyAny>) -> PyResult<Value> {
    read(obj, &mut HashSet::new(), "$", 0)
}

fn read(
    obj: &Bound<'_, PyAny>,
    parents: &mut HashSet<usize>,
    path: &str,
    depth: usize,
) -> PyResult<Value> {
    if depth > 96 {
        return Err(PyValueError::new_err(format!(
            "{path}: nesting limit exceeded"
        )));
    }
    if obj.is_none() {
        return Ok(Value::Null);
    }
    if obj.is_instance_of::<PyBool>() {
        return Ok(Value::Bool(obj.extract()?));
    }
    if obj.is_instance_of::<PyInt>() {
        return Ok(Value::Int(obj.extract()?));
    }
    if obj.is_instance_of::<PyString>() {
        return Ok(Value::from(obj.extract::<String>()?));
    }
    let key = obj.as_ptr() as usize;
    if !parents.insert(key) {
        return Err(PyValueError::new_err(format!("{path}: circular reference")));
    }
    let value = if let Ok(dict) = obj.cast::<PyDict>() {
        let mut fields = BTreeMap::new();
        for (k, v) in dict.iter() {
            let name = k
                .extract::<String>()
                .map_err(|_| PyTypeError::new_err(format!("{path}: keys must be strings")))?;
            let item = read(&v, parents, &format!("{path}.{name}"), depth + 1)?;
            fields.insert(name.into(), item);
        }
        Value::Map(fields.into())
    } else if obj.is_instance_of::<PyList>() || obj.is_instance_of::<PyTuple>() {
        let mut items = Vec::new();
        for (i, v) in obj.try_iter()?.enumerate() {
            items.push(read(&v?, parents, &format!("{path}[{i}]"), depth + 1)?);
        }
        Value::List(items)
    } else if obj.is(&obj.py().import("blackaxiom")?.getattr("UNKNOWN")?) {
        Value::Unknown
    } else {
        return Err(PyTypeError::new_err(format!(
            "{path}: expected a BlackAxiom value, got {}",
            obj.get_type().name()?
        )));
    };
    parents.remove(&key);
    Ok(value)
}

pub fn output(py: Python<'_>, v: &Value) -> PyResult<Object> {
    match v {
        Value::Null => Ok(py.None()),
        Value::Unknown => Ok(py.import("blackaxiom")?.getattr("UNKNOWN")?.unbind()),
        Value::Bool(b) => b.into_py_any(py),
        Value::Int(n) => n.into_py_any(py),
        Value::Str(s) => s.as_str().into_py_any(py),
        Value::List(items) => {
            let list = PyList::empty(py);
            for item in items {
                list.append(output(py, item)?)?;
            }
            Ok(list.into_any().unbind())
        }
        Value::Map(fields) => {
            let dict = PyDict::new(py);
            for (k, item) in fields.iter() {
                dict.set_item(k.as_str(), output(py, item)?)?;
            }
            Ok(dict.into_any().unbind())
        }
    }
}

#![forbid(unsafe_code)]
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

fn check(data: &[u8], offset: usize, stride: usize, count: usize, width: usize) -> PyResult<()> {
    if !(1..=180000).contains(&count)
        || stride < width
        || (count - 1)
            .checked_mul(stride)
            .and_then(|x| x.checked_add(offset))
            .and_then(|x| x.checked_add(width))
            .is_none_or(|end| end > data.len())
    {
        return Err(PyValueError::new_err("invalid GLB buffer range"));
    }
    Ok(())
}

#[pyfunction]
fn indices(
    data: &[u8],
    offset: usize,
    stride: usize,
    count: usize,
    width: usize,
) -> PyResult<Vec<u32>> {
    if !matches!(width, 1 | 2 | 4) {
        return Err(PyValueError::new_err("index format"));
    }
    check(data, offset, stride, count, width)?;
    Ok((0..count)
        .map(|i| {
            let start = offset + i * stride;
            let mut bytes = [0; 4];
            bytes[..width].copy_from_slice(&data[start..start + width]);
            u32::from_le_bytes(bytes)
        })
        .collect())
}

#[pyfunction]
fn vertices(
    data: &[u8],
    offset: usize,
    stride: usize,
    count: usize,
    m: [f64; 16],
    compensated: bool,
) -> PyResult<Vec<(f64, f64, f64)>> {
    check(data, offset, stride, count, 12)?;
    let mut out = Vec::with_capacity(count);
    for i in 0..count {
        let start = offset + i * stride;
        let mut xyz = [0.; 3];
        for (k, chunk) in data[start..start + 12]
            .as_chunks::<4>()
            .0
            .iter()
            .enumerate()
        {
            xyz[k] = f64::from(f32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]));
        }
        let project = |r: usize| {
            let (mut sum, mut correction) = (0_f64, 0_f64);
            for k in 0..3 {
                let x = m[k * 4 + r] * xyz[k];
                let next = sum + x;
                if compensated {
                    correction += if sum.abs() >= x.abs() {
                        (sum - next) + x
                    } else {
                        (x - next) + sum
                    };
                }
                sum = next;
            }
            (sum + correction) + m[12 + r]
        };
        let pt = (project(0), project(1), project(2));
        if !pt.0.is_finite() || !pt.1.is_finite() || !pt.2.is_finite() {
            return Err(PyValueError::new_err("invalid vertex"));
        }
        out.push(pt);
    }
    Ok(out)
}

#[pymodule]
fn bp_geometry(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("API_VERSION", 1)?;
    m.add_function(wrap_pyfunction!(canonical_pins, m)?)?;
    m.add_function(wrap_pyfunction!(compose, m)?)?;
    m.add_function(wrap_pyfunction!(mesh_batch, m)?)?;
    m.add_function(wrap_pyfunction!(faces, m)?)?;
    m.add_function(wrap_pyfunction!(indices, m)?)?;
    m.add_function(wrap_pyfunction!(vertices, m)?)
}

#[pyfunction]
fn faces<'py>(
    py: Python<'py>,
    positions: Vec<mesh_core::Vertex>,
    indices: Vec<usize>,
) -> PyResult<Bound<'py, pyo3::types::PyList>> {
    let triangles =
        mesh_core::checked_indices(&positions, &indices).map_err(PyValueError::new_err)?;
    // Reuse immutable Python tuples across triangles sharing an indexed vertex.
    let mut cache = vec![None; positions.len()];
    let mut vertex = |i: usize| -> PyResult<Bound<'py, pyo3::types::PyTuple>> {
        if let Some(v) = &cache[i] {
            return Ok(Bound::clone(v));
        }
        let v = positions[i].into_pyobject(py)?;
        cache[i] = Some(v.clone());
        Ok(v)
    };
    let out = pyo3::types::PyList::empty(py);
    for &[a, b, c] in triangles {
        out.append((vertex(a)?, vertex(b)?, vertex(c)?))?;
    }
    Ok(out)
}

// Decode and assemble one bounded GLB primitive without Python vertex/index arrays.
#[pyfunction]
fn mesh_batch<'py>(
    py: Python<'py>,
    data: &[u8],
    position: (usize, usize, usize, usize),
    index: (usize, usize, usize, usize),
    matrix: [f64; 16],
    compensated: bool,
) -> PyResult<Bound<'py, pyo3::types::PyList>> {
    let (offset, stride, count, width) = position;
    let (io, is, ic, iw) = index;
    if width != 12 || ic > 120000 || !ic.is_multiple_of(3) {
        return Err(PyValueError::new_err("invalid primitive dimensions"));
    }
    let pts = vertices(data, offset, stride, count, matrix, compensated)?;
    let ids = indices(data, io, is, ic, iw)?;
    faces(py, pts, ids.into_iter().map(|v| v as usize).collect())
}

#[pyfunction]
fn compose(parent: [f64; 16], local: [f64; 16], compensated: bool) -> PyResult<[f64; 16]> {
    mesh_core::transform::compose(parent, local, compensated).map_err(PyValueError::new_err)
}

#[pyfunction]
fn canonical_pins(pins: Vec<mesh_core::netlist::Pin>) -> PyResult<Vec<mesh_core::netlist::Pin>> {
    mesh_core::netlist::canonical(pins).map_err(PyValueError::new_err)
}

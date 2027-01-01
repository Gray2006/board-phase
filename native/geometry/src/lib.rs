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
    m.add_function(wrap_pyfunction!(faces, m)?)?;
    m.add_function(wrap_pyfunction!(indices, m)?)?;
    m.add_function(wrap_pyfunction!(vertices, m)?)
}

type Vertex = (f64, f64, f64);
type Face = (Vertex, Vertex, Vertex);

#[pyfunction]
fn faces(positions: Vec<Vertex>, indices: Vec<usize>) -> PyResult<Vec<Face>> {
    if positions.len() > 180000
        || indices.is_empty()
        || indices.len() > 120000
        || !indices.len().is_multiple_of(3)
        || positions
            .iter()
            .any(|(x, y, z)| !x.is_finite() || !y.is_finite() || !z.is_finite())
        || indices.iter().any(|&i| i >= positions.len())
    {
        return Err(PyValueError::new_err("invalid triangle buffer"));
    }
    Ok(indices
        .as_chunks::<3>()
        .0
        .iter()
        .map(|i| (positions[i[0]], positions[i[1]], positions[i[2]]))
        .collect())
}

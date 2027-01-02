#![forbid(unsafe_code)]
pub mod netlist;
pub mod transform;
pub type ContractResult<T> = Result<T, &'static str>;
pub type Vertex = (f64, f64, f64);
pub type Face = (Vertex, Vertex, Vertex);
pub fn checked_indices<'a>(
    positions: &[Vertex],
    indices: &'a [usize],
) -> ContractResult<&'a [[usize; 3]]> {
    if positions.len() > 180000
        || indices.is_empty()
        || indices.len() > 120000
        || !indices.len().is_multiple_of(3)
        || positions
            .iter()
            .any(|(x, y, z)| !x.is_finite() || !y.is_finite() || !z.is_finite())
        || indices.iter().any(|&i| i >= positions.len())
    {
        return Err("invalid triangle buffer");
    }
    Ok(indices.as_chunks::<3>().0)
}
pub fn faces(positions: &[Vertex], indices: &[usize]) -> ContractResult<Vec<Face>> {
    Ok(checked_indices(positions, indices)?
        .iter()
        .map(|i| (positions[i[0]], positions[i[1]], positions[i[2]]))
        .collect())
}

#[test]
fn boundary_contract() {
    let points = [(1., 2., 3.), (0., 1., 2.)];
    for i in 0..1024 {
        let result = faces(&points, &[0, i, 1]);
        assert_eq!(result.is_ok(), i < 2);
    }
    assert!(faces(&points, &[0, usize::MAX, 1]).is_err());
    assert!(faces(&points, &[0; 120003]).is_err());
}

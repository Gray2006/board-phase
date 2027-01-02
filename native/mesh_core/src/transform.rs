use crate::ContractResult;
pub type Matrix = [f64; 16];

// GLB stores column-major matrices. Match the host's ordered dot products.
pub fn compose(parent: Matrix, local: Matrix, compensated: bool) -> ContractResult<Matrix> {
    let mut out = [0.; 16];
    for (i, v) in out.iter_mut().enumerate() {
        let mut sum = 0_f64;
        let mut correction = 0_f64;
        for k in 0..4 {
            let x = parent[k * 4 + i % 4] * local[(i / 4) * 4 + k];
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
        *v = if compensated && correction != 0. {
            sum + correction
        } else {
            sum
        };
        if !v.is_finite() {
            return Err("invalid transform");
        }
    }
    Ok(out)
}

#[test]
fn ordered_sum() {
    let mut a = [0.; 16];
    a[0] = 1e16;
    a[4] = 1.;
    a[8] = -1e16;
    assert_eq!(compose(a, [1.; 16], true).unwrap()[0], 1.);
    assert_eq!(compose(a, [1.; 16], false).unwrap()[0], 0.);
    assert!(compose(a, [f64::INFINITY; 16], true).is_err());
}

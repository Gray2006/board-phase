pub type Pin = (String, String, String);
pub fn canonical(mut pins: Vec<Pin>) -> crate::ContractResult<Vec<Pin>> {
    if pins.len() > 1_048_576
        || pins
            .iter()
            .any(|(d, p, n)| d.is_empty() || d.len() + p.len() + n.len() > 65536)
    {
        return Err("invalid pin batch");
    }
    pins.sort_unstable();
    pins.dedup();
    Ok(pins)
}
#[test]
fn distinct_nets_are_not_merged() {
    let row = |net: &str| ("R1".into(), "1".into(), net.into());
    assert_eq!(
        canonical(vec![row("GND"), row("A"), row("GND")]).unwrap(),
        [row("A"), row("GND")]
    );
}

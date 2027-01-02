#![forbid(unsafe_code)]
use std::io::{self, Read, Write};

const RECORD: usize = 76;
const MAX: usize = 40_000;
const HEADER: usize = 16;

fn bounds(a: f64, b: f64, c: f64, limit: usize) -> std::ops::RangeInclusive<i32> {
    let lo = a.min(b).min(c);
    let hi = a.max(b).max(c);
    let margin = 1e-8_f64.max((hi - lo) * 2e-8);
    ((lo - 0.5 - margin).ceil() as i32).max(0)
        ..=((hi - 0.5 + margin).floor() as i32).min(limit as i32 - 1)
}

fn render(packet: &[u8]) -> Result<Vec<u8>, &'static str> {
    if packet.len() < HEADER || &packet[..4] != b"BPR1" {
        return Err("version");
    }
    let mut fields = packet[4..HEADER]
        .chunks_exact(4)
        .map(|p| u32::from_le_bytes(p.try_into().unwrap()) as usize);
    let (width, height, count) = (
        fields.next().unwrap(),
        fields.next().unwrap(),
        fields.next().unwrap(),
    );
    if !(1..=896).contains(&width) || !(1..=896).contains(&height) || count > MAX {
        return Err("limit");
    }
    if packet.len() != HEADER + RECORD * count {
        return Err("length");
    }
    let mut canvas = [220u8, 229, 232, 255].repeat(width * height);
    let mut depth = vec![f64::NEG_INFINITY; width * height];
    let mut budget = 100_000_000usize;
    let mut blending = false;
    for record in packet[HEADER..].chunks_exact(RECORD) {
        let mut coords = [0.; 9];
        for (x, bytes) in coords.iter_mut().zip(record[..72].chunks_exact(8)) {
            *x = f64::from_le_bytes(bytes.try_into().unwrap());
            if !x.is_finite() || x.abs() > 100_000.0 {
                return Err("coordinate");
            }
        }
        let [ax, ay, az, bx, by, bz, cx, cy, cz] = coords;
        let rgb = &record[72..75];
        let alpha = record[75];
        if blending && alpha == 255 {
            return Err("order");
        }
        blending = alpha != 255;
        let f = alpha as f64 / 255.;
        let den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy);
        if den.abs() < 1e-9 {
            continue;
        }
        let xs = bounds(ax, bx, cx, width);
        let ys = bounds(ay, by, cy, height);
        let area = xs.clone().count() * ys.clone().count();
        budget = budget.checked_sub(area).ok_or("work")?;
        if area == 0 {
            continue;
        }
        for iy in ys {
            let y = iy as f64 + 0.5;
            for ix in xs.clone() {
                let x = ix as f64 + 0.5;
                let u = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / den;
                let v = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / den;
                let w = 1. - u - v;
                if u < -1e-8 || v < -1e-8 || w < -1e-8 {
                    continue;
                }
                let z = u * az + v * bz + w * cz;
                let i = iy as usize * width + ix as usize;
                if z < depth[i] {
                    continue;
                }
                let px = &mut canvas[4 * i..4 * i + 3];
                if blending {
                    for (dst, &src) in px.iter_mut().zip(rgb) {
                        *dst = (*dst as f64 * (1. - f) + src as f64 * f).round_ties_even() as u8;
                    }
                } else {
                    depth[i] = z;
                    px.copy_from_slice(rgb);
                }
            }
        }
    }
    Ok(canvas)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut data = Vec::new();
    io::stdin()
        .lock()
        .take((HEADER + RECORD * MAX + 1) as u64)
        .read_to_end(&mut data)?;
    let frame = render(&data)?;
    let mut out = io::stdout().lock();
    out.write_all(b"RGBA")?;
    out.write_all(&frame)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn scene() -> Vec<u8> {
        let mut p = b"BPR1".to_vec();
        for n in [2u32, 2, 1] {
            p.extend(n.to_le_bytes());
        }
        for v in [0f64, 0., 0., 2., 0., 0., 0., 2., 0.] {
            p.extend(v.to_le_bytes());
        }
        p.extend([200, 0, 0, 255]);
        p
    }
    #[test]
    fn edges() {
        let out = render(&scene()).unwrap();
        assert_eq!(
            out,
            [200, 0, 0, 255, 200, 0, 0, 255, 200, 0, 0, 255, 220, 229, 232, 255]
        );
    }
    #[test]
    fn malformed() {
        let mut p = scene();
        for k in 0..p.len() {
            assert!(render(&p[..k]).is_err());
        }
        p.push(0);
        assert_eq!(render(&p), Err("length"));
        p.pop();
        p[16..24].copy_from_slice(&f64::NAN.to_le_bytes());
        assert_eq!(render(&p), Err("coordinate"));
        p[4..8].fill(0);
        assert_eq!(render(&p), Err("limit"));
        p[0] = 0;
        assert_eq!(render(&p), Err("version"));
    }
    #[test]
    fn rejected_order() {
        let mut p = scene();
        p.extend_from_within(HEADER..);
        p[HEADER + RECORD - 1] = 10;
        p[12] = 2;
        assert_eq!(render(&p), Err("order"));
    }
}

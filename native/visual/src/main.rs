#![forbid(unsafe_code)]
use boardphase_raster::{Frame,MAX_INPUT};
use std::io::{self,Read,Write};
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut bytes=Vec::new(); io::stdin().take((MAX_INPUT+1) as u64).read_to_end(&mut bytes)?;
    let f=Frame::decode(&bytes)?;io::stdout().lock().write_all(&f.render())?;Ok(())
}

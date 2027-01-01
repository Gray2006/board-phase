# Optional generic 3D view (local research)

This standalone visual-only preview is additive to the official tree. It draws only ordinary synthetic triangles by default and performs no domain validation or physical checks. Existing project modules remain unchanged.

- Install the existing desktop extra for Qt. Run `python -m boardphase.visual_demo`.
- Default is the Python reference renderer.
- Set `BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW=1` before starting to opt into the view review context menu: save the confirmed view, restore its local pose and selection, retry a failed preview. Review state is in memory, cleared on scene replacement and close. The accessible description distinguishes current vs pending/failed/previous frame.
- Optional native renderer: with a local Rust toolchain run `cargo build --release --locked --offline --manifest-path native/visual/Cargo.toml`, then `python native/visual/build_native_wheel.py native/visual/target/release/bp-raster local-wheels` (Linux x86_64 example), and install the locally produced optional wheel. Use `BOARDPHASE_EXPERIMENTAL_RASTER=1` for explicit native research, or `auto` for the existing conservative workload gate. The host checks the package protocol/manifest and falls back to Python. Do not enable by default.
- Generic preview testing is distinct from the existing desktop application and its other modules. No engineering or Windows acceptance is claimed.

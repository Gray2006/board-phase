import sys
import traceback

try:
    from boardphase.desktop import main

    sys.exit(main(["--rust-preview", *sys.argv[1:]], preview=True))
except Exception:
    if sys.stderr is not None:
        raise
    import ctypes

    ctypes.windll.user32.MessageBoxW(
        None, traceback.format_exc()[-1200:], "BoardPhase", 16
    )
    sys.exit(1)

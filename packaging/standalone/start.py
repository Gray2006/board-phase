import os
import sys
import traceback

try:
    from boardphase.desktop import main

    options = [] if os.getenv("BOARDPHASE_DISABLE_NATIVE") == "1" else ["--rust-preview"]
    sys.exit(main([*options, *sys.argv[1:]], preview=True))
except Exception:
    if sys.stderr is not None:
        raise
    import ctypes

    ctypes.windll.user32.MessageBoxW(
        None, traceback.format_exc()[-1200:], "BoardPhase", 16
    )
    sys.exit(1)

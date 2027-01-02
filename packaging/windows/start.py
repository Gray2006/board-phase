from multiprocessing import freeze_support
import sys
from pathlib import Path

if __name__ == "__main__":
    freeze_support()
    from boardphase.desktop import main
    bundle = getattr(sys, "_MEIPASS", None)
    preview = bool(bundle and (Path(bundle) / "boardphase-design-preview.identity").is_file())
    sys.exit(main(preview=preview))

from multiprocessing import freeze_support
import sys

if __name__ == "__main__":
    freeze_support()
    from boardphase.desktop import main
    sys.exit(main())

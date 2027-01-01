"""Include the existing runtime assets in normal wheel installations."""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


RUNTIME_JS = (
    "collect_drc.js",
    "collect_sch_drc.js",
    "collect_netlist.js",
    "collect_stackup.js",
    "repair_easyeda_width.js",
    "route_easyeda.js",
)


class BuildWithRuntimeAssets(build_py):
    def run(self):
        super().run()
        if self.editable_mode:
            return
        target = Path(self.build_lib) / "boardphase" / "scripts"
        self.mkpath(str(target))
        for name in RUNTIME_JS:
            self.copy_file(str(Path("scripts") / name), str(target / name))

    def get_outputs(self, include_bytecode=True):
        outputs = super().get_outputs(include_bytecode)
        if not self.editable_mode:
            outputs.extend(
                str(Path(self.build_lib) / "boardphase" / "scripts" / name)
                for name in RUNTIME_JS
            )
        return outputs


setup(cmdclass={"build_py": BuildWithRuntimeAssets})

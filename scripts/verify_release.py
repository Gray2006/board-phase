"""Run repository tests and an offline end-to-end check from a source checkout."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str) -> None:
    subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)


def main() -> None:
    run("pytest")
    with tempfile.TemporaryDirectory() as tmp:
        evidence = str(Path(tmp) / "demo.bs.json")
        html = Path(tmp) / "demo.html"
        run("boardphase.cli", "diagnose", "--project", "tests/fixtures/eprj3-example",
            "--html", str(html), "--out", evidence)
        run("boardphase.cli", "verify", evidence)
        run("boardphase.cli", "review", evidence, "--json")
        if "五视角读数" not in html.read_text(encoding="utf-8"):
            raise RuntimeError("缺少 HTML 报告读数")
        run("boardphase.cli", "demo", "--out", str(Path(tmp) / "demo"))
        run("boardphase.cli", "benchmark", "--out", str(Path(tmp) / "benchmark"))
    for name in ("rule", "qwen", "smollm2"):
        run("boardphase.cli", "verify", f"docs/v0.9.0/{name}.bs.json")
    run("boardphase.cli", "verify", "docs/chatgpt-assisted/chatgpt.bs.json")
    run("boardphase.cli", "corpus", "diagnose")
    for task in ("single-device", "review-list"):
        run("boardphase.cli", "corpus", "evaluate", "--task", task)


if __name__ == "__main__":
    main()

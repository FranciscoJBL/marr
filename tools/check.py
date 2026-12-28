"""CI entry point. No model, API key or network needed once build tools are installed."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def check():
    python = sys.executable
    subprocess.run([python, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT, check=True)
    subprocess.run([python, "tests/measure_coordination.py", "--pairs"], cwd=ROOT,
                   env=dict(os.environ, PYTHONPATH=str(ROOT)), check=True)
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        subprocess.run([python, "-m", "pip", "wheel", "--no-deps", "--no-index", "--no-build-isolation",
                        str(ROOT)], cwd=tmp, check=True)
        wheel, = tmp.glob("*.whl")
        subprocess.run([python, "-m", "venv", "clean"], cwd=tmp, check=True)
        binary = tmp / "clean" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run([binary, "-Im", "pip", "install", "--no-index", "--no-deps", wheel], cwd=tmp, check=True)

        def run(*args):
            return json.loads(subprocess.check_output([binary, "-Im", "marr", *args], cwd=tmp))

        demo = run("demo", "--quiet", "--out", "census")
        if not demo.get("replayed") or run("reflect", "census")["sources"][0]["excluded"]:
            raise RuntimeError("Installed census study failed verification")
        for key in ("monitor", "solution_pdf", "solution_html"):
            if not (tmp / demo[key]).is_file():
                raise RuntimeError(f"Installed run omitted {key}")
        run("skill", "--install", "workspace")
        if run("compare", "census", "census", "--out", "control")["comparison"] != "equal":
            raise RuntimeError("Installed comparison did not recognize a tie")


if __name__ == "__main__":
    check()

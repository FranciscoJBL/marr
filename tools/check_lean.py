"""Generate certificates from reviewed examples and check them with the pinned Lean toolchain."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_methods import export_sample


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        for op in ("sum", "product"):
            output, _ = export_sample(Path(folder), op)
            subprocess.run(["lean", output], cwd=ROOT / "tools/lean", check=True)
            wrong = output.with_name("negative.lean")
            wrong.write_text(output.read_text().split(" = ")[0] + " = 0 := by decide\n")
            if subprocess.run(["lean", wrong], cwd=ROOT / "tools/lean").returncode == 0:
                raise RuntimeError("Lean accepted an incorrect equality")

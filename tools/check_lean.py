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
            result = subprocess.run(["lean", wrong], cwd=ROOT / "tools/lean", text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode != 1 or "decide" not in result.stdout or "false" not in result.stdout:
                raise RuntimeError(f"Expected Lean to disprove the negative control. {result.stdout}")
            print(f"Lean checked {op} and rejected the false equality.")

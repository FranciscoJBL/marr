"""Local review gate. This command checks a branch and never publishes or merges."""

import argparse
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from .kernel import require
from .observe import PRIVATE_DIRS
from .paper import review_package


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def committed_study(folder, destination):
    """Read raw Git blobs. A local filter, ignored input or symlink cannot complete the submitted study."""
    entries = git("ls-tree", "-r", "-z", "--full-tree", "HEAD", "--", folder.as_posix())
    tracked = set()
    for entry in filter(None, entries.split("\0")):
        info, name = entry.split("\t", 1)
        mode, kind, oid = info.split()
        path = Path(name)
        require(mode in ("100644", "100755") and kind == "blob" and folder in path.parents
                and ".." not in path.parts and name == path.as_posix(), "Expected ordinary committed files")
        require(not PRIVATE_DIRS.intersection(path.parts), "Private trace must stay local")
        require(path.is_file() and not any(p.is_symlink() for p in (path, *path.parents)),
                "Missing or linked study file")
        target = destination / path.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            subprocess.run(["git", "cat-file", "blob", oid], stdout=stream, check=True)
        tracked.add(path)
    for path in (folder / "results").rglob("*"):
        if PRIVATE_DIRS.intersection(path.parts):
            continue
        require(not path.is_symlink() and (path.is_dir() or path in tracked),
                f"Untracked or linked evidence at {path}")
    for name in ("problem.json", "analysis.md", "REPORT.md", "results/report.json"):
        require(folder / name in tracked, f"Missing committed {name}")
    for name in ("researcher.py", "verifier.py", "hypothesizer.py", "builder.py", "reviewer.py", "adversary.py"):
        path = folder / name
        require(not path.is_symlink() and (not path.exists() or path in tracked),
                f"Untracked or linked program {name}")


def check(base, *, attachment_bytes=None):
    branch = git("branch", "--show-current")
    require(re.fullmatch(r"research/[a-z0-9]+(?:-[a-z0-9]+)*", branch), "Use research/<slug>")
    folder = Path("problems") / branch.partition("/")[2]
    require(not git("status", "--porcelain"), "Commit local changes first")
    changed = list(filter(None, git("diff", "--no-renames", "--name-only", "-z",
                                    "--end-of-options", base + "...HEAD", "--").split("\0")))
    require(changed and all(f.startswith(folder.as_posix() + "/") for f in changed),
            "A research PR must contain exactly one study directory")
    with TemporaryDirectory() as tmp:
        committed = Path(tmp) / folder.name
        committed_study(folder, committed)
        review_package(committed, attachment_bytes=attachment_bytes)
    return {"branch": branch, "report": str(folder / "REPORT.md"), "files": len(changed)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--attachment-bytes", type=int, help="Local allowance for decoded attachment bytes")
    args = parser.parse_args()
    print(json.dumps(check(args.base, attachment_bytes=args.attachment_bytes)))

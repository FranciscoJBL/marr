"""Opt-in local selections of immutable archives. Never scan an ambient workspace."""

import json
from pathlib import Path

from .coordination import Knowledge, hex_id
from .kernel import encode, require


def selection(manifest):
    if manifest is None:
        return {}
    path = Path(manifest)
    data = json.loads(path.read_text(encoding="utf-8"))
    require(type(data) is dict and set(data) == {"version", "archives"} and data["version"] == 1
            and type(data["archives"]) is dict and data["archives"], "Invalid memory selection")
    base = path.resolve(strict=True).parent
    pins = {}
    for name, source in data["archives"].items():
        relative = Path(name)
        require(hex_id(source) and relative.parts and not relative.anchor and ".." not in relative.parts
                and name == relative.as_posix(), "Invalid memory path or fingerprint")
        directory = base / relative
        require(directory.resolve(strict=True) == directory and directory.is_dir()
                and not (directory / "report.json").is_symlink(), "Linked memory archive")
        pins[directory] = source
    return pins


def catalog(directories, destination=None):
    """Save only relative paths and fingerprints. All judgments are rebuilt at use time."""
    paths = list(dict.fromkeys(Path(p).resolve(strict=True) for p in directories))
    require(paths, "Select at least one archive")
    knowledge = Knowledge()
    knowledge.load(paths, [], [], current=True)
    if destination is not None:
        path = Path(destination)
        base = path.parent.resolve(strict=True)
        names = {}
        for directory, source in zip(paths, knowledge.imports, strict=True):
            require(base in directory.parents and not (directory / "report.json").is_symlink(),
                    "Choose a manifest above the selected archives")
            names[directory.relative_to(base).as_posix()] = source
        with path.open("x", encoding="utf-8") as out:
            out.write(encode(dict(version=1, archives=names)) + "\n")
    questions = []
    for question, group in sorted(set(knowledge.questions.values())):
        rows = knowledge.variants[group]
        questions.append(dict(problem=question, sources=[rows[i] for i in sorted(rows)]))
    return dict(archives=knowledge.imports, eligible=len(knowledge.certificates), questions=questions)

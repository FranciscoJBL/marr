"""Regenerate the editor-discovery copy from MARR's packaged instructions."""

from pathlib import Path


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    target = root / ".claude/skills/marr/SKILL.md"
    if target.is_symlink():
        raise SystemExit("Refusing to overwrite a linked copy")
    target.write_bytes((root / ".agents/skills/marr/SKILL.md").read_bytes())

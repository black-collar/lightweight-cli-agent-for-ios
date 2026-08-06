"""
skills.py
=========
Dynamic skill system. A skill is a markdown file (SKILL.md) stored under
~/.ioscode/skills/<name>/SKILL.md, lazily injected into context only
when activated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

SKILLS_DIR = Path.home() / ".ioscode" / "skills"
LEGACY_SKILLS_DIR = Path.home() / ".cli-agent" / "skills"


def _migrate_legacy_skills() -> None:
    """Copy skills from the old ~/.cli-agent/skills dir if missing."""
    try:
        if not LEGACY_SKILLS_DIR.is_dir() or SKILLS_DIR.is_dir():
            return
        import shutil
        shutil.copytree(LEGACY_SKILLS_DIR, SKILLS_DIR)
    except OSError:
        pass


@dataclass
class Skill:
    name: str
    description: str
    instructions: str
    path: Optional[Path] = None

    def to_context_block(self) -> str:
        return (f'<skill name="{self.name}">\n'
                f"<description>{self.description}</description>\n"
                f"<instructions>\n{self.instructions}\n</instructions>\n"
                f"</skill>")


class SkillManager:
    def __init__(self, skills_dir: Optional[Path] = None) -> None:
        self.dir = Path(skills_dir) if skills_dir else SKILLS_DIR
        if skills_dir is None:
            _migrate_legacy_skills()
        self.dir.mkdir(parents=True, exist_ok=True)
        self._cache: Dict[str, Skill] = {}

    def _parse_skill(self, path: Path) -> Skill:
        text = path.read_text(encoding="utf-8", errors="replace")
        fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)", text, re.DOTALL)
        if fm_match:
            fm, body = fm_match.group(1), fm_match.group(2)
            name = self._fm_get(fm, "name") or path.parent.name
            desc = self._fm_get(fm, "description") or ""
        else:
            body = text
            name = path.parent.name
            desc = body.strip().split("\n", 1)[0].lstrip("# ").strip()
        return Skill(name=name.strip(), description=desc.strip(), instructions=body.strip(), path=path)

    @staticmethod
    def _fm_get(frontmatter: str, key: str) -> Optional[str]:
        m = re.search(rf"^{key}\s*:\s*(.+)$", frontmatter, re.MULTILINE)
        return m.group(1).strip() if m else None

    def load(self, name: str) -> Optional[Skill]:
        if name in self._cache:
            return self._cache[name]
        skill_path = self.dir / name / "SKILL.md"
        if not skill_path.is_file():
            return None
        skill = self._parse_skill(skill_path)
        self._cache[name] = skill
        return skill

    def list_skills(self) -> List[Skill]:
        skills: List[Skill] = []
        for child in sorted(self.dir.iterdir()):
            if not child.is_dir():
                continue
            sp = child / "SKILL.md"
            if sp.is_file():
                skills.append(self._parse_skill(sp))
        return skills

    def list_names(self) -> List[str]:
        return [s.name for s in self.list_skills()]

    def create_skill(self, name: str, description: str, instructions: str) -> str:
        safe = re.sub(r"[^a-z0-9_-]", "_", name.lower().strip())
        skill_dir = self.dir / safe
        skill_dir.mkdir(parents=True, exist_ok=True)
        content = f"---\nname: {safe}\ndescription: {description}\n---\n\n{instructions}\n"
        (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
        self._cache.pop(safe, None)
        return f"Skill '{safe}' created at {skill_dir / 'SKILL.md'}."

    def delete_skill(self, name: str) -> str:
        safe = re.sub(r"[^a-z0-9_-]", "_", name.lower().strip())
        skill_dir = self.dir / safe
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.is_file():
            return f"Skill '{safe}' not found."
        skill_file.unlink()
        try:
            skill_dir.rmdir()
        except OSError:
            pass
        self._cache.pop(safe, None)
        return f"Skill '{safe}' deleted."

    def skill_catalog(self) -> str:
        skills = self.list_skills()
        if not skills:
            return "No skills installed."
        lines = [f"  - {s.name}: {s.description}" for s in skills]
        return "Available skills:\n" + "\n".join(lines)

    def inject(self, names: List[str]) -> str:
        blocks: List[str] = []
        for n in names:
            skill = self.load(n)
            blocks.append(skill.to_context_block() if skill else f"<error>Skill '{n}' not found.</error>")
        return "\n\n".join(blocks)

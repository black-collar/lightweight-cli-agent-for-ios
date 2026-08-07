"""
skills.py
=========
Dynamic skill system. A skill is a markdown file (SKILL.md) stored under
~/.ioscode/skills/<name>/SKILL.md, lazily injected into context only
when activated.

Skills are compatible with the SKILL.md format used by opencode,
Anthropic (Claude Code) and OpenAI agent skills, so they can be
installed straight from those ecosystems with /skill install <path-or-url>.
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
        safe = re.sub(r"[^a-z0-9_-]", "_", (name or "").lower().strip())
        if safe in self._cache:
            return self._cache[safe]
        skill_path = self.dir / safe / "SKILL.md"
        if not skill_path.is_file():
            return None
        skill = self._parse_skill(skill_path)
        self._cache[safe] = skill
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

    def install(self, source: str) -> str:
        """Install a skill from a local path or a URL."""
        if source.startswith(("http://", "https://")):
            return self.install_url(source)
        return self.install_local(Path(source))

    def install_local(self, source: Path) -> str:
        """Install a skill from a SKILL.md file or a directory containing one."""
        src = Path(source).expanduser()
        if src.is_dir():
            md = src / "SKILL.md"
            if not md.is_file():
                return f"Error: no SKILL.md inside {src}"
            src = md
        if not src.is_file():
            return f"Error: {source} is not a file or directory."
        try:
            text = src.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"Error reading {src}: {exc}"
        name_hint = src.parent.name if src.name.lower() == "skill.md" else src.stem
        return self._install_text(text, name_hint=name_hint)

    def install_url(self, url: str) -> str:
        """Fetch a SKILL.md from a URL (e.g. a raw.githubusercontent.com file)."""
        from urllib.request import Request, urlopen

        try:
            req = Request(url, headers={"user-agent": "ioscode/1 skill-installer"})
            with urlopen(req, timeout=30) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    return f"Error: HTTP {status} from {url}"
                text = resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            return f"Error fetching {url}: {exc}"

        base = url.rstrip("/")
        leaf = base.rsplit("/", 1)[-1] or "skill"
        hint = leaf if leaf.lower() not in ("skill.md", "skill") else base.rsplit("/", 2)[-2] or "skill"
        return self._install_text(text, name_hint=hint)

    def _install_text(self, text: str, name_hint: str = "skill") -> str:
        text = text.strip()
        if not text:
            return "Error: empty skill content."

        name = re.sub(r"[^a-z0-9_-]", "_", (name_hint or "skill").lower().strip()) or "skill"
        fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
        if fm_match:
            fm_name = self._fm_get(fm_match.group(1), "name")
            if fm_name:
                name = re.sub(r"[^a-z0-9_-]", "_", fm_name.lower().strip()) or name
        else:
            text = f"---\nname: {name}\ndescription: {name}\n---\n\n{text}"

        skill_dir = self.dir / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        existed = (skill_dir / "SKILL.md").is_file()
        (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")
        self._cache.pop(name, None)
        skill = self._parse_skill(skill_dir / "SKILL.md")
        verb = "Updated" if existed else "Installed"
        desc = f" — {skill.description}" if skill.description else ""
        return f"{verb} skill '{name}' at {skill_dir / 'SKILL.md'}{desc}"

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

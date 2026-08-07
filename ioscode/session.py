"""
session.py
==========
Conversation session persistence. Every REPL turn is saved to
~/.ioscode/sessions/<id>.json so a past conversation can be resumed
later with:  /session resume <id>

Each record stores the full agent history (capped to the most recent
messages), the working directory, a title (first user message) and
timestamps.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

SESSIONS_DIR = Path.home() / ".ioscode" / "sessions"
SESSION_MAX_MESSAGES = 80


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _session_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _title_for(history: List[Dict]) -> str:
    for msg in history:
        content = msg.get("content")
        if msg.get("role") == "user" and isinstance(content, str):
            title = content.strip().replace("\n", " ")
            return title[:60]
    return "(new session)"


def _turn_count(history: List[Dict]) -> int:
    return sum(1 for m in history if m.get("role") == "user")


class SessionManager:
    """Persist and reload full conversation sessions from disk."""

    def __init__(self, sessions_dir: Optional[Path] = None) -> None:
        self.dir = Path(sessions_dir) if sessions_dir else SESSIONS_DIR
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        safe = re.sub(r"[^0-9a-zA-Z-]", "_", session_id)
        return self.dir / f"{safe}.json"

    def create(self, workdir: str, history: Optional[List[Dict]] = None) -> Dict[str, Any]:
        now = _now()
        hist = list(history or [])
        rec: Dict[str, Any] = {
            "id": _session_id(),
            "created": now,
            "updated": now,
            "workdir": os.path.abspath(workdir),
            "title": _title_for(hist),
            "turns": _turn_count(hist),
            "history": hist[-SESSION_MAX_MESSAGES:],
        }
        self._write(rec)
        return rec

    def _write(self, rec: Dict[str, Any]) -> None:
        try:
            with self._path(rec["id"]).open("w", encoding="utf-8") as fh:
                json.dump(rec, fh, indent=2, ensure_ascii=False)
        except OSError:
            pass

    def save(self, rec: Dict[str, Any]) -> None:
        self._write(rec)

    def update(self, session_id: str, history: List[Dict], workdir: str) -> Dict[str, Any]:
        rec = self.load(session_id) or {"id": session_id}
        rec.update({
            "updated": _now(),
            "workdir": os.path.abspath(workdir),
            "title": _title_for(history),
            "turns": _turn_count(history),
            "history": history[-SESSION_MAX_MESSAGES:],
        })
        self._write(rec)
        return rec

    def load(self, session_id: str) -> Optional[Dict[str, Any]]:
        path = self._path(session_id)
        if not path.is_file():
            return None
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            rec.setdefault("history", [])
            return rec
        except (OSError, json.JSONDecodeError):
            return None

    def list(self) -> List[Dict[str, Any]]:
        recs: List[Dict[str, Any]] = []
        for path in self.dir.glob("*.json"):
            rec = self.load(path.stem)
            if rec is not None:
                recs.append(rec)
        recs.sort(key=lambda r: r.get("updated", ""), reverse=True)
        return recs

    def delete(self, session_id: str) -> bool:
        path = self._path(session_id)
        if not path.is_file():
            return False
        try:
            path.unlink()
            return True
        except OSError:
            return False

    def count(self) -> int:
        return len(list(self.dir.glob("*.json")))

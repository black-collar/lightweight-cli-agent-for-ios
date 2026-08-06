"""
memory.py
=========
Long-term memory: past session turns are persisted to a local JSONL file
and retrieved with the same BM25 scoring used for the codebase index, so
future sessions can recall what was asked and answered before.

Storage:  ~/.ioscode/memory/memory.jsonl  (plain text, easy to inspect)
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .index import BM25

MEMORY_PATH = Path.home() / ".ioscode" / "memory" / "memory.jsonl"
LEGACY_MEMORY_PATH = Path.home() / ".cli-agent" / "memory" / "memory.jsonl"
MEMORY_LIMIT = 400
CONTEXT_LIMIT = 3


def _migrate_legacy_memory() -> None:
    """Copy memory from the old ~/.cli-agent/memory dir if missing."""
    try:
        if MEMORY_PATH.is_file() or not LEGACY_MEMORY_PATH.is_file():
            return
        MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        MEMORY_PATH.write_text(LEGACY_MEMORY_PATH.read_text(encoding="utf-8"))
    except OSError:
        pass


class MemoryStore:
    def __init__(self, path: Optional[Path] = None, limit: int = MEMORY_LIMIT) -> None:
        self.path = Path(path) if path else MEMORY_PATH
        if path is None:
            _migrate_legacy_memory()
        self.limit = limit
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def _load(self) -> List[Dict]:
        if not self.path.is_file():
            return []
        try:
            entries = []
            with self.path.open(encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
            return entries
        except Exception:
            return []

    def _append(self, entry: Dict) -> None:
        try:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except OSError:
            return

    def add(self, workdir: str, query: str, response: str) -> None:
        query = (query or "").strip()
        response = (response or "").strip()
        if not query or not response:
            return
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "dir": os.path.abspath(workdir),
            "query": query,
            "response": response[:4_000],
        }
        self._append(entry)
        entries = self._load()
        if len(entries) > self.limit:
            try:
                keep = entries[-self.limit:]
                with self.path.open("w", encoding="utf-8") as fh:
                    for e in keep:
                        fh.write(json.dumps(e) + "\n")
            except OSError:
                pass

    def search(self, query: str, top_k: int = CONTEXT_LIMIT,
               workdir: Optional[str] = None) -> List[Dict]:
        entries = self._load()
        if not entries:
            return []
        if workdir:
            wd = os.path.abspath(workdir)
            entries = [e for e in entries if os.path.abspath(e.get("dir", "")) == wd]
        bm25 = BM25()
        for i, e in enumerate(entries):
            bm25.add_document(str(i), f"{e.get('query', '')}\n{e.get('response', '')}")
        bm25.finalize()
        hits = bm25.search(query, top_k=top_k)
        return [entries[int(h.path)] for h in hits]

    def context_for(self, query: str, top_k: int = CONTEXT_LIMIT,
                    workdir: Optional[str] = None) -> str:
        hits = self.search(query, top_k=top_k, workdir=workdir)
        if not hits:
            return ""
        lines = ["<past-sessions>"]
        for e in hits:
            q = e.get("query", "").replace("\n", " ")[:120]
            r = e.get("response", "").replace("\n", " ")[:200]
            ts = e.get("ts", "?")
            lines.append(f"- [{ts}] {q}  →  {r}")
        lines.append("</past-sessions>")
        return "\n".join(lines)

    def count(self) -> int:
        return len(self._load())

    def recent(self, n: int = 5) -> List[Dict]:
        return self._load()[-n:]

    def clear(self) -> None:
        try:
            if self.path.is_file():
                self.path.unlink()
        except OSError:
            pass

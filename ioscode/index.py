"""
index.py
========
Lightweight local codebase index with BM25 ranked search - pure Python,
no binary dependencies, works on iSH/iPad.

A CodeIndex walks the working directory once (lazily), tokenizes every
text file, and builds an inverted index. The agent can query it with the
search_index tool, and the agent loop auto-injects the top-matching file
snippets into context so it can find things without reading whole files.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

EXCLUDE_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "node_modules", "dist", "build",
    ".mypy_cache", ".pytest_cache", ".tox", ".idea", ".vscode", ".eggs",
    ".ioscode", "htmlcov", ".cache",
}

BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".bmp", ".webp", ".pdf", ".zip",
    ".gz", ".tar", ".bz2", ".7z", ".xz", ".woff", ".woff2", ".ttf", ".otf",
    ".mp3", ".mp4", ".mov", ".exe", ".dll", ".so", ".dylib", ".class", ".o",
    ".a", ".pyc", ".whl", ".egg", ".db", ".sqlite", ".pkl", ".bin", ".lock",
}

MAX_FILE_BYTES = 1_000_000
MAX_FILES = 50_000
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall(text.lower())


@dataclass
class Hit:
    path: str
    score: float
    snippet: str
    line: int = 0


class BM25:
    """Best-match-25 ranked retrieval over small text corpora."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._postings: Dict[str, Dict[int, int]] = {}
        self._doc_lengths: Dict[int, int] = {}
        self._doc_paths: List[str] = []
        self._doc_lines: Dict[int, List[str]] = {}
        self._avgdl = 0.0
        self._idf: Dict[str, float] = {}
        self._finalized = False

    def add_document(self, path: str, text: str) -> None:
        lines = text.splitlines()
        tokens = tokenize(text)
        if not tokens:
            return
        doc_id = len(self._doc_paths)
        self._doc_paths.append(path)
        self._doc_lines[doc_id] = lines
        freqs: Dict[str, int] = {}
        for tok in tokens:
            freqs[tok] = freqs.get(tok, 0) + 1
        self._doc_lengths[doc_id] = len(tokens)
        for term, count in freqs.items():
            self._postings.setdefault(term, {})[doc_id] = count

    def finalize(self) -> None:
        n = len(self._doc_paths)
        self._avgdl = (sum(self._doc_lengths.values()) / n) if n else 0.0
        for term, postings in self._postings.items():
            n_t = len(postings)
            self._idf[term] = math.log(1 + (n - n_t + 0.5) / (n_t + 0.5))
        self._finalized = True

    def _snippet(self, doc_id: int, query_terms: set) -> tuple:
        lines = self._doc_lines.get(doc_id, [])
        if not lines:
            return "", 0
        for i, line in enumerate(lines):
            low = line.lower()
            if any(t in low for t in query_terms):
                start = max(0, i - 2)
                end = min(len(lines), i + 4)
                return "\n".join(lines[start:end]), i + 1
        return "\n".join(lines[:5]), 1

    def search(self, query: str, top_k: int = 8) -> List[Hit]:
        if not self._finalized:
            self.finalize()
        terms = tokenize(query)
        unique = list(dict.fromkeys(terms))
        query_terms = set(unique)
        scores: Dict[int, float] = {}
        for term in unique:
            idf = self._idf.get(term)
            if idf is None:
                continue
            for doc_id, freq in self._postings.get(term, {}).items():
                dl = self._doc_lengths[doc_id]
                denom = freq + self.k1 * (1 - self.b + self.b * dl / max(self._avgdl, 1e-9))
                scores[doc_id] = scores.get(doc_id, 0.0) + idf * (freq * (self.k1 + 1)) / denom

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
        hits: List[Hit] = []
        for doc_id, score in ranked:
            snippet, line = self._snippet(doc_id, query_terms)
            hits.append(Hit(path=self._doc_paths[doc_id], score=round(score, 3),
                            snippet=snippet, line=line))
        return hits

    @property
    def document_count(self) -> int:
        return len(self._doc_paths)


class CodeIndex:
    """Filesystem-backed BM25 index over a working directory."""

    def __init__(self, workdir: str, max_files: int = MAX_FILES) -> None:
        self.workdir = Path(workdir)
        self.max_files = max_files
        self.bm25 = BM25()
        self.built = False
        self.skipped = 0

    @staticmethod
    def _is_binary(path: Path) -> bool:
        return path.suffix.lower() in BINARY_EXTS

    def build(self) -> "CodeIndex":
        self.bm25 = BM25()
        self.skipped = 0
        count = 0
        for root, dirs, files in os.walk(self.workdir):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            for fname in files:
                if count >= self.max_files:
                    self.skipped += 1
                    continue
                fp = Path(root) / fname
                if self._is_binary(fp):
                    continue
                try:
                    size = fp.stat().st_size
                    if size > MAX_FILE_BYTES:
                        self.skipped += 1
                        continue
                    text = fp.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    self.skipped += 1
                    continue
                if not text.strip():
                    continue
                rel = str(fp.relative_to(self.workdir))
                self.bm25.add_document(rel, text)
                count += 1
        self.bm25.finalize()
        self.built = True
        return self

    def search(self, query: str, top_k: int = 8) -> List[Hit]:
        if not self.built:
            self.build()
        return self.bm25.search(query, top_k=top_k)

    def file_count(self) -> int:
        return self.bm25.document_count

    def status(self) -> str:
        if not self.built:
            return "not built"
        note = f" (+{self.skipped} skipped)" if self.skipped else ""
        return f"{self.bm25.document_count} files indexed{note}"


def build_index(workdir: str) -> Optional[CodeIndex]:
    try:
        return CodeIndex(workdir).build()
    except Exception:
        return None

#!/usr/bin/env python3
"""
Corpus parser for the agentic retrieval experiment.

Reads the .md files in data/processed/corpus/ (the ingestion output) and exposes
each document as an object with: parsed provenance front-matter, the Markdown
body, and the pages split on the `## Page N/T` markers that ingestion writes.

No external YAML dependency (the front-matter is flat): a minimal parser, in the
same spirit as extract_pdf.py's load_env(). Used by build_catalog.py (builds the
map) and by the agentic retriever (the read_doc / read_page / grep tools).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = REPO_ROOT / "data" / "processed" / "corpus"

_PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)/(\d+)\s*$", re.MULTILINE)
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


def _coerce(value: str):
    """Convert a front-matter value (raw string) into str/int/None."""
    v = value.strip()
    if v in ("", "null", "~"):
        return None
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return v[1:-1].replace('\\"', '"')
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def parse_frontmatter(text: str):
    """Return (meta: dict, body: str). No front-matter -> ({}, text)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if not line.strip() or ":" not in line:
            continue
        key, raw = line.split(":", 1)
        meta[key.strip()] = _coerce(raw)
    return meta, m.group(2)


@dataclass
class Page:
    num: int
    total: int
    text: str


@dataclass
class Doc:
    doc_id: str          # filename without extension = the handle the agent uses
    path: Path
    meta: dict           # provenance front-matter
    body: str            # markdown after the front-matter

    @property
    def title(self) -> str:
        return self.meta.get("doc_title") or self.doc_id

    @property
    def as_of(self):
        return self.meta.get("as_of")

    @property
    def source_format(self):
        return self.meta.get("source_format")

    @property
    def pages_total(self):
        return self.meta.get("pages_total")

    @property
    def words(self) -> int:
        return len(self.body.split())

    def pages(self) -> "list[Page]":
        """Split the body on the `## Page N/T` markers. No markers -> 1 page."""
        hits = list(_PAGE_RE.finditer(self.body))
        if not hits:
            return [Page(1, 1, self.body.strip())]
        out = []
        for i, mt in enumerate(hits):
            start = mt.end()
            end = hits[i + 1].start() if i + 1 < len(hits) else len(self.body)
            out.append(Page(int(mt.group(1)), int(mt.group(2)), self.body[start:end].strip()))
        return out

    def headers(self) -> "list[str]":
        """Markdown headers of the body, excluding the `## Page N/T` markers."""
        out = []
        for line in self.body.splitlines():
            if line.startswith("#") and not _PAGE_RE.match(line):
                out.append(line.strip())
        return out


def load_doc(path: Path) -> Doc:
    meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    return Doc(doc_id=path.stem, path=path, meta=meta, body=body)


def load_corpus(corpus_dir: Path = CORPUS_DIR) -> "list[Doc]":
    return [load_doc(p) for p in sorted(corpus_dir.glob("*.md"))]


if __name__ == "__main__":
    docs = load_corpus()
    print(f"{len(docs)} docs in {CORPUS_DIR}")
    for d in docs:
        print(f"  {d.doc_id:40s} {str(d.source_format):5s} {len(d.pages()):3d}p "
              f"{d.words:6d}w  as_of={d.as_of}")

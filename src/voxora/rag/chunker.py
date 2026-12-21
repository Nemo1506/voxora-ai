"""Markdown heading-aware chunker with YAML frontmatter parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml


@dataclass(slots=True)
class KBDocument:
    doc_id: str
    title: str
    category: str
    tags: list[str]
    source_path: str
    content: str
    tenant_id: str = "*"


@dataclass(slots=True)
class KBChunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    category: str
    tags: list[str]
    text: str
    source_path: str
    tenant_id: str = "*"
    metadata: dict[str, Any] = field(default_factory=dict)


def parse_markdown_frontmatter(raw: str, fallback_id: str, source_path: str, tenant_id: str = "*") -> KBDocument:
    meta: dict[str, Any] = {}
    body = raw.strip()
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            try:
                loaded = yaml.safe_load(parts[1]) or {}
                if isinstance(loaded, dict):
                    meta = loaded
            except yaml.YAMLError:
                meta = {}
            body = parts[2].strip()

    doc_id = str(meta.get("id") or fallback_id).strip()
    title = str(meta.get("title") or _infer_title(body) or doc_id).strip()
    category = str(meta.get("category") or "general").strip().lower()
    raw_tags = meta.get("tags") or []
    tags = [str(t).strip().lower() for t in raw_tags] if isinstance(raw_tags, list) else []
    return KBDocument(
        doc_id=doc_id,
        title=title,
        category=category,
        tags=tags,
        source_path=source_path,
        content=body,
        tenant_id=tenant_id,
    )


def _infer_title(body: str) -> str:
    for line in body.splitlines():
        m = re.match(r"^#\s+(.+)$", line.strip())
        if m:
            return m.group(1).strip()
    return ""


def chunk_document(doc: KBDocument) -> list[KBChunk]:
    """Split a Markdown document along ## headings so citations stay section-accurate."""
    sections: list[tuple[str, list[str]]] = []
    current_heading = "Overview"
    buf: list[str] = []

    for line in doc.content.splitlines():
        m = re.match(r"^##\s+(.+)$", line.strip())
        if m:
            if buf:
                text = "\n".join(buf).strip()
                if text:
                    sections.append((current_heading, [text]))
                buf = []
            current_heading = m.group(1).strip()
        elif re.match(r"^#\s+", line.strip()):
            continue
        else:
            buf.append(line)

    if buf:
        text = "\n".join(buf).strip()
        if text:
            sections.append((current_heading, [text]))

    if not sections:
        sections.append(("Overview", [doc.content.strip()]))

    chunks: list[KBChunk] = []
    for idx, (heading, parts) in enumerate(sections):
        text = "\n".join(parts).strip()
        if not text:
            continue
        chunks.append(
            KBChunk(
                chunk_id=f"{doc.doc_id}#{idx}",
                doc_id=doc.doc_id,
                title=doc.title,
                section=heading,
                category=doc.category,
                tags=doc.tags,
                text=text,
                source_path=doc.source_path,
                tenant_id=doc.tenant_id,
            )
        )
    return chunks

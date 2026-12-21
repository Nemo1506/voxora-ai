"""Corpus loader and SQLite persistence sync for IT helpdesk KB runbooks."""

from __future__ import annotations

import json
from pathlib import Path

from voxora.domain.models import utc_now_iso
from voxora.rag.chunker import KBDocument, parse_markdown_frontmatter
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.storage.database import Database, json_dumps


def load_kb_corpus(kb_dir: str, db: Database, retriever: HybridRetriever) -> int:
    docs: list[KBDocument] = []
    root = Path(kb_dir)
    if root.exists():
        for path in sorted(root.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            doc = parse_markdown_frontmatter(raw, fallback_id=path.stem, source_path=f"data/kb/{path.name}", tenant_id="*")
            docs.append(doc)
            db.execute(
                """
                INSERT OR REPLACE INTO kb_documents (doc_id, tenant_id, title, category, tags_json, source_path, content, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (doc.doc_id, "*", doc.title, doc.category, json_dumps(doc.tags), doc.source_path, doc.content, utc_now_iso()),
            )

    # Also load any tenant-custom articles created dynamically via API
    custom_rows = db.fetch_all("SELECT doc_id, tenant_id, title, category, tags_json, source_path, content FROM kb_documents WHERE tenant_id != '*'")
    for row in custom_rows:
        try:
            tags = json.loads(row["tags_json"]) if row["tags_json"] else []
        except json.JSONDecodeError:
            tags = []
        docs.append(
            KBDocument(
                doc_id=row["doc_id"],
                title=row["title"],
                category=row["category"],
                tags=tags,
                source_path=row["source_path"],
                content=row["content"],
                tenant_id=row["tenant_id"],
            )
        )

    retriever.index_documents(docs)
    return len(docs)

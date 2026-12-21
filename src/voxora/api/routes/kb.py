"""Knowledge Base browser, Hybrid RAG score inspector, and live document ingestion routes."""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, File, Form, UploadFile

from voxora.api.deps import AppContainer, get_container, get_current_user, require_role
from voxora.api.schemas import KBIngestRequest, KBSearchRequest
from voxora.domain.exceptions import ValidationError
from voxora.domain.models import AuthenticatedUser, Role, utc_now_iso
from voxora.rag.chunker import KBDocument
from voxora.rag.document_loader import extract_text_from_upload
from voxora.storage.database import json_dumps

router = APIRouter(prefix="/api/v1/kb", tags=["kb"])


@router.get("")
def list_kb(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    docs = container.retriever.list_documents(user.tenant_id)
    return {
        "documents": [
            {
                "doc_id": d.doc_id,
                "title": d.title,
                "category": d.category,
                "tags": d.tags,
                "source_path": d.source_path,
                "tenant_scope": "global" if d.tenant_id == "*" else d.tenant_id,
                "excerpt": d.content[:240],
                "content": d.content,
            }
            for d in docs
        ]
    }


@router.post("/search")
def search_kb(
    req: KBSearchRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    t0 = time.perf_counter()
    hits = container.retriever.search(req.query, top_k=req.top_k, tenant_id=user.tenant_id, category=req.category)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return {
        "query": req.query,
        "latency_ms": latency_ms,
        "algorithm": "Okapi BM25 + Sublinear TF-IDF Cosine (bigrams) fused with RRF (k=60)",
        "hits": [h.to_dict() for h in hits],
    }


@router.post("")
def ingest_kb_doc(
    req: KBIngestRequest,
    user: AuthenticatedUser = Depends(require_role(Role.SUPERVISOR)),
    container: AppContainer = Depends(get_container),
) -> dict:
    tags = [t.strip().lower() for t in req.tags if t.strip()]
    source_path = f"tenant/{user.tenant_id}/{req.doc_id}.md"
    doc = KBDocument(
        doc_id=req.doc_id,
        title=req.title,
        category=req.category.lower(),
        tags=tags,
        source_path=source_path,
        content=req.content,
        tenant_id=user.tenant_id,
    )
    container.db.execute(
        """
        INSERT OR REPLACE INTO kb_documents (doc_id, tenant_id, title, category, tags_json, source_path, content, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (doc.doc_id, user.tenant_id, doc.title, doc.category, json_dumps(tags), source_path, doc.content, utc_now_iso()),
    )
    container.retriever.upsert_document(doc)
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="kb.ingest",
        resource=doc.doc_id,
        risk_tier="low",
        outcome="allowed",
        details={"title": doc.title, "category": doc.category},
    )
    return {"status": "indexed", "doc_id": doc.doc_id, "title": doc.title}


@router.post("/upload")
async def upload_kb_document(
    file: UploadFile = File(...),
    category: str = Form(default="policy"),
    tags: str = Form(default=""),
    user: AuthenticatedUser = Depends(require_role(Role.SUPERVISOR)),
    container: AppContainer = Depends(get_container),
) -> dict:
    """Upload a PDF, DOCX, Markdown, or TXT policy file, extract text, chunk & index live."""
    filename = file.filename or "policy.txt"
    if not filename.lower().endswith((".pdf", ".docx", ".md", ".txt")):
        raise ValidationError("Only .pdf, .docx, .md, and .txt files are supported.")
    raw_bytes = await file.read()
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise ValidationError("Uploaded file exceeds 5 MB limit.")
    extracted = extract_text_from_upload(filename, raw_bytes)
    if len(extracted) < 10:
        raise ValidationError("Could not extract sufficient readable text from document.")

    stem = re.sub(r"[^a-z0-9-]+", "-", filename.rsplit(".", 1)[0].lower()).strip("-") or "policy"
    doc_id = f"{stem}"[:60]
    title = filename.rsplit(".", 1)[0].replace("-", " ").replace("_", " ").title()
    tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
    source_path = f"upload/{user.tenant_id}/{filename}"
    doc = KBDocument(
        doc_id=doc_id,
        title=title,
        category=category.lower(),
        tags=tag_list,
        source_path=source_path,
        content=extracted,
        tenant_id=user.tenant_id,
    )
    container.db.execute(
        """
        INSERT OR REPLACE INTO kb_documents (doc_id, tenant_id, title, category, tags_json, source_path, content, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (doc.doc_id, user.tenant_id, doc.title, doc.category, json_dumps(tag_list), source_path, doc.content, utc_now_iso()),
    )
    container.retriever.upsert_document(doc)
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="kb.upload",
        resource=doc.doc_id,
        risk_tier="low",
        outcome="allowed",
        details={"filename": filename, "bytes": len(raw_bytes), "chars_extracted": len(extracted)},
    )
    return {
        "status": "indexed",
        "doc_id": doc.doc_id,
        "title": doc.title,
        "filename": filename,
        "chars_extracted": len(extracted),
        "vector_backend": container.vector_store.backend_name,
    }

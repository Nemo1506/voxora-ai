"""Pure-Python document text extractor for PDF, DOCX, Markdown & TXT RAG uploads."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile


def extract_text_from_upload(filename: str, content: bytes) -> str:
    """Extract readable plain text from .pdf, .docx, .md, or .txt bytes."""
    low = filename.lower()
    if low.endswith(".docx"):
        return _extract_docx(content)
    if low.endswith(".pdf"):
        return _extract_pdf(content)
    return content.decode("utf-8", errors="ignore").strip()


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml_bytes = zf.read("word/document.xml")
    except Exception as exc:
        raise ValueError(f"Invalid DOCX archive: {exc}") from exc

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "p":
            texts = [t.text for t in elem.iter() if t.tag.split("}")[-1] == "t" and t.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
    return "\n\n".join(paragraphs).strip()


def _extract_pdf(data: bytes) -> str:
    # Prefer pypdf if installed in production environments
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()
    except ImportError:
        pass

    # Lightweight zero-dependency fallback for uncompressed text PDFs
    raw = data.decode("latin-1", errors="ignore")
    chunks = re.findall(r"\(([^()]{3,300})\)\s*Tj", raw)
    if chunks:
        cleaned = [c.replace("\\(", "(").replace("\\)", ")").replace("\\n", " ") for c in chunks]
        return " ".join(cleaned).strip()
    # Fallback: extract long printable ASCII spans
    printable = re.findall(r"[A-Za-z0-9][A-Za-z0-9 ,.;:!?'-]{16,}", raw)
    return " ".join(p.strip() for p in printable if not p.startswith("/"))[:12000].strip()

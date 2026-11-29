"""Document ingestion + lexical (BM25) retrieval. No embeddings: retrieval is keyword-based and
deliberately conservative; callers must treat an empty result as "the knowledge base does not know"."""
import io
import math
import re
from collections import Counter

from .models import KnowledgeChunk, KnowledgeDocument
from .nlp import tokens

CHUNK_CHARS = 700
MIN_SCORE = 1.2


def extract_text(path_or_file, kind):
    if kind == "pdf":
        from pypdf import PdfReader
        r = PdfReader(path_or_file)
        return "\n\n".join((p.extract_text() or "") for p in r.pages)
    if kind == "docx":
        import docx
        d = docx.Document(path_or_file)
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    data = path_or_file.read() if hasattr(path_or_file, "read") else open(path_or_file, "rb").read()
    for enc in ("utf-8", "utf-16", "cp1256", "latin-1"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return ""


def chunk_text(text):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if len(p) > CHUNK_CHARS * 1.5:                      # split long paragraphs on sentences
            sents = re.split(r"(?<=[.!?؟])\s+", p)
        else:
            sents = [p]
        for s in sents:
            if len(cur) + len(s) + 1 > CHUNK_CHARS and cur:
                chunks.append(cur.strip())
                cur = ""
            cur += s + "\n"
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def ingest(doc: KnowledgeDocument, text: str):
    doc.chunks.all().delete()
    chunks = chunk_text(text)
    KnowledgeChunk.objects.bulk_create([KnowledgeChunk(document=doc, organization=doc.organization, index=i, text=c)
                                        for i, c in enumerate(chunks)])
    doc.chunk_count, doc.char_count = len(chunks), len(text)
    doc.status = "ready" if chunks else "failed"
    doc.error = "" if chunks else "No extractable text found (scanned PDFs need OCR, which is not implemented)"
    doc.save()


def search(org, query, k=3):
    """BM25 over the org's chunks. Returns [(score, chunk)] above MIN_SCORE, best first."""
    q = [t for t in set(tokens(query))]
    if not q:
        return []
    chunks = list(KnowledgeChunk.objects.filter(organization=org, document__status="ready").select_related("document"))
    if not chunks:
        return []
    docs = [Counter(tokens(c.text)) for c in chunks]
    N = len(chunks)
    avg = sum(sum(d.values()) for d in docs) / N or 1
    df = Counter()
    for d in docs:
        for t in q:
            if t in d:
                df[t] += 1
    res = []
    for c, d in zip(chunks, docs):
        dl = sum(d.values())
        score, matched = 0.0, 0
        for t in q:
            f = d.get(t, 0)
            if not f:
                continue
            matched += 1
            idf = math.log(1 + (N + 1.0) / (df[t] + 0.5))
            score += idf * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * dl / avg))
        need = 1 if len(q) <= 2 else 2
        if score >= MIN_SCORE and matched >= need:
            res.append((score, c))
    res.sort(key=lambda x: -x[0])
    return res[:k]

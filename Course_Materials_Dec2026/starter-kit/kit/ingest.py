"""Ingestion pipeline with quality gates (Day 2, Chapter 11 made real).

Each document is a .md/.txt file with an optional front-matter header:

    ---
    title: Annual Leave Policy
    owner: HR
    status: approved          # only approved/published documents are indexed
    access: internal          # public | internal | restricted  (drives RBAC filtering)
    reviewed: 2024-01-15
    review_due: 2027-01-15    # past-due documents are skipped and reported
    ---
    ## Section heading
    Body text...

Re-running ingestion is safe: unchanged documents are skipped, changed ones are
re-embedded, and documents removed from the folder are removed from the index.

Run:  python -m kit.ingest
"""
import datetime as dt
import hashlib
import re
import sys
from pathlib import Path

import chromadb

from .config import load_config
from .llm import LLMClient

ALLOWED_STATUS = {"approved", "published"}


def parse_document(path):
    raw = Path(path).read_text(encoding="utf-8")
    meta, body = {}, raw
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.split("#", 1)[0].strip()
        body = m.group(2)
    meta.setdefault("title", Path(path).stem.replace("_", " ").title())
    meta.setdefault("status", "approved")
    meta.setdefault("access", "public")
    meta.setdefault("owner", "unassigned")
    return meta, body.strip()


def split_sections(body):
    """Split at markdown headings so chunks follow the document's own structure."""
    parts = re.split(r"(?m)^(#{1,3}\s+.+)$", body)
    sections, heading = [], "Overview"
    if parts[0].strip():
        sections.append((heading, parts[0].strip()))
    for i in range(1, len(parts), 2):
        heading = parts[i].lstrip("#").strip()
        text = parts[i + 1].strip() if i + 1 < len(parts) else ""
        if text:
            sections.append((heading, text))
    return sections


def chunk_text(text, size, overlap):
    """Paragraph/sentence-aware chunking with overlap; never cuts mid-sentence if avoidable."""
    sentences = re.split(r"(?<=[.!?])\s+", text.replace("\n", " ").strip())
    chunks, current = [], ""
    for s in sentences:
        if current and len(current) + len(s) + 1 > size:
            chunks.append(current.strip())
            tail = current[-overlap:]
            cut = tail.find(". ")
            current = (tail[cut + 2:] if cut >= 0 else tail) + " " + s
        else:
            current = f"{current} {s}" if current else s
    if current.strip():
        chunks.append(current.strip())
    return chunks


def quality_gate(meta, today=None):
    today = today or dt.date.today()
    if meta.get("status", "").lower() not in ALLOWED_STATUS:
        return f"status '{meta.get('status')}' is not approved/published"
    due = meta.get("review_due")
    if due:
        try:
            if dt.date.fromisoformat(due) < today:
                return f"review overdue since {due}"
        except ValueError:
            return f"invalid review_due '{due}'"
    if meta.get("access") not in {"public", "internal", "restricted"}:
        return f"unknown access level '{meta.get('access')}'"
    return None


def get_collection(cfg):
    client = chromadb.PersistentClient(path=cfg["chroma_path"])
    # Cosine space: similarity = 1 - distance, so thresholds mean what they say.
    return client.get_or_create_collection(
        name=cfg["collection"],
        metadata={"hnsw:space": "cosine", "embed_model": cfg["embed_model"]},
    )


def ingest(cfg=None, verbose=True):
    cfg = cfg or load_config()
    llm = LLMClient(cfg)
    col = get_collection(cfg)
    report = {"indexed": [], "unchanged": [], "skipped": [], "removed": [], "chunks": 0}

    files = sorted(p for p in Path(cfg["docs_path"]).glob("*") if p.suffix.lower() in {".md", ".txt"})
    seen_sources = set()
    for path in files:
        meta, body = parse_document(path)
        source = path.name
        reason = quality_gate(meta)
        if reason:
            report["skipped"].append({"source": source, "reason": reason})
            existing = col.get(where={"source": source}, include=[])
            if existing["ids"]:
                col.delete(ids=existing["ids"])
                report["removed"].append(source)
            continue
        seen_sources.add(source)
        doc_hash = hashlib.sha256((str(sorted(meta.items())) + body).encode()).hexdigest()[:16]
        existing = col.get(where={"source": source}, include=["metadatas"])
        if existing["ids"] and all(m.get("doc_hash") == doc_hash for m in existing["metadatas"]):
            report["unchanged"].append(source)
            continue
        if existing["ids"]:
            col.delete(ids=existing["ids"])  # stale version out before new version in

        ids, docs, metas = [], [], []
        for s_idx, (heading, text) in enumerate(split_sections(body)):
            for c_idx, chunk in enumerate(chunk_text(text, cfg["chunk_chars"], cfg["chunk_overlap_chars"])):
                ids.append(f"{source}::{s_idx}::{c_idx}")
                # The title and heading travel with the text so the chunk is self-contained.
                docs.append(f"{meta['title']} - {heading}: {chunk}")
                metas.append({
                    "source": source, "title": meta["title"], "section": heading,
                    "owner": meta["owner"], "access": meta["access"],
                    "reviewed": meta.get("reviewed", ""), "doc_hash": doc_hash,
                })
        if not ids:
            report["skipped"].append({"source": source, "reason": "empty document"})
            continue
        vectors = llm.embed_documents(docs)
        col.upsert(ids=ids, documents=docs, metadatas=metas, embeddings=vectors)
        report["indexed"].append(source)
        report["chunks"] += len(ids)

    # Documents deleted from the folder must leave the index too.
    all_meta = col.get(include=["metadatas"])
    orphan_ids = [i for i, m in zip(all_meta["ids"], all_meta["metadatas"])
                  if m.get("source") not in seen_sources]
    if orphan_ids:
        col.delete(ids=orphan_ids)
        report["removed"].extend(sorted({m["source"] for i, m in zip(all_meta["ids"], all_meta["metadatas"]) if i in set(orphan_ids)}))

    report["total_chunks_in_index"] = col.count()
    if verbose:
        print(f"Indexed:   {report['indexed']}  ({report['chunks']} chunks)")
        print(f"Unchanged: {report['unchanged']}")
        for s in report["skipped"]:
            print(f"Skipped:   {s['source']}  -> {s['reason']}")
        if report["removed"]:
            print(f"Removed:   {report['removed']}")
        print(f"Index now holds {report['total_chunks_in_index']} chunks in '{cfg['collection']}'")
    return report


if __name__ == "__main__":
    ingest()
    sys.exit(0)

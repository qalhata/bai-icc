"""Retrieval: embed the query with the SAME model, filter by the caller's access level,
and drop passages below the similarity threshold (the 'know when you don't know' gate)."""
from .ingest import get_collection


class Retriever:
    def __init__(self, cfg, llm):
        self.cfg = cfg
        self.llm = llm
        self.col = get_collection(cfg)

    def search(self, query, access_levels, top_k=None):
        """Returns (kept, considered): passages above the threshold, and everything retrieved."""
        top_k = top_k or self.cfg["top_k"]
        count = self.col.count()
        if count == 0 or top_k < 1:
            return [], []
        qvec = self.llm.embed_query(query)
        where = {"access": {"$in": list(access_levels)}}
        res = self.col.query(
            query_embeddings=[qvec], n_results=min(top_k, count), where=where,
            include=["documents", "metadatas", "distances"],
        )
        passages = []
        for pid, doc, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
            sim = 1.0 - dist  # cosine space
            passages.append({"id": pid, "text": doc, "similarity": round(sim, 3),
                             "title": meta.get("title"), "section": meta.get("section"),
                             "source": meta.get("source"), "access": meta.get("access")})
        kept = [p for p in passages if p["similarity"] >= self.cfg["min_similarity"]]
        return kept, passages

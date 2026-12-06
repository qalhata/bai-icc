"""AI service layer. The ONLY module that knows about Ollama.

Swap providers by replacing this class; nothing else changes (the Day 1 separation test).
"""
import time

import ollama


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self.client = ollama.Client(host=cfg["ollama_host"], timeout=cfg["llm_timeout_seconds"])

    # nomic-embed-text was trained with task prefixes; using them improves retrieval.
    def embed_documents(self, texts):
        return self._embed([f"search_document: {t}" for t in texts])

    def embed_query(self, text):
        return self._embed([f"search_query: {text}"])[0]

    def _embed(self, inputs):
        try:
            res = self.client.embed(model=self.cfg["embed_model"], input=inputs)
        except Exception as exc:  # network, model missing, timeout
            raise LLMError(f"embedding failed: {exc}") from exc
        vectors = res["embeddings"]
        if not vectors or not all(vectors):
            raise LLMError("embedding returned no vectors")
        return vectors

    def chat(self, messages, model=None, temperature=None, num_predict=400, retries=1):
        """Returns dict(text, prompt_tokens, output_tokens, latency_ms, model)."""
        model = model or self.cfg["chat_model"]
        options = {
            "temperature": self.cfg["temperature"] if temperature is None else temperature,
            # Set the context window explicitly: Ollama's runtime default can be far
            # smaller than the model's maximum, and overflow is truncated silently.
            "num_ctx": self.cfg["num_ctx"],
            "num_predict": num_predict,
        }
        last = None
        for attempt in range(retries + 1):
            start = time.time()
            try:
                res = self.client.chat(model=model, messages=messages, options=options)
                return {
                    "text": res["message"]["content"],
                    "prompt_tokens": res.get("prompt_eval_count") or 0,
                    "output_tokens": res.get("eval_count") or 0,
                    "latency_ms": int((time.time() - start) * 1000),
                    "model": model,
                }
            except Exception as exc:
                last = exc
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
        raise LLMError(f"chat failed after {retries + 1} attempt(s): {last}")

    def health(self):
        try:
            names = {m.model for m in self.client.list().models}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        need = [self.cfg["chat_model"], self.cfg["embed_model"]]
        missing = [n for n in need if n not in names and f"{n}:latest" not in names]
        return {"ok": not missing, "missing_models": missing}

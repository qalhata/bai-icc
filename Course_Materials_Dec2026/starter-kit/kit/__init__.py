"""Course starter kit: a small, local, production-shaped RAG assistant.

Layers (same separation taught on Day 1):
  config.py       what changes (models, thresholds, prompts)  -> config.json + env vars
  llm.py          AI service layer (the only module that talks to Ollama)
  ingest.py       data layer: documents -> chunks -> embeddings -> ChromaDB, with quality gates
  retriever.py    data layer: query -> filtered, thresholded passages
  security.py     input validation, RBAC, output filtering
  memory.py       per user+session conversation memory
  telemetry.py    structured JSONL logs, metrics, feedback
  orchestrator.py application logic: the request pipeline
  evaluate.py     golden-dataset regression gate
"""

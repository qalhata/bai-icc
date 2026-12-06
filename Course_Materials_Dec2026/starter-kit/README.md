# Course Starter Kit: your Monday-morning assistant

Everything you built across Notebooks 1-9, consolidated into one small service you can run,
change and show to colleagues next week. It runs on the same local stack as the course
(Ollama + ChromaDB, no API keys, no data leaves the machine) and needs **no new packages**:
only `ollama` and `chromadb`, which the course environment already has.

```
starter-kit/
  config.json          what changes: models, thresholds, prompt, roles, alert limits
  kit/llm.py           AI service layer (the only file that talks to Ollama)          NB1, NB2
  kit/ingest.py        documents -> chunks -> embeddings, with quality gates         NB3, NB5, Ch11
  kit/retriever.py     access-filtered, thresholded semantic search                  NB3, NB5
  kit/security.py      injection checks, PII redaction, RBAC + daily token budgets   NB2, NB7
  kit/memory.py        per user + session memory, with a forget() hook              NB4, NB5, NB9
  kit/orchestrator.py  the request pipeline, cache, circuit breaker                 NB6, NB7
  kit/telemetry.py     JSONL logs (PII-redacted), metrics, alerts, feedback          NB9
  kit/evaluate.py      golden-dataset regression gate (exit code 1 on failure)       NB9
  server.py            web server (standard library only) + JSON API
  ui/index.html        accessible chat UI: sources, feedback, "talk to a person"
  ui/dashboard.html    operations dashboard: infrastructure / application / AI quality
  data/docs/           your documents (sample council policies included)
  eval/golden.jsonl    your test questions (answer, refuse, injection, access cases)
  ops/                 Dockerfile + docker-compose templates (not tested on the course VM)
```

## Run it (5 minutes)

Use the same Python as the course kernel `bai-icc` (on the course VM: `C:\Course\bai-icc\Scripts\python.exe`).

```powershell
cd C:\Course\starter-kit
ollama pull llama3.2:3b; ollama pull nomic-embed-text; ollama pull mistral
python -m kit.ingest          # index data/docs (re-run any time; it only re-embeds what changed)
python -m kit.evaluate        # golden-set gate: prints PASS/FAIL per case and writes eval/report-*.json
python server.py              # open http://127.0.0.1:8080  and  http://127.0.0.1:8080/dashboard
```

The sample documents deliberately include a **draft** (`DRAFT_parking_fees_2027.md`) and an
**overdue** policy (`old_waste_policy_2019.md`). Ingestion skips both and says why: that is the
data-quality gate from Day 2, Chapter 11, working for you.

## Make it yours (in this order)

1. **Documents.** Replace `data/docs/*.md` with 10-30 of your own approved documents. Add the
   front-matter header (title, owner, status, access, reviewed, review_due). Every document
   needs a named owner: that is who fixes it when the bot gets it wrong.
2. **Golden set.** Rewrite `eval/golden.jsonl` with 20-50 real questions your team is asked,
   the document that answers each one, and a few phrases the answer must contain. Keep the
   refuse / injection / access cases. Ask a subject-matter expert to check them.
3. **Prompt and scope.** Edit `system_prompt` in `config.json`. Keep the three load-bearing
   rules: answer only from the passages, cite them, and say the refusal sentence when the
   answer is not there.
4. **Threshold.** Run `python -m kit.evaluate` and look at `top_similarity` in
   `logs/interactions.jsonl`. Raise `min_similarity` until out-of-scope questions are refused,
   lower it if real questions are refused. Re-run the gate after every change.
5. **Roles.** Map `roles` to your real user groups and tag documents `public` / `internal` /
   `restricted`. Retrieval is filtered by role, so a user cannot retrieve what they may not see.
6. **Model.** Try `KIT_CHAT_MODEL=mistral` or `qwen2.5:3b` and re-run the gate. Pick the
   smallest model that passes.

Any `config.json` key can be overridden with an environment variable `KIT_<KEY>`, for example
`KIT_CHAT_MODEL=mistral` or `KIT_MIN_SIMILARITY=0.6`.

## Operate it

| Signal | Where | Act when |
|---|---|---|
| Model server / vector store up | `/api/health`, dashboard | any check is not OK |
| p95 latency | `/api/metrics`, `/metrics` (Prometheus) | above `alert_thresholds.p95_latency_ms` |
| Error rate, circuit breaker | dashboard | > 5 %, or breaker `open` |
| Refusal rate | dashboard | rising week on week: a knowledge gap or retrieval drift |
| Avg top similarity | dashboard | falling: new kinds of questions, or a stale index |
| Negative feedback | dashboard, `logs/feedback.jsonl` | > 30 %: read the conversations, fix docs/prompt, add golden cases |
| Golden-set gate | `python -m kit.evaluate` | any FAIL blocks the change |

Weekly 30-minute review: read 20 logged conversations (PII is redacted), every thumbs-down,
and every refusal; turn each real failure into a golden-set case; fix the document or the
prompt; re-run the gate; ship.

## Honest limits (read before showing anyone)

- `user_id` and `role` come from the browser so the course can demo RBAC. In production they
  must come from your identity provider (SSO or reverse-proxy headers).
- The injection and PII checks are regular expressions. They catch the common cases and miss
  creative ones. Least-privilege retrieval and the grounding prompt are the stronger controls.
- Memory is in-process and lost on restart; the response cache is per process. Fine for a
  pilot with one server; add a shared store before scaling out.
- The server is single-machine and has no TLS. Put it behind your organisation's gateway.
- Answers are probabilistic. Measure them with the golden set; do not trust a demo.
- A data protection impact assessment is needed before real personal data goes near it.

# Course starter kit - container image (template; not built or tested on the course VM)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Pin versions from requirements-vm-tested.txt in your own copy before production use.
RUN pip install --no-cache-dir ollama chromadb

COPY kit/ ./kit/
COPY ui/ ./ui/
COPY eval/golden.jsonl ./eval/golden.jsonl
COPY server.py config.json ./

RUN useradd -m -r appuser && mkdir -p /app/data /app/logs && chown -R appuser:appuser /app
USER appuser

# Inside a container the server must listen on all interfaces; keep the port private
# behind your reverse proxy / gateway.
ENV KIT_HOST=0.0.0.0 KIT_PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4).status==200 else 1)"
CMD ["python", "server.py"]

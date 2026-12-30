ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}
# WITH_EMBEDDINGS=1 adds sentence-transformers (about 1 GB) for search by meaning.
ARG WITH_EMBEDDINGS=0
WORKDIR /srv/backend
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$WITH_EMBEDDINGS" = "1" ]; then \
      pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
      && pip install --no-cache-dir -r requirements-embeddings.txt ; fi
COPY . .
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 FORGE_DATA_DIR=/data FORGE_KNOWLEDGE_DIR=/srv/knowledge_base HF_HOME=/data/huggingface
EXPOSE 8000
# One worker on purpose: running agents and open terminals live in this process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

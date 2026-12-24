FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY services/api/requirements.txt /app/services/api/requirements.txt
COPY packages/shared/python /app/packages/shared/python

RUN cd /app/services/api && uv pip install --system -r requirements.txt
# requirements.txt is an exported runtime snapshot and currently omits these
# project dependencies; install them explicitly for the API runtime.
RUN uv pip install --system \
    "celery>=5.7.0" \
    "flower>=2.2.0" \
    "qdrant-client>=1.20.0" \
    "openai>=3.65.0" \
    "langgraph>=1.2.25" \
    "langchain-mcp-adapters==0.3.0" \
    "mcp==1.30.0" \
    "markitdown[pdf]>=0.1.10"

COPY services/api /app/services/api

WORKDIR /app/services/api

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

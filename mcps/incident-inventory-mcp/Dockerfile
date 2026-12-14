FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY incident_inventory_mcp ./incident_inventory_mcp
RUN pip install --no-cache-dir .
EXPOSE 8080
CMD ["nexova-incident-inventory-mcp"]

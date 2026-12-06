# Aprendiendo RAG para SDR — Fase 1

## Objetivo de esta fase

Preparar la información comercial de Nexova para que una futura búsqueda pueda
encontrar fragmentos relevantes antes de responder. Esta fase solo prepara e
indexa la información: todavía no crea una API de preguntas ni una interfaz.

## Conceptos

- **Documento fuente:** información aprobada por el equipo, en este caso los
  Markdown de `docs/company/knowledge-base/`.
- **Fragmento (chunk):** unidad pequeña y coherente del documento. Se separa por
  títulos, párrafos o elementos de lista, no cortando frases arbitrariamente.
- **Embedding:** lista de 1024 números que representa el significado de un
  fragmento. Se obtiene usando exclusivamente el ID configurado en
  `EMBEDDING_MODEL`; no se reutiliza `GENERATION_MODEL`.
- **Qdrant:** almacén que conserva los vectores y sus textos para poder buscar
  fragmentos similares más adelante.
- **Payload:** metadatos guardados junto al vector: documento de origen,
  sección y texto del fragmento.

## Qué quedó implementado

1. `app.knowledge_base.documents` carga todos los Markdown de la carpeta de
   conocimiento y crea al menos tres fragmentos por documento. Cada fragmento
   conserva su nombre de archivo, sección y texto, con un identificador
   determinista.
2. `app.knowledge_base.embedding.embed(text)` solicita un embedding al modelo
   dedicado y valida que tenga 1024 dimensiones.
3. `app.knowledge_base.indexing.setup()` crea `nexova_knowledge` si falta,
   comprueba su configuración y sincroniza los fragmentos. Si el contenido no
   cambió, no vuelve a llamar al servicio de embeddings.
4. Se configuró la URL interna de Qdrant para el backend en Docker
   (`http://qdrant:6333`). En el host, el indexador usa por defecto
   `http://localhost:6333`.

## Cómo ejecutarlo

Con Qdrant iniciado, desde la raíz del repositorio:

```powershell
docker compose up -d qdrant
Set-Location services/api
uv run --env-file ..\..\.env python -m app.knowledge_base
```

El comando carga las variables del archivo local sin mostrarlas en pantalla.
El archivo `.env` contiene información confidencial: no lo compartas ni lo
incluyas en Git.

## Validación automatizada

Las pruebas focalizadas usan un cliente Qdrant falso y embeddings/generación
simulados. Comprueban la cobertura de las cuatro fuentes, el filtrado por
puntuación, la separación entre recuperación y generación, el uso del modelo de
generación, la idempotencia y el tratamiento del contexto insuficiente. No
consumen créditos ni requieren conexión real a Qdrant o al proveedor de modelos.

La sintaxis de los siete archivos Python pasó y la validación aislada del parser
produjo 14 fragmentos a partir de las cuatro fuentes. La usuaria ejecutó el
indexador y confirmó que informó 14 fragmentos en `nexova_knowledge`. La prueba
focalizada se ejecutó con `uv run --directory services\api --group dev pytest
..\..\tests\pipelines\test_rag.py -q`: **8 passed**. No se leyó el `.env`.

## Fase 2: recuperación y generación

`retrieve()` consulta Qdrant usando el embedding de la pregunta y filtra por
puntuación mínima. La calibración inicial usó tres preguntas con información en
las fuentes y una pregunta sin respuesta: el menor primer resultado pertinente
fue `0.461` y el mayor resultado para la pregunta sin respuesta fue `0.194`.
Se fijó provisionalmente `min_score=0.4` y un máximo de tres fragmentos, en línea
con la métrica Recall@3 prevista para la Fase 6. Estos valores deben revisarse
con el conjunto de evaluación antes de considerarlos definitivos.

`generate_answer()` usa únicamente los fragmentos recuperados y llama siempre
al modelo de generación, incluso si no hay contexto suficiente. En ese caso,
debe indicar la limitación en lugar de completar con conocimiento externo o
inventar condiciones comerciales. `query()` coordina estas dos funciones.

## Siguientes fases

- Fase 3: endpoint FastAPI protegido por JWT, `POST /api/knowledge/query`,
  con petición `{"question": "..."}` y respuesta `{"answer": "..."}`.
- Fase 4: interfaz mínima de consulta en el backoffice existente.
- Fase 5: completar y ejecutar las pruebas unitarias del pipeline.
- Fase 6: evaluar el retrieval con al menos ocho preguntas y medir Recall@3.
- Fase 7: documentar el diseño técnico completo en `docs/rag/rag-design.md`.

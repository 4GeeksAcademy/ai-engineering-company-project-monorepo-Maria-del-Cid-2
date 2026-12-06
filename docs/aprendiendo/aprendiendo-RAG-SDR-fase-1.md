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

Las pruebas focalizadas usan un cliente Qdrant falso y un embedding simulado.
Comprueban la cobertura de las cuatro fuentes, la separación entre el modelo de
embeddings y el de generación, la dimensión, el payload exacto, la idempotencia
y la eliminación de fragmentos obsoletos. No consumen créditos ni requieren
conexión real a Qdrant o al proveedor de modelos.

La sintaxis de los siete archivos Python pasó y la validación aislada del parser
produjo 14 fragmentos a partir de las cuatro fuentes. No se pudo ejecutar pytest:
la política de la organización bloqueó el intérprete de `services/api/.venv`, y
los intérpretes alternativos disponibles no tienen `qdrant-client` ni `openai`.
La suite y la indexación real quedan pendientes. La indexación debe ejecutarse
localmente con el `.env` confidencial y Qdrant en marcha.

## Siguientes fases

- Fase 2: recuperación semántica y umbral de relevancia.
- Fase 3: endpoint de consulta y respuesta con el modelo de generación.
- Fase 4: políticas comerciales y límites de respuesta.
- Fase 5: interfaz SDR.
- Fase 6: conjunto de evaluación.
- Fase 7: validación final y documentación del sistema completo.

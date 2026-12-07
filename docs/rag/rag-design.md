# Diseno tecnico del sistema RAG de Nexova

## Proposito y alcance

Este documento describe la arquitectura implementada para consultar la base
de conocimiento comercial de Nexova desde el backoffice. La solucion combina
recuperacion semantica en Qdrant con generacion de respuestas mediante un LLM.
La respuesta se limita a la informacion recuperada de las fuentes aprobadas.

## Arquitectura general

El sistema se compone de cuatro areas:

1. **Fuentes**: documentos Markdown en
   [`docs/company/knowledge-base/`](../../docs/company/knowledge-base/).
2. **API y pipeline RAG**: carga y divide las fuentes, las indexa en Qdrant,
   recupera los fragmentos relevantes y genera una respuesta.
3. **Almacenamiento vectorial**: la coleccion `nexova_knowledge` en Qdrant.
4. **Interfaz**: la pagina protegida «Nexova Responde» del backoffice.

Flujo de una consulta:

```text
Usuario
  -> pagina /knowledge
  -> cliente autenticado del backoffice
  -> POST /api/knowledge/query
  -> validacion JWT y del cuerpo
  -> pipeline.query()
      -> retrieval.retrieve()
          -> embedding.embed()
          -> busqueda top-3 en Qdrant
      -> generation.generate_answer()
  -> {"answer": "..."}
  -> respuesta en la interfaz
```

La indexacion de documentos es un proceso separado del flujo de consulta y se
ejecuta explicitamente mediante `python -m app.knowledge_base` desde
`services/api`.

## Estructura relevante

```text
docs/
  company/knowledge-base/       Fuentes comerciales en Markdown
  rag/rag-design.md             Este documento
data/
  eval/test-queries.json        Preguntas y chunks esperados de evaluacion
services/api/app/
  knowledge_base/               Pipeline, indexacion y router FastAPI
  main.py                        Registro del router
uis/backoffice/talent-pipeline-tracker/
  app/knowledge/page.tsx         Pagina Nexova Responde
  lib/knowledge-api.ts           Cliente de consulta autenticado
```

## Chunking y fuentes

`documents.load_chunks()` carga los archivos `*.md` de la carpeta de fuentes y
produce objetos `KnowledgeChunk` con ID, documento de origen, seccion y texto.
El proceso:

- reconoce encabezados Markdown y los usa para determinar la seccion;
- separa parrafos y elementos de lista en bloques;
- conserva el titulo y la seccion en el texto de cada fragmento;
- exige al menos tres fragmentos por documento.

El conteo verificado con las cuatro fuentes actuales es de 14 fragmentos:

| Documento | Fragmentos |
|---|---:|
| `nexova-hiring-process-sla.es.md` | 3 |
| `nexova-objection-handling.es.md` | 3 |
| `nexova-pricing-model.es.md` | 3 |
| `nexova-service-lines.es.md` | 5 |
| **Total** | **14** |

Estos conteos describen las fuentes comprobadas; cambiar el contenido puede
cambiar el numero de fragmentos.

## Modelos y vectores

Los modelos se configuran mediante variables distintas. `EMBEDDING_MODEL` se
usa exclusivamente para crear vectores y `GENERATION_MODEL` para redactar
respuestas. El codigo rechaza que ambos IDs sean iguales.

| Uso | Variable | ID configurado |
|---|---|---|
| Embeddings | `EMBEDDING_MODEL` | `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` |
| Generacion | `GENERATION_MODEL` | `madrid-spain/openrouter/deepseek/deepseek-v4-flash` |

Ambos usan el cliente OpenAI-compatible configurado con `LLM_API_KEY` y
`LLM_BASE_URL` (opcional). No se incluyen credenciales ni valores de URL.

Los vectores tienen **1024 dimensiones**. Qdrant usa la metrica de distancia
**coseno** en la coleccion `nexova_knowledge`. El cliente se conecta a
`QDRANT_URL`; si no se define, el codigo usa `http://localhost:6333`.

## Responsabilidad de modulos y funciones

### Carga y preparacion: `services/api/app/knowledge_base/documents.py`

- `KnowledgeChunk`: representa un fragmento con `point_id`,
  `source_document`, `section` y `text`.
- `_split_blocks()`: separa el Markdown en encabezados, parrafos y elementos
  de lista.
- `_clean_heading()`: extrae el texto limpio de un encabezado.
- `_infer_section()`: determina una etiqueta de seccion cuando no hay un
  encabezado explicito.
- `load_chunks()`: lee las fuentes, compone fragmentos y asigna IDs
  deterministas a partir del documento, posicion y texto.

### Configuracion y embeddings

En `config.py`:

- `get_openai_client()`: crea el cliente OpenAI-compatible usando la
  configuracion del entorno.
- `get_qdrant_client()`: crea el cliente Qdrant con `QDRANT_URL` o el valor
  local por defecto.

En `embedding.py`:

- `embed()`: envia el texto a `EMBEDDING_MODEL`, comprueba que la respuesta
  tenga 1024 valores y devuelve el vector numerico.

### Indexacion: `services/api/app/knowledge_base/indexing.py`

- `_ensure_collection()`: crea la coleccion si no existe o valida su dimension
  y distancia si ya existe.
- `_read_existing_points()`: lee los IDs y payloads ya indexados.
- `_payload()`: construye el payload con `source_document`, `section` y
  `text`.
- `setup()`: coordina la indexacion, actualiza puntos cuyo contenido cambio y
  elimina puntos obsoletos.

La indexacion es idempotente: el ID se deriva de forma determinista del nombre
del documento, la posicion y el texto; si el payload coincide con el existente,
no vuelve a generar el embedding. Solo se insertan o actualizan puntos
necesarios y se eliminan los que ya no corresponden a las fuentes actuales.

`__main__.py` ejecuta `setup()` al invocar el modulo como programa y muestra el
numero de fragmentos indexados.

### Recuperacion y generacion

- `retrieval.retrieve()`: valida la pregunta, genera su embedding, solicita a
  Qdrant hasta tres resultados con `score_threshold=min_score`, valida sus
  puntuaciones y payloads y cierra el cliente.
- `generation.generate_answer()`: combina la pregunta con los fragmentos
  recuperados y llama a `GENERATION_MODEL`. Si no hay fragmentos, tambien llama
  al modelo y le indica que no se recupero contexto suficiente. El prompt pide
  respuestas en espanol, naturales y profesionales, sin conocimiento externo
  ni datos inventados.
- `pipeline.query()`: valida que la pregunta no este vacia y coordina
  `retrieve()` seguido de `generate_answer()`. No devuelve directamente el
  texto de los fragmentos.

### API y contrato

`router.py` define `post_knowledge_query()`, registrado desde `app/main.py`:

- Metodo y ruta: `POST /api/knowledge/query`.
- Autenticacion: requiere el JWT existente (`get_current_user`).
- Peticion: `{"question": "..."}`; el esquema rechaza campos adicionales y
  preguntas vacias.
- Respuesta: `{"answer": "..."}`; el esquema rechaza campos adicionales y
  respuestas vacias.

El router delega en `pipeline.query()` y no expone fragmentos, vectores,
puntuaciones ni payloads de Qdrant.

### Interfaz del backoffice

La pagina `app/knowledge/page.tsx` muestra «Nexova Responde», valida la pregunta
y presenta estados de carga, error y respuesta. `submitQuestion()` llama a
`queryKnowledge()` en `lib/knowledge-api.ts`; este usa `nexovaApi` con
autenticacion para enviar el JSON al endpoint de consulta.

## Umbral de recuperacion

`retrieval.py` define `MIN_SCORE = 0.4` y limita la consulta a `MAX_CHUNKS = 3`.
El umbral se aplica tanto al pedir resultados a Qdrant como al validar los
resultados recibidos. Es un umbral observado y evaluado, no una garantia de
calidad para cualquier conjunto futuro.

En la evaluacion registrada, mantener `min_score=0.4` recupero el chunk
esperado en el top-3 para las ocho preguntas. No se hicieron ajustes porque el
resultado supero el objetivo definido; la muestra sigue siendo de ocho
preguntas.

## Evaluacion de retrieval

El conjunto de evaluacion esta en
[`data/eval/test-queries.json`](../../data/eval/test-queries.json). Contiene
ocho preguntas y un `expected_point_id` por pregunta. Una pregunta cuenta como
acierto si ese ID aparece entre los tres primeros resultados de `retrieve()`.

La medicion repetida contra la coleccion configurada dio:

- Preguntas evaluadas: **8**.
- Chunks esperados encontrados en top-3: **8**.
- Recall@3: **8/8 = 100%**.
- Casos fallidos: **0**.
- Ajustes al umbral tras la medicion: **ninguno**.
- Objetivo: al menos **80%**; resultado alcanzado.

La tabla por pregunta, con IDs esperados y recuperados, se mantiene en
[`memory-bank/progress.md`](../../memory-bank/progress.md). El resultado
describe esta coleccion, estas fuentes y este conjunto de evaluacion; cambios
en documentos, modelos o configuracion requieren volver a medir.

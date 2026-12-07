# Aprendiendo RAG para SDR

## Que se construyo

Se creo un asistente comercial para Nexova que responde preguntas sobre la
informacion aprobada de la empresa. En vez de pedir al modelo que conteste
solo con lo que aprendio durante su entrenamiento, el sistema primero busca
datos en los documentos de Nexova y luego redacta una respuesta usando esos
datos.

RAG significa *Retrieval-Augmented Generation*: busqueda de informacion seguida
de generacion de una respuesta. Una forma sencilla de imaginarlo es como un
asistente que primero consulta un archivador y despues explica lo que encontro.
El modelo no debe inventar precios, plazos ni condiciones que no aparezcan en
las fuentes.

La rama tambien incluye mejoras en telemetria y System Analytics, que no son
parte del recorrido de una pregunta RAG. Se explican por separado porque se
implementaron en la misma rama.

## Palabras importantes

- **Documento fuente:** archivo aprobado que contiene informacion de Nexova.
- **Fragmento o chunk:** parte pequena de un documento que se puede buscar por
  separado.
- **Embedding:** una lista de numeros que representa el significado de un
  texto y permite encontrar textos parecidos.
- **Qdrant:** el almacen que conserva esos numeros junto al texto y sus datos
  de origen.
- **LLM o modelo de lenguaje:** el modelo que redacta la respuesta en lenguaje
  natural.
- **Recall@3:** medida que comprueba si el fragmento correcto aparece entre los
  tres primeros resultados de busqueda.

## Recorrido del proyecto

### 1. Preparar Qdrant y las fuentes

Se anadio Qdrant a Docker Compose. Sus puertos se publican solo en el equipo
local y sus datos se guardan en un volumen persistente. El backend usa
`http://qdrant:6333` dentro de Docker; desde el equipo local, el cliente usa
`http://localhost:6333` como valor por defecto.

Tambien se declararon las dependencias `qdrant-client`, para comunicarse con
Qdrant, y `openai`, para solicitar embeddings y respuestas al proveedor de
modelos. Se actualizaron los archivos de dependencias de Python y la imagen
Docker del servicio API.

Se aprobaron cuatro documentos Markdown en
[`docs/company/knowledge-base/`](../company/knowledge-base/):

| Documento | Fragmentos comprobados |
|---|---:|
| `nexova-hiring-process-sla.es.md` | 3 |
| `nexova-objection-handling.es.md` | 3 |
| `nexova-pricing-model.es.md` | 3 |
| `nexova-service-lines.es.md` | 5 |
| **Total** | **14** |

El recuento corresponde al contenido que se indexo y puede cambiar si cambian
los documentos.

### 2. Convertir documentos en fragmentos y guardarlos

El programa lee cada archivo Markdown y separa el contenido por encabezados,
parrafos y elementos de lista. Conserva el documento de origen, la seccion y
el texto. No corta el contenido por una cantidad arbitraria de caracteres.

Cada fragmento recibe un ID determinista: con el mismo documento y contenido,
se obtiene el mismo ID. El indexador compara lo que hay en Qdrant con las
fuentes actuales:

- si un fragmento no cambio, conserva su vector y evita volver a llamar al
  servicio de embeddings;
- si es nuevo o cambio, crea o actualiza su vector y contenido;
- si una fuente ya no contiene un fragmento, elimina su punto obsoleto.

Esto hace que repetir la indexacion no duplique la informacion. El proceso se
ejecuta manualmente; no se vuelve a indexar cada vez que una persona hace una
pregunta.

### 3. Buscar y redactar la respuesta

Cuando llega una pregunta, el sistema:

1. La convierte en un embedding con el modelo de embeddings.
2. Busca en Qdrant los tres fragmentos mas parecidos, siempre que alcancen el
   umbral `min_score=0.4`.
3. Envia la pregunta y los fragmentos encontrados al modelo de generacion.
4. Devuelve la respuesta redactada. No devuelve directamente los textos crudos
   de Qdrant.

Si no se encuentra contexto suficiente, el modelo recibe una indicacion para
reconocerlo y no completar la respuesta con conocimiento externo.

## Modelos y datos tecnicos comprobados

Se usan dos modelos diferentes: uno para convertir textos en vectores y otro
para redactar respuestas. El codigo rechaza que ambos IDs sean iguales.

| Uso | Variable de configuracion | ID confirmado |
|---|---|---|
| Crear embeddings | `EMBEDDING_MODEL` | `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` |
| Generar respuestas | `GENERATION_MODEL` | `madrid-spain/openrouter/deepseek/deepseek-v4-flash` |

La clave y la URL base se configuran localmente mediante `LLM_API_KEY` y
`LLM_BASE_URL`; sus valores no se guardan en este documento. Los vectores
tienen **1024 dimensiones** y Qdrant calcula la similitud mediante la
distancia **coseno** en la coleccion `nexova_knowledge`.

El umbral `0.4` se eligio inicialmente con una comprobacion pequena: el primer
resultado pertinente mas bajo tuvo una puntuacion de `0.461`, mientras que el
resultado mas alto de una pregunta sin respuesta en las fuentes tuvo `0.194`.
Por eso se dejo `0.4` como valor provisional, no como garantia universal.
Despues, una evaluacion de ocho preguntas encontro los ocho fragmentos
esperados en el top-3. No se cambio el umbral.

## Piezas del programa, explicado sin tecnicismos

| Archivo o funcion | Responsabilidad |
|---|---|
| `documents.load_chunks()` | Lee los documentos y los transforma en fragmentos buscables. |
| `documents._split_blocks()` | Separa encabezados, parrafos y elementos de lista. |
| `documents._clean_heading()` | Limpia el texto de un encabezado. |
| `documents._infer_section()` | Da una etiqueta a un fragmento cuando no hay un encabezado explicito. |
| `embedding.embed()` | Pide al modelo de embeddings la lista de 1024 numeros y valida su tamano. |
| `indexing.setup()` | Sincroniza los fragmentos y sus vectores con Qdrant. |
| `indexing._ensure_collection()` | Crea la coleccion o comprueba que tenga el tamano y la distancia esperados. |
| `indexing._read_existing_points()` | Lee los puntos que ya estan guardados. |
| `indexing._payload()` | Prepara el documento, la seccion y el texto que se guardan con cada vector. |
| `retrieval.retrieve()` | Busca hasta tres fragmentos que superen el umbral de puntuacion. |
| `generation.generate_answer()` | Pide al modelo de generacion una respuesta basada en los fragmentos recuperados. |
| `pipeline.query()` | Coordina la busqueda y la generacion en ese orden. |
| `router.post_knowledge_query()` | Protege la ruta web y pasa la pregunta al pipeline. |
| `queryKnowledge()` | Envia la pregunta desde el backoffice con la sesion autenticada. |
| `KnowledgePage.submitQuestion()` | Valida el formulario y muestra carga, error o respuesta. |

## API e interfaz

El backoffice ofrece la pagina protegida **Nexova Responde**. La persona
escribe una pregunta y la interfaz la envia con su autenticacion a:

```text
POST /api/knowledge/query
```

La peticion tiene la forma `{"question": "..."}` y la respuesta
`{"answer": "..."}`. La ruta requiere el JWT existente y rechaza preguntas
vacias o campos adicionales. En pantalla se muestran los estados de carga y
error para que un fallo no parezca una respuesta vacia.

El flujo de codigo esta organizado asi:

```text
docs/company/knowledge-base/
  -> services/api/app/knowledge_base/documents.py
  -> services/api/app/knowledge_base/indexing.py
  -> Qdrant: nexova_knowledge

pagina /knowledge
  -> lib/knowledge-api.ts
  -> POST /api/knowledge/query
  -> router.py -> pipeline.py
  -> retrieval.py -> Qdrant
  -> generation.py -> respuesta
```

La interfaz esta en `uis/backoffice/talent-pipeline-tracker/app/knowledge/`;
el cliente HTTP, en `uis/backoffice/talent-pipeline-tracker/lib/`.

## Pruebas y evaluacion

Las pruebas unitarias del pipeline simulan Qdrant y los modelos. Asi se pueden
comprobar la busqueda, el filtrado por puntuacion, la idempotencia y el paso
obligatorio por generacion sin necesitar servicios reales. La prueba
focalizada paso con **8 tests**.

El conjunto de preguntas esta en
[`data/eval/test-queries.json`](../../data/eval/test-queries.json). Contiene
ocho preguntas sobre las cuatro fuentes y un ID esperado para cada una. Una
pregunta es un acierto si el ID esperado aparece entre los tres primeros
resultados. La medicion repetida obtuvo:

- **8 aciertos de 8 preguntas: Recall@3 = 100 %.**
- **Casos fallidos: ninguno.**
- **Objetivo minimo: 80 %; alcanzado.**
- **Ajustes posteriores al resultado: ninguno.**

Los IDs esperados y recuperados para cada pregunta estan documentados en
[`memory-bank/progress.md`](../../memory-bank/progress.md). El resultado solo
describe estas ocho preguntas y las fuentes actuales; no garantiza el mismo
resultado si cambian los documentos o la configuracion.

## Problemas encontrados y como se abordaron

### Docker y conexion con Qdrant

Al principio Docker Desktop no estaba operativo y no se podia continuar con
Qdrant. Tras actualizar y reiniciar Docker Desktop, se pudo iniciar el entorno
y comprobar desde Python que Qdrant respondia. Se anadio el servicio al Compose
con almacenamiento persistente y puertos locales. La comprobacion confirma
conectividad en ese entorno; no implica que Docker deba reiniciarse tras cada
cambio de codigo.

### Respuestas con un tono poco natural

Algunas respuestas empezaban con frases como «Segun el contexto proporcionado».
Se ajusto la instruccion del modelo para contestar de forma directa, natural y
profesional, sin afirmar que consulta fragmentos. Se conservaron las reglas de
no inventar condiciones y no usar informacion externa.

### Inicio de sesion lento por la telemetria

Durante las pruebas, el registro de eventos de telemetria podia retrasar la
respuesta de la API. Se cambio para guardar esos eventos en segundo plano, en
un hilo de trabajo, en vez de esperar a la base de datos antes de responder.
Hay un limite de 32 tareas pendientes; al llenarse, se omiten nuevos eventos y
se deja una advertencia en los logs. Las pruebas usan un repositorio simulado
para comprobar el comportamiento sin depender de la base real; la prueba
focalizada termino con **4 tests pasados**.

### Fallo y demora en System Analytics

El informe dio HTTP 500 cuando el proyecto de Supabase estaba pausado; al
reactivarlo, una primera solicitud tardo 72.9 segundos y supero el limite de
15 segundos del navegador. La causa exacta de esa primera demora no se pudo
confirmar. Una medicion posterior, con Supabase operativo, registro 0.47
segundos en total: 0.33 segundos para la consulta PostgreSQL (6 filas), 0.005
segundos para preparar los datos y 0.036 segundos para calcular metricas.

Para entender futuras demoras se anadieron tiempos por etapa a los logs y el
limite del cliente se aumento a 90 segundos. Esto da mas margen ante una
solicitud lenta, pero no demuestra la causa de los 72.9 segundos iniciales.

### Ruta al archivo local de configuracion

Al ejecutar la evaluacion desde PowerShell, `uv` no encontraba `.env` porque
se estaba usando una ruta relativa desde una carpeta distinta o una forma de
ruta que el comando no interpretaba correctamente. Se resolvio ejecutando
desde la raiz del repositorio con `--env-file .env`. El archivo contiene
credenciales y no debe copiarse a la documentacion ni compartirse.

## Como volver a indexar las fuentes

Con Docker y Qdrant disponibles, el indexador se ejecuta desde la raiz del
repositorio en PowerShell:

```powershell
docker compose up -d qdrant
Set-Location services\api
uv run --env-file ..\..\.env python -m app.knowledge_base
```

El archivo `.env` debe permanecer local y fuera de Git. La API y Docker Compose
usan las dependencias de Qdrant y el cliente de modelos declaradas en el
proyecto; no hace falta volver a crear la coleccion manualmente.

## Guia tecnica

Para la arquitectura detallada, los contratos, la estrategia de indexacion y
las responsabilidades por funcion, consulta
[`docs/rag/rag-design.md`](../rag/rag-design.md).

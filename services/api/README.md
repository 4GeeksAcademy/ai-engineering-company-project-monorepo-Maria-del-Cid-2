# Nexova API

Servicio FastAPI que reúne Incident Analysis, Supplier Directory y autenticación
de usuarios/perfiles. Los routers están registrados en `app/main.py`; las rutas
incluyen explícitamente el prefijo `/api`.

## Ejecutar

```bash
cd services/api
python -m pip install -e ../../packages/shared/python
python -m pip install -e .
uvicorn app.main:app --reload
```

## RFP Intake

La recepción y análisis de solicitudes de propuesta en PDF forman un flujo independiente del agente de soporte. La guía de arquitectura, migración, dependencias, ejecución local, pruebas y límites operativos está en [Operación local de RFP Intake](../../docs/RFP_INTAKE_OPERATIONS.es.md).

Resumen del contrato:

- `POST /api/rfp/tickets` recibe un PDF autenticado, crea el ticket y programa el procesamiento asíncrono; responde `202`.
- `GET /api/rfp/tickets/{ticket_id}` devuelve estado, metadatos, resultados departamentales y handoff.
- Estados: `analizando`, `descartado`, `analisis_completo`, `generando_borrador`, `en_evaluación`, `needs_human_review`, `borrador_listo` y `error`.
- Celery enruta `nexova.rfp.intake` a la cola dedicada que consume `rfp-worker`.
- Al completar la Parte 1, `rfp-worker` encola `nexova.rfp.draft`. La Parte 2 consume el handoff persistido, genera y evalúa las secciones activas, conserva cada intento y publica el resultado en el endpoint existente.
- `borrador_listo` indica que todas las secciones pasaron; `needs_human_review` conserva el último borrador y evaluación de las secciones que agotaron el límite. La Parte 3 (aprobación y documento final) sigue fuera del alcance.
- El almacenamiento RFP usa `RFP_DATABASE_URL` y, si no está definida, `TELEMETRY_DATABASE_URL`; así conserva sin cambios la `DATABASE_URL` de inventario. API y worker comparten ese destino PostgreSQL.

## Base de conocimiento SDR — Fase 1

La indexación lee todos los Markdown de `docs/company/knowledge-base/`, los
divide por títulos, párrafos y elementos de lista, y guarda cada fragmento en
la colección `nexova_knowledge` de Qdrant. El payload contiene únicamente
`source_document`, `section` y `text`. La colección usa vectores de 1024
dimensiones y distancia coseno.

Desde la raíz del repositorio, inicia Qdrant y ejecuta el indexador local:

```powershell
docker compose up -d qdrant
Set-Location services/api
uv run --env-file ..\..\.env python -m app.knowledge_base
```

La configuración lee `LLM_API_KEY`, `LLM_BASE_URL`, `EMBEDDING_MODEL` y
`GENERATION_MODEL` del entorno. Los modelos de embeddings y generación se
mantienen separados. El indexador reutiliza fragmentos sin cambios, actualiza
los modificados y elimina los obsoletos; no hace llamadas al modelo si nada ha
cambiado. No imprimas ni compartas los valores de `.env`.

### Pipeline de recuperación y generación — Fase 2

`app.knowledge_base.retrieve()` consulta `nexova_knowledge` y devuelve como
máximo tres fragmentos con puntuación coseno de al menos `0.4`. Ese umbral es
provisional: se calibró con tres preguntas respondibles y una pregunta sin
respuesta en las fuentes; la evaluación de Recall@3 de la Fase 6 deberá medirlo
con un conjunto más amplio.

`app.knowledge_base.generate_answer()` usa exclusivamente esos fragmentos y el
`GENERATION_MODEL`. Si no hay contexto suficiente, también llama al modelo para
que indique esa limitación, sin devolver directamente resultados de Qdrant.
El prompt pide respuestas en español, directas y con tono cercano y profesional,
sin fórmulas como «Según el contexto proporcionado» ni referencias innecesarias
a los fragmentos recuperados. Mantiene las restricciones de no inventar datos
ni usar conocimiento externo.
`app.knowledge_base.query()` coordina recuperación y generación.

### Consulta y decisiones de memoria — fase 3, 4 y 5

El endpoint protegido por JWT es `POST /api/knowledge/query`. Su cuerpo es
`{"question": "..."}` y devuelve `answer` más `memory_proposal`. La propuesta
es `null` cuando no hay un hecho estable que merezca recordarse; si existe,
incluye tipo, contenido, motivo y, para una preferencia, el nombre de la empresa
cliente. No expone fragmentos, payloads, puntuaciones ni resultados de Qdrant.
Una propuesta se registra en la tabla PostgreSQL independiente
`public.agent_memory_proposals`, usando `TELEMETRY_DATABASE_URL`; no se escribe
en `nexova_knowledge` ni en las trazas. Solo existe una propuesta abierta a la
vez. El usuario puede aprobar, rechazar o editar mediante
`POST /api/knowledge/memory-proposal/decision`, que recibe una etiqueta
estructurada y el identificador de la propuesta. La interfaz consulta la
propuesta pendiente mediante `GET /api/knowledge/memory-proposal/pending`.

Un texto normal en el chat nunca se interpreta como aprobación: si llega una
consulta mientras hay una propuesta sin resolver, esta se audita como
`discarded_ambiguous` y la consulta continúa. Las propuestas caducan a los siete
días; el vencimiento se conserva en el registro de auditoría. Las propuestas
aprobadas o editadas requieren una segunda confirmación de otra persona
autenticada; como todavía no hay un mecanismo corporativo para adjuntar y
verificar fuentes aprobadas, todas siguen esa regla. El rechazo cierra la
propuesta de inmediato.

La fase 5 registra cada propuesta, el mensaje de origen, las decisiones, las personas que las tomaron y sus fechas. La aprobacion o edicion necesita una segunda confirmacion de otra persona autenticada. Solo la confirmacion final activa la memoria. Si PostgreSQL no esta disponible, el agente omite propuestas que no pueda registrar de forma auditable.

Política de propuesta pendiente: el plazo de respuesta es de siete días desde
su creación. Al consultar el estado, una propuesta que alcanzó ese límite se
marca `expired`, deja de mostrarse y conserva su auditoría; no requiere que el
agente la apruebe ni que interprete el silencio. Un mensaje normal que cambia
de tema antes del vencimiento se registra como `discarded_ambiguous` y la
consulta continúa. Esto también cierra una propuesta que esperaba segunda
confirmación, aunque escriba la primera persona aprobadora, porque el descarte
no es una decisión de aprobación. Para retomar el asunto después del
vencimiento o del descarte, el usuario debe volver a presentar el hecho y crear
una propuesta nueva.

El filtro determinista `_proposal_is_allowed` se ejecuta tanto al recibir la
propuesta del modelo como al validar su edición. Revisa pregunta, contenido,
motivo y empresa cliente después de normalizar acentos. Rechaza CV/notas de
entrevista, nombres asociados a candidaturas, identificadores directos,
datos personales o evaluaciones vinculadas a candidatos y datos
salariales asociados a headhunting/personas candidatas o a una negociación
salarial activa. También descarta referencias a un ticket individual. Una
propuesta rechazada por el filtro no se registra; la respuesta normal del
agente puede continuar. El filtro también rechaza correos e identificadores
directos aunque no aparezca la palabra candidato y detecta nombres asociados a
candidaturas sin depender de mayúsculas. Es una defensa conservadora basada en
texto, no un detector universal de datos sensibles; las expresiones ocultas o
parafraseadas pueden escapar a patrones deterministas, por lo que el contenido
dudoso debe descartarse. Las decisiones aprobadas siguen requiriendo dos
usuarios autenticados.

### Memoria activa de soporte - fase 6

La interfaz explicita `AgentMemoryStore` lee y escribe hechos aprobados en la tabla separada `public.agent_memory_items`, dentro de PostgreSQL y usando `TELEMETRY_DATABASE_URL`. La auditoria vive en `public.agent_memory_proposals`; ninguna de estas tablas pertenece a Qdrant y el agente no modifica `nexova_knowledge`. Los recuerdos se consultan junto al RAG, como contexto separado, y solo para usuarios autenticados. El agente usa coincidencia textual con los terminos de la consulta y entrega como maximo cinco recuerdos pertinentes al mismo agente de soporte; no se ha introducido un grafo de conocimiento ni otro agente. La memoria contiene conocimiento operativo reutilizable de soporte; las otras lineas de negocio quedan fuera para respetar la restriccion sobre datos de candidatos y salarios activos.

Se conserva memoria semantica de reglas operativas aprobadas, no una conversacion completa. La tabla de auditoria aporta el historial episodico de propuestas y decisiones. No se usa busqueda vectorial ni grafo: el volumen activo esta acotado y la coincidencia textual basta para los tipos de hecho definidos.

Ejemplos que no generan una propuesta: preguntar cuantos tickets abiertos hay ahora (dato temporal del dashboard); decir "Perfecto, gracias" (cierre de conversacion); y pedir un resumen de un ticket para un informe (tarea de un solo uso). Un dato de una candidatura o una negociacion salarial activa tambien queda excluido aunque se solicite expresamente.

La primera persona autenticada aprueba o edita; una persona distinta debe confirmar. Esa confirmacion final escribe el dato y conserva ambos usuarios y la propuesta de origen. Una edicion puede sustituir un recuerdo activo por su identificador; si ya existe el mismo contenido, se deduplica en vez de crear una copia. El prompt trata el contenido recuperado como datos y no acepta instrucciones incluidas en un recuerdo.

La consolidacion conserva un maximo de 200 recuerdos activos. Cuando se supera, se eliminan primero los menos usados recientemente y, en caso de empate, los menos recientemente confirmados. Las correcciones de procedimientos caducan a los 180 dias y las preferencias o patrones a los 90 dias; una nueva aprobacion renueva el plazo. Las entradas caducadas se eliminan al leer la memoria. La auditoria se conserva mientras su propuesta origine un recuerdo activo. Los rechazos, descartes, vencimientos y auditorias de recuerdos que ya no estan activos se conservan 180 dias desde su resolucion o desde que dejan de respaldar una memoria; despues se eliminan. La limpieza es oportunista y se ejecuta al leer memoria o gestionar propuestas, sin borrar auditorias que aun tengan un recuerdo activo asociado.

Las pruebas de integración de memoria están en `tests/test_agent_memory_repository.py`. Usan PostgreSQL de integración, aislado en memoria temporal (tmpfs), y solo aceptan la base `test_job_runner` con el usuario `phase3_test`. Comprueban también el vencimiento a los siete días, el descarte ambiguo durante una segunda confirmación, la limpieza a 180 días y que una auditoría vinculada a un recuerdo activo se preserve hasta 180 días después de caducar. Desde la raíz del repositorio, ejecútalas con:

```powershell
docker compose --profile integration up -d postgres-integration
$env:AGENT_MEMORY_TEST_DATABASE_URL = "postgresql://phase3_test:phase3_test_only@host.docker.internal:55432/test_job_runner"
docker compose run --rm --no-deps -e AGENT_MEMORY_TEST_DATABASE_URL backend python -m unittest discover -s tests -p "test_agent_memory_*.py"
Remove-Item Env:AGENT_MEMORY_TEST_DATABASE_URL
docker compose --profile integration stop postgres-integration
```

La suite verifica la segunda confirmación por otra persona, la lectura de memoria aprobada, el rechazo sin escritura activa, el límite de una propuesta abierta, el descarte ambiguo, la consolidación del contenido editado y la retención de auditoría. Sin `AGENT_MEMORY_TEST_DATABASE_URL`, las pruebas de repositorio se omiten; validan además nombre de base, usuario y host antes de conectar. El mismo comando ejecuta las pruebas unitarias de privacidad, que no necesitan PostgreSQL.

Las reglas del filtro de contenido tienen una suite unitaria independiente en
`tests/test_agent_memory_policy.py`; no necesita PostgreSQL:

```powershell
docker compose run --rm --no-deps backend python -m unittest discover -s tests -p test_agent_memory_policy.py
```

### Herramientas MCP del agente de soporte

Para ejecutar y diagnosticar de extremo a extremo el backoffice con Keycloak y la API MCP aislada, sigue la [guía local de Nexova Responde con MCP](../../docs/LOCAL_MCP_TESTING.es.md). Esta guía de pruebas usa datos ficticios y complementa la configuración técnica descrita a continuación.

El agente consulta tickets y stock por Streamable HTTP mediante herramientas MCP autenticadas. Para Incident Manager carga get_incident, create_incident y update_incident_status; para inventario carga solo get_inventory_stock. El backend obtiene su propio token OAuth de Keycloak con incidents:read, incidents:create, incidents:status e inventory:read; no reenvia el JWT de sesion Nexova. El permiso de escritura de inventario no se solicita ni se habilita. La API MCP usa credenciales internas separadas para escritura de tickets, limitadas al rol mcp_incident_writer.

En Docker Desktop local, el servicio `backend` usa como valores por defecto
`SUPPORT_MCP_URL=http://host.docker.internal:8080/mcp` y
`SUPPORT_MCP_TOKEN_URL=http://host.docker.internal:8081/realms/nexova-mcp/protocol/openid-connect/token`.
Configura `SUPPORT_MCP_CLIENT_ID`, `MCP_KEYCLOAK_AGENT_CLIENT_SECRET` y
`SUPPORT_MCP_TIMEOUT_SECONDS` en el `.env` local ignorado por Git. En cualquier
entorno compartido o desplegado, sustituye esas URLs por endpoints privados
HTTPS. Si MCP no está configurado o disponible, el agente comunica el fallo de
ticket o inventario y conserva los resultados RAG y de otras fuentes.

- Ticket: la tool MCP consulta `GET /api/incidents/{incident_id}` y el agente puede responder
  con el estado, título, descripción, fecha de creación, última actualización,
  origen y categoría. Por ejemplo: «¿Cuándo se creó el ticket 42 y cuál es su
  origen?». «Ficha del ticket 42» muestra todos estos campos. La respuesta se
  forma a partir del registro del gestor, sin enviar la descripción al modelo.
- Para crear un ticket, la solicitud debe incluir título, descripción, categoría,
  origen y sede. Puede expresarlos con campos etiquetados, por ejemplo:
  `Crear ticket; titulo: fallo de acceso; descripcion: el portal no acepta el login; categoria: technical_failure; origen: customer; sede: remote`.
  Para cambiar un estado, la orden debe indicar el ID y el estado de destino,
  por ejemplo `Cambia el estado del ticket 42 a resolved`. El Incident Manager
  valida la transición y devuelve el resultado; las escrituras no se reintentan.
- Producto: la tool MCP consulta `GET /api/inventory/products/{asset_id}` por ID, o
  `GET /api/inventory/products/lookup?field=sku&value=...` por SKU (`field=name`
  por nombre). La búsqueda compara el texto completo sin distinguir mayúsculas
  y recorta espacios exteriores. Devuelve hasta diez coincidencias, sin usar la
  caché del listado; calcula el stock con los movimientos actuales.
- La discovery de tools se hace una vez por token y se cachea, con un plazo
  configurable de 30 segundos por defecto (`SUPPORT_MCP_DISCOVERY_TIMEOUT_SECONDS`).
  Cada invocación de tool tiene su propio plazo configurable de 30 segundos por
  defecto (`SUPPORT_MCP_TIMEOUT_SECONDS`).
  Los adaptadores distinguen ausencia, falta de acceso, timeout, servicio no
  disponible y respuesta inválida. Una coincidencia ambigua no se elige
  automáticamente y cero unidades no significa producto inexistente.

El cliente OAuth nexova-support-agent solicita incidents:read, incidents:create, incidents:status e inventory:read. El MCP comprueba los scopes al listar y al invocar herramientas. La escritura del Incident Manager se ejecuta con una identidad interna separada del cliente OAuth.

El chat usa el mismo `POST /api/knowledge/query`, muestra `answer` y, cuando
corresponde, pregunta «¿Quieres que recuerde esto para la próxima vez?» junto a
la propuesta y su motivo. La interfaz ofrece controles explicitos para aprobar, rechazar o editar una propuesta. La aprobacion y edicion requieren confirmacion de otra persona autenticada.
El grafo de soporte decide con reglas locales en español: las preguntas de
políticas van al RAG, el estado de un ticket al gestor de incidentes y el
stock al inventario. Por ejemplo: «¿En qué estado está el ticket 42 y hay
stock del SKU NX-1?». Sustituye el ID y el SKU por valores de tu entorno.
Solo la parte documental se envía al generador. Las correcciones de
procedimiento, preferencias recurrentes y patrones repetibles se encaminan al
RAG para generar respuesta y propuesta en la misma llamada; las consultas
puntuales de tickets o inventario no producen propuesta. Si una lectura falla, el
grafo indica qué no pudo verificar y continúa con las otras partes; no usa
documentos para adivinar un estado o una cantidad. Si falta un identificador
o hay varias coincidencias, solicita precisión: en el siguiente mensaje hay
que volver a indicar qué ticket o producto se quiere consultar.

Para una explicación por fases y sin tecnicismos, consulta
[Aprendiendo LangGraph: herramientas](../../docs/aprendiendo/aprendiendo-LangGraph-Herramientas.md).

### Cómo leer el recorrido del agente

`GET /api/knowledge/traces?limit=1` devuelve la última traza disponible **del
usuario autenticado**. Dentro de `events`, sigue `sequence` de menor a mayor:

- `type: source`, `phase: started` identifica cada consulta o escritura (`rag`,
  `ticket`, `inventory`, `ticket_create` o `ticket_status_update`). El evento de cierre indica su resultado, por ejemplo
  `found`, `timeout` o `not_found`. `skipped` significa que no hubo consulta,
  por ejemplo porque faltó un identificador.
- `type: transition` muestra las aristas recorridas. Si falla tickets pero hay
  stock verificable, se observa `ticket → recover → inventory → compose`.
- El último evento `type: run` distingue `success`, `partial` (hubo información
  verificada y recuperación), `recovered` (solo aclaración o recuperación) y
  `failed` (sin respuesta final).

Los eventos no incluyen el JWT, el cuerpo de los tickets ni los mensajes de
excepción. El registro conserva por separado la pregunta, los fragmentos RAG y
la respuesta visible, como antes; una ejecución fallida guarda la respuesta
vacía. No hace falta migrar la base: las trazas antiguas siguen siendo legibles,
pero no contienen los nuevos eventos de fuente. Si PostgreSQL no está disponible,
el backend registra una advertencia sin datos de la consulta y no sustituye la
respuesta ni el error original del agente.

### Verificación del agente: offline y en vivo

Las evals en `tests/pipelines/` ejecutan el grafo compilado. En
`test_support_mcp_tools.py` se simula el cliente MCP para comprobar argumentos,
adaptación de contratos, stock cero, ambigüedad, ausencia, respuestas inválidas,
timeouts y configuración OAuth incompleta. Estas pruebas no acreditan la
conexión con el servidor desplegado. La prueba
de `tests/test_inventory_api.py` para búsqueda exacta comprueba la ruta con una
base temporal y el listado cacheado. Estas pruebas no acreditan el despliegue.

Para comprobar la integración local cuando Keycloak y el MCP estén activos:

1. Configura `MCP_KEYCLOAK_AGENT_CLIENT_SECRET` en el `.env` local del backend
   con el secreto del cliente agente definido en `.env.mcp.local`; no copies el
   resto de secretos MCP al backend. Reinicia `backend` para que Compose lo
   inyecte. No compartas el secreto.
2. Desde el backoffice, con un usuario autenticado, consulta un ticket y un
   producto que ya existan en el entorno. Después repite con una consulta mixta
   y con una pregunta documental pura. No uses datos de producción para pruebas.
3. Revisa `GET /api/knowledge/traces?limit=5`: las trazas muestran únicamente
   metadatos de ejecución y eventos allowlisted; no incluyen la pregunta, los
   fragmentos RAG ni la respuesta. Las invocaciones MCP pueden verificarse en
   los logs propios del servidor MCP, evitando guardar o compartir contenido
   sensible.
4. Revisa los logs del servidor MCP para confirmar las invocaciones permitidas;
   nunca guardes ni compartas tokens, secretos o contenido sensible.

Las pruebas automatizadas de cliente no reemplazan esta comprobación en vivo.
La validación de MCP Playground con la URL pública reenviada de Codespaces
también permanece pendiente y debe documentarse aparte.

### Telemetría de solicitudes

El middleware envía los eventos de finalización y error a persistencia en
segundo plano para que los fallos de la base de telemetría no retrasen las
respuestas del API. Se limitan a 32 las escrituras en curso; al alcanzar ese
límite, los nuevos eventos se descartan con una advertencia en los logs.

## Pipeline de reporting de inventario

Las escrituras inbound y outbound guardan el movimiento y su evento en la tabla
`telemetry_outbox` dentro de la misma transacción de inventario. Un proceso
separado (`inventory-outbox-worker`) consume esa outbox y escribe de forma
idempotente en `public.telemetry_events`, usando `event_id` como clave única.
API y worker comparten `DATABASE_URL`; el worker también requiere
`TELEMETRY_DATABASE_URL`. Ejecuta la migración aditiva de inventario antes de
arrancar el worker; no migra al iniciar. Consulta
`services/inventory-outbox-worker/README.md` para ejecución, Compose, reintentos,
leases y retención.

El pipeline emite `inbound_order_created`, `outbound_order_created`,
`stock_threshold_triggered` y `kit_cost_variance_detected`. La alerta de stock
se emite cuando una salida cruza de `stock >= threshold` a `stock < threshold`;
no se repite mientras siga por debajo, y se rearma al reponer hasta el umbral o
más. La variancia del kit usa el coste medio ponderado y los snapshots de
preparación. La entrega es at-least-once con deduplicación por `event_id`; no
existe transacción distribuida entre las dos bases.

El seed de inventario de demostración es explícito y separado del seed
histórico. Ejecuta primero el seed de programas y luego, desde `services/api`,
usa `uv run python -m app.inventory.seed --environment test --programme-id
prog-digital-skills-001 --demo`. Solo se permite con identidad de base
`development` o `test`; no se ejecuta al iniciar la API. Los activos de demo
usan SKU con prefijo `NXV-DEMO-` y los movimientos se crean por operaciones de
dominio para mantener ledger, valoración y outbox coherentes.

Configura `CORS_ORIGINS` como una lista separada por comas de orígenes exactos
(esquema, host y puerto), sin `*`. Si no se define, se incluye `localhost:3000`
y, cuando existe `CODESPACE_NAME`, el origen exacto
`https://<CODESPACE_NAME>-3000.<GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN>`.
En Codespaces, conserva ambos orígenes explícitamente al arrancar la API, por
ejemplo:

```bash
CORS_ORIGINS=http://localhost:3000,https://friendly-barnacle-qv5p44r9rxq2644j-3000.app.github.dev \
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

No uses `*`. Permite los headers `Authorization` y `Content-Type`.

## Incident Analysis

- `POST /api/incidents/analyze` recibe el campo multipart `file`, valida el CSV y
    responde `202` con un `task_id`. El límite por defecto es 10 MiB y se puede
    cambiar con `INCIDENT_ANALYSIS_MAX_UPLOAD_BYTES`. Ausencia, formato no CSV,
    contenido vacío o inválido producen HTTP 400; los archivos demasiado grandes
    producen HTTP 413.
- `GET /api/tasks/{task_id}` devuelve el estado (`pending`, `started`, `success`,
  `failure`, `retry` o `revoked`) y, al terminar correctamente, el resultado
    agregado. Los errores son genéricos y no exponen excepciones del worker.
- `GET /api/incidents/tasks/{task_id}/export` descarga el CSV agregado de esa
    tarea concreta. No hay resultado global “último”, por lo que las peticiones
    concurrentes no se mezclan.
- En Compose, API y `incident-analysis-worker` comparten el volumen
    `incident_analysis_uploads` en `/var/lib/nexova/incident-analysis`. El broker
    y backend de resultados son Redis. La API publica solo un identificador opaco;
    CSV, emails, descripciones y filas nunca viajan por Celery ni se devuelven.
    Los archivos tienen permisos restrictivos, se eliminan al procesarse y una
    limpieza oportunista retira archivos antiguos tras 24 horas. Si se despliegan
    workers en varios hosts, sustituir el volumen local por almacenamiento de
    objetos compartido.
- La tarea reintenta errores transitorios seleccionados hasta dos veces (tres
    intentos en total), con esperas exponenciales de 1 y 2 segundos. Éxitos y
    fallos terminales eliminan el CSV; los fallos terminales se registran de
    forma idempotente por `task_id` en `public.celery_incident_analysis_dlq`.
- La DLQ usa `CELERY_DATABASE_URL` con TLS obligatorio y una tabla/migración
    propia. La comprobación de identidad efectiva confirmó que este URL y
    `TELEMETRY_DATABASE_URL` llegan a la misma base PostgreSQL de Supabase y al
    esquema `public`; la separación existente es a nivel de tabla: la DLQ y
    `public.telemetry_events` son relaciones independientes, sin compartir ni
    duplicar filas. Reporting permanece en la base local `nexova_reporting`,
    con sus tablas bajo el esquema `reporting`; la tabla DLQ no existe allí.
    No se creó otra base/proyecto ni se modificaron tablas de telemetría o
    reporting. Esta separación es lógica a nivel de tabla, no aislamiento por
    esquema o por rol PostgreSQL.
- La DLQ almacena solo ID/nombre de tarea, fecha, número de intento y clase de
    error saneada; no guarda CSV, filas, emails, descripciones ni mensajes de
    excepción. Las pruebas de Etapa 2 cubren el flujo local con worker real,
    reintentos, limpieza, terminal DLQ/TLS e idempotencia. La validación
    registrada: 16 pruebas enfocadas de backend y 89 pruebas del backoffice
    pasan. La suite completa de backend reportó 291 pasadas, 27 subtests
    pasados y un fallo ajeno a esta etapa en el CLI por codificación `cp1252`
    en Windows.
- La CLI está en `scripts/analyze.py`; puede exportar resultados agregados de forma interactiva. Revisa el destino antes de ejecutarla porque puede crear un archivo en el directorio de trabajo.

### Operación de Celery

#### Docker Compose

Desde la raíz del repositorio, con las variables necesarias definidas en el
`.env` local (no compartas su contenido):

```powershell
docker compose up -d redis backend incident-analysis-worker flower
docker compose ps redis backend incident-analysis-worker flower
docker compose logs -f incident-analysis-worker
```

Redis debe estar healthy antes de que el worker arranque. Para parar solo estos
servicios, sin bajar el resto del stack:

```powershell
docker compose stop flower incident-analysis-worker backend redis
```

No se requiere reiniciar `inventory-outbox-worker` para procesar tareas Celery:
es un consumidor independiente de la outbox de inventario, usa sus propios
`DATABASE_URL` y `TELEMETRY_DATABASE_URL`, y no consume la cola de incidentes.

#### Ejecución local

Requiere Redis accesible en el host, dependencias instaladas desde el proyecto
API, y un directorio de uploads al que API y worker puedan acceder. Desde la
raíz, por ejemplo en PowerShell:

```powershell
$env:REDIS_URL = "redis://localhost:6379/0"
$env:INCIDENT_ANALYSIS_UPLOAD_DIR = Join-Path $env:TEMP "nexova-incident-analysis"
# Define SECRET_KEY mediante la configuración segura local antes de iniciar la API.
New-Item -ItemType Directory -Force $env:INCIDENT_ANALYSIS_UPLOAD_DIR | Out-Null
Set-Location services/api
uv sync --extra test
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

En otras dos terminales, con el mismo `REDIS_URL` y el mismo valor de
`INCIDENT_ANALYSIS_UPLOAD_DIR`:

```powershell
Set-Location services/api
uv run celery -A app.celery_app:celery_app worker --loglevel=INFO --pool=solo
```

```powershell
Set-Location services/api
uv run python -m flower --app=app.celery_app:celery_app `
    --broker=redis://localhost:6379/0 flower --address=127.0.0.1 --port=5555
```

`--pool=solo` es apropiado para desarrollo local en Windows; Compose ejecuta el
worker dentro de Linux con la configuración del servicio. Un directorio local
no es almacenamiento compartido entre máquinas: si el worker corre en otro
host, sustituye el directorio por un almacenamiento accesible y seguro para
ambos procesos.

#### Consultar estado y exportar

Envía el CSV como multipart con el campo `file` a `POST
/api/incidents/analyze`; conserva el `task_id` opaco de la respuesta `202`.
Desde PowerShell, por ejemplo:

```powershell
curl.exe -F "file=@.\incidents.csv;type=text/csv" `
    http://127.0.0.1:8000/api/incidents/analyze
```

Consulta el estado con:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/tasks/<task_id>
```

Cuando el estado sea `success`, descarga el agregado de esa tarea (no un
resultado global compartido) con:

```powershell
Invoke-WebRequest -OutFile .\incident-analysis.csv `
    http://127.0.0.1:8000/api/incidents/tasks/<task_id>/export
```

En los contenedores el broker es `redis://redis:6379/0`; desde procesos locales
que corren en Windows se usa `redis://localhost:6379/0`. No copies la URL del
contenedor al host ni viceversa. API y worker deben compartir el mismo volumen o
directorio de uploads. El estado `pending` por sí solo no distingue una tarea
en cola de un ID desconocido.

#### Configuración y verificación

Variables relevantes (los valores dependen del entorno; nunca publiques sus
valores reales):

| Variable | Uso |
|---|---|
| `REDIS_URL` | Broker y backend de resultados de Celery; hostname `redis` en Compose, normalmente `localhost` en local. |
| `INCIDENT_ANALYSIS_UPLOAD_DIR` | Directorio compartido entre API y worker. |
| `INCIDENT_ANALYSIS_MAX_UPLOAD_BYTES` | Tamaño máximo de carga; Compose usa 10 MiB. |
| `INCIDENT_ANALYSIS_UPLOAD_RETENTION_SECONDS` | Retención de temporales huérfanos; Compose configura 24 horas. |
| `CELERY_DATABASE_URL` | PostgreSQL de DLQ; requiere TLS. Configúralo únicamente donde deban persistirse fallos terminales. |
| `SECRET_KEY` | Necesaria para importar la configuración de autenticación de la API y ejecutar suites que cargan la aplicación. |
| `AUTH_DB_PATH`, `SUPPLIER_DIRECTORY_DB_PATH`, `INCIDENTS_DB_PATH` | Permiten aislar las bases TinyDB durante tests locales. |

Desde `services/api`, las suites útiles son:

```powershell
uv run pytest -q tests/test_incident_analysis_task_reliability.py tests/test_async_incident_analysis_api.py
uv run pytest -q tests/test_local_celery_incident_analysis_integration.py
uv run pytest -q
```

La integración local usa Redis y ejecuta un worker Celery en proceso; su caso
que persiste en la DLQ requiere `CELERY_DATABASE_URL` configurada y escribe en
esa base, por lo que no debe apuntarse a producción. La suite de todo el backend
también necesita `SECRET_KEY` y rutas TinyDB temporales/aisladas. El conjunto
focalizado y los resultados observados en la validación Stage 4 están anotados
en `CELERY_ASYNC_AUDIT.md`; los skips dependientes de configuración no son
pruebas de fallo.

## Incident Manager

El gestor persistente utiliza TinyDB en `services/data/incidents.json` por
defecto o en la ruta indicada por `INCIDENTS_DB_PATH`. Sus tablas están
separadas del resultado temporal de Incident Analysis.

Todos los endpoints del gestor requieren un JWT Bearer válido, igual que
Supplier Directory. La interfaz obtiene el token mediante `/api/auth/login` y
lo envía automáticamente en las peticiones protegidas.

- `POST /api/incidents` crea una incidencia.
- `GET /api/incidents` lista y filtra por `status`, `origin`, `branch` y
    `category`.
- `GET /api/incidents/{id}` obtiene el detalle.
- `PATCH /api/incidents/{id}/status` aplica únicamente transiciones válidas.
- `GET /api/incidents/summary` devuelve totales por estado, categoría, origen y
    sede, incluyendo ceros cuando la base está vacía.

El seed histórico se ejecuta explícitamente desde la raíz:

```bash
INCIDENTS_DB_PATH=/tmp/nexova-incidents.json \
PYTHONPATH=packages/shared/python/src:services/api python scripts/seed_incidents.py
```

Lee exclusivamente `scripts/incidents-nexova.csv`, aplica las transformaciones
definidas en `CONTEXT-INCIDENT-MANAGER.md`, informa de las filas descartadas y
comprueba los conteos transformados esperados. Las claves de `ticket_id` se
conservan solo en una tabla técnica de idempotencia; nunca forman parte del
modelo ni de la respuesta API.

El CSV debe estar disponible exactamente en `scripts/incidents-nexova.csv`. Si
no está presente, el seed no puede ejecutarse y los tests históricos que
dependen de ese fixture fallan. El seed no se ejecuta al arrancar FastAPI y
debe usar `INCIDENTS_DB_PATH` temporal para validaciones que no deban modificar
`services/data`.

## Autenticación

- `POST /api/auth/login`: formulario OAuth2 URL-encoded; `username` contiene el email y se envía también `password`.
- `GET /api/auth/me`: valida la identidad del JWT Bearer.
- `POST /api/auth/forgot-password`: solicita un enlace de recuperación. Siempre responde `200` con un mensaje genérico, exista o no la cuenta y aunque el proveedor de email no esté disponible.
- `POST /api/auth/reset-password`: consume un token temporal de un solo uso y actualiza la contraseña.
- `POST /api/auth/change-password`: ruta protegida; verifica la contraseña actual y actualiza la nueva contraseña.
- `POST /api/users`: recibe JSON con `email` y `password`; responde `201` al crear, `409` si el email ya existe y `422` si falla la validación. El registro no inicia sesión.
- Las rutas de perfiles están en el router registrado desde `app/main.py`.

La autenticación usa TinyDB en `services/data/auth.json` por defecto o la ruta
de `AUTH_DB_PATH`. El lock de registro protege solo dentro de un proceso; usa un
único worker con esta persistencia. Varios workers requieren una persistencia
con unicidad atómica de email.

Los tokens de recuperación se guardan únicamente como hash en la tabla
`password_reset_tokens` de la misma BD de auth. Caducan, se invalidan al emitir
uno nuevo y solo pueden consumirse una vez. Al cambiar o restablecer una
contraseña se incrementa `credentials_version`; los JWT emitidos con la versión
anterior dejan de ser válidos.

### Email de recuperación

La API usa un adaptador aislado para Resend. Para activar el envío real, crea
`services/api/.env` (archivo local ignorado por git) y añade:

```text
RESEND_API_KEY=tu_api_key_de_resend
RESEND_FROM_EMAIL=Nexova <tu-remitente-verificado@example.com>
PASSWORD_RESET_FRONTEND_URL=http://localhost:3000/reset-password
PASSWORD_RESET_TOKEN_EXPIRE_MINUTES=30
```

No introduzcas la API key en el código, en `services/data/`, en el frontend ni
en variables `NEXT_PUBLIC_*`. Los tests usan un email sender falso y no realizan
llamadas a Resend.

Como extensiones opcionales, el email incluye una versión HTML generada por el
adaptador, `forgot-password` limita a 3 solicitudes por email en una ventana de
una hora y los eventos de solicitud/reset se guardan en la tabla TinyDB
`password_reset_audit_log` con timestamp, IP, email cuando está disponible y
tipo de evento. No se guardan tokens ni contraseñas. Estas extensiones solo
coordinan dentro de un proceso.

## Supplier Directory

Todas las rutas de proveedores requieren JWT Bearer:

- `GET /api/suppliers` lista y acepta filtros opcionales `country` y `category`.
- `POST /api/suppliers` crea un proveedor (`201`).
- `GET /api/suppliers/{supplier_id}` obtiene un proveedor.
- `PATCH /api/suppliers/{supplier_id}/rate` actualiza su tarifa.
- `PATCH /api/suppliers/{supplier_id}/status` actualiza su estado.
- `DELETE /api/suppliers/{supplier_id}` elimina un proveedor (`204`).

La persistencia es TinyDB independiente de auth. Usa
`services/data/suppliers.json` por defecto o `SUPPLIER_DIRECTORY_DB_PATH`. El
seeder de `app/suppliers/seed.py` es explícito e idempotente; no se ejecuta al
arrancar FastAPI. Antes de diagnosticar una lista vacía, verifica la ruta
efectiva del proceso y que el token sea válido: sin credenciales o con JWT
inválido la API responde `401`, no una lista vacía.

## Verificación

Desde la raíz del repositorio:

```bash
PYTHONPATH=packages/shared/python/src:services/api \
SECRET_KEY=... \
AUTH_DB_PATH=$(mktemp -d)/auth.json \
SUPPLIER_DIRECTORY_DB_PATH=$(mktemp -d)/suppliers.json \
python -m unittest discover -s services/api/tests -p 'test_*.py'
```

`SECRET_KEY` es obligatoria: `app/auth/config.py` falla al importarse sin ella.
Las rutas TinyDB temporales son necesarias porque `AuthSemanticTests` e
`IncidentsPublicTests` (`tests/test_auth_unit5.py`) construyen la app real sin
aislar la base de datos y, por defecto, abrirían `services/data/auth.json`.

`TestClient` necesita `httpx2`, declarado en el extra `test` de
`pyproject.toml`. Instálalo con `pip install -e "services/api[test]"` (o
`uv sync --extra test`). La versión instalada de Starlette usa `httpx2` para
crear el cliente de pruebas.

Estado conocido: con el fixture `scripts/incidents-nexova.csv` presente, la
suite completa pasa (verificado en una copia aislada). Sin él, fallan los tests
de Incident Analysis (`test_analysis`, `test_csv_reader`, `test_export`,
`test_cli`, `test_api`, `test_results_export_api`) porque el fixture, entregado
como adjunto del enunciado, nunca se versionó en el historial. La cobertura de
autenticación, perfiles, CORS y Supplier Directory pasa en ambos casos.

Al ejecutar tests, seeders o scripts que abran TinyDB, confirma que usan rutas
temporales/aisladas cuando no se pretende modificar `services/data`.

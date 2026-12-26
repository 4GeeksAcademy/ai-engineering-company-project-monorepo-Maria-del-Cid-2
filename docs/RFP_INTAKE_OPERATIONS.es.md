# Operación local de RFP Intake

Esta guía describe el flujo de RFP de las **Partes 1 y 2**: recepción de PDF, handoff de clasificación, borradores económicos por departamento y evaluación automática. La Parte 3 (aprobaciones humanas y documento final) sigue fuera del alcance.

## Arquitectura y recorrido

1. El backoffice envía un PDF a `POST /api/rfp/tickets`. El endpoint exige extensión `.pdf`, tipo MIME permitido, firma `%PDF-` y tamaño máximo configurable; el valor predeterminado es 25 MiB (`RFP_MAX_PDF_BYTES`). Guarda el archivo bajo `data/raw/` con UUID y crea ticket y metadatos en la base de datos.
2. La API publica la tarea Celery `nexova.rfp.intake` en Redis y responde HTTP 202 con el ID y estado `analizando`. La cola específica es `nexova.rfp.intake`: `rfp-worker` la consume y `incident-analysis-worker` la excluye.
3. El worker convierte el PDF a Markdown mediante MarkItDown y guarda un `.md` junto al PDF. Antes de invocar modelos calcula señales deterministas de legibilidad: caracteres, palabras, frases, líneas y promedio de palabras por frase.
4. El clasificador decide si el documento solicita claramente al menos uno de los servicios soportados: `seleccion`, `capacitacion` o `soporte`. Conserva hechos explícitos; no debe completar campos ausentes ni inferir sede, moneda, volúmenes o fechas. Un documento que no califica queda `descartado` con una razón y no pasa a workers departamentales.
5. Para documentos válidos se ejecutan en paralelo solo los workers de los servicios detectados. Luego se genera una síntesis para Ventas, se persisten metadatos, aspectos clave, información faltante y handoff, y el ticket queda `analisis_completo`.
6. Al persistir el handoff, el worker encola la tarea `nexova.rfp.draft` en la misma cola dedicada. Parte 2 toma el `ticket_id` y el payload guardado; los generadores no vuelven a leer el PDF.
7. Parte 2 genera y evalúa los workstreams activos en paralelo, con un ciclo independiente por departamento. Dentro de cada sección, legibilidad, pertinencia y cumplimiento también se evalúan en paralelo. Una sección fallida vuelve solo a su generador con feedback concreto; se conservan los intentos y se aplica el límite `RFP_DRAFT_MAX_ITERATIONS` (predeterminado: 3). El estado del ticket refleja la actividad agregada: `en_evaluación` si alguna sección se está evaluando; en otro caso, `generando_borrador` mientras quede generación activa.
8. Si todas las secciones pasan, el ticket queda `borrador_listo`. Si alguna agota el límite, queda `needs_human_review`; el último borrador y evaluación se conservan en la fila departamental y en el handoff. Ninguna sección ni ticket se descarta por fallar la evaluación.
9. Los fallos técnicos dejan el ticket en `error` tras los reintentos técnicos de Celery, con mensaje genérico visible; los detalles se registran en logs asociados al `ticket_id`.

El estado y resultados de un ticket autenticado se consultan mediante `GET /api/rfp/tickets/{ticket_id}`. El backoffice utiliza estos endpoints para carga, polling y presentación de resultados.

## Dependencias

La conversión PDF se implementa con `markitdown[pdf]>=0.1.10`, declarado en `services/api/pyproject.toml` y añadido explícitamente a la instalación de la imagen `services/Dockerfile` porque `services/api/requirements.txt` es un snapshot de runtime exportado y puede no recoger automáticamente dependencias agregadas al proyecto. El Dockerfile instala runtime con `uv pip install --system -r requirements.txt` y las dependencias de la aplicación que no estén presentes en ese snapshot.

Para modificar dependencias del proyecto API, desde la raíz ejecuta:

```powershell
cd services/api
uv add 'markitdown[pdf]>=0.1.10'
```

Después revisa y sincroniza el snapshot de runtime y la instalación de la imagen conforme al flujo de dependencias del repositorio; no edites a mano versiones del lockfile. En esta entrega la dependencia ya está declarada; no hace falta volver a añadirla.

## Base de datos y migración

La migración `005_rfp_processing.sql` añade el handoff de Parte 1. La migración `006_rfp_drafting.sql` añade el identificador de tarea para idempotencia, historial/contador, evaluación y preguntas abiertas; amplía el constraint de estado manteniendo los estados previos. Ambas se aplican con el runner idempotente `services/api/scripts/run_rfp_migration.py`.

RFP usa `RFP_DATABASE_URL`; si queda vacía, la aplicación reutiliza `TELEMETRY_DATABASE_URL`. El destino debe ser PostgreSQL de desarrollo autorizado. Esto mantiene inventario en su `DATABASE_URL` actual y evita usar la base de reporting. No imprimas ni compartas credenciales. El runner aplica las migraciones 004, 005 y 006:

```powershell
cd services/api
uv run --env-file ..\..\.env python scripts/run_rfp_migration.py
```

El runtime RFP requiere PostgreSQL; SQLite solo se admite en pruebas aisladas. El runner es idempotente y crea/amplía las tablas RFP sin migrar ni borrar filas existentes. No ejecutes una migración contra producción como parte de una prueba local.

La evaluación de cumplimiento cubre las cinco reglas del briefing: garantía de satisfacción a 90 días, moneda según sede, mínimo de 15 días hábiles en búsqueda ejecutiva, SLA de soporte de 24 horas y anonimización de clientes actuales. Garantía, moneda y SLA tienen verificaciones deterministas; la promesa de cierre ejecutivo se comprueba cuando el borrador identifica explícitamente esa búsqueda. Para detectar nombres de clientes de forma determinista, el llamador puede aportar `current_client_names` en los metadatos de evaluación; actualmente el repositorio no contiene un registro de nombres de clientes actuales, así que el evaluador LLM revisa esa regla en runtime.

## Ejecución local

Desde la raíz, verifica que `.env` local contiene configuración de API, PostgreSQL y Redis requerida por el proyecto, sin compartir sus valores. Levanta los servicios principales:

```powershell
docker compose up -d redis backend incident-analysis-worker rfp-worker interfaces
```

Consulta los servicios y logs sin mostrar secretos ni el contenido de PDFs:

```powershell
docker compose ps
docker compose logs --tail 100 rfp-worker
```

El worker RFP requiere Redis disponible y que la imagen incluya las dependencias de API. Si cambió `services/Dockerfile` o la resolución de dependencias, reconstruye la imagen antes de recrear los workers:

```powershell
docker compose build backend rfp-worker incident-analysis-worker
docker compose up -d backend rfp-worker incident-analysis-worker
```

Usa el backoffice para cargar PDFs de prueba autorizados. En el detalle del ticket, la UI consulta el progreso durante las dos partes y muestra estado, borrador más reciente, evaluación estructurada, preguntas abiertas, feedback e historial de intentos. No se incluyen documentos de clientes en el repositorio ni se deben copiar a un commit. Para comprobación aislada de backend, las pruebas mockean modelos y broker; no sustituyen una prueba manual con un PDF autorizado.

## Pruebas y controles

Regresión completa RFP (desde la raíz, con dependencias de test disponibles):

```powershell
docker compose run --rm --no-deps -v "${PWD}/services/api:/app/services/api" -v "${PWD}/packages/shared/python:/app/packages/shared/python" incident-analysis-worker sh -lc "pip install -q pytest && PYTHONPATH=/app/services/api python -m pytest tests/test_rfp_*.py -q"
```

Validación de sintaxis:

```powershell
docker compose run --rm --no-deps incident-analysis-worker python -m compileall -q /app/services/api/app/rfp /app/services/api/scripts/run_rfp_migration.py
```

Las pruebas automáticas mockean proveedor y broker; no consumen PDFs de cliente. Para una validación manual extremo a extremo, utiliza solo los tres PDFs de ejemplo autorizados, comprueba en la pantalla que cada ticket llega a `borrador_listo` o `needs_human_review`, y verifica que todas las secciones activas conservan borrador y evaluación. Registra qué ticket se comprobó sin copiar el contenido del PDF a logs o incidencias.

## Límites conocidos

- La ubicación implementada del pipeline es `services/api/app/rfp/`, no la ubicación originalmente propuesta `data/pipelines/rfp_intake/`; se mantuvo en la ruta acordada durante la implementación.
- Las métricas llamadas de legibilidad son señales estadísticas simples, no una puntuación lingüística ni garantía de calidad de extracción.
- MarkItDown extrae texto; PDFs escaneados que requieren OCR pueden no producir texto suficiente. No se documenta OCR como capacidad implementada.
- La clasificación y extracción dependen de la salida del modelo y de su configuración. La normalización acepta variantes conocidas y rechaza formatos estructurados no reconocidos; no garantiza extracción perfecta.
- Los workers departamentales corren concurrentemente en hilos del proceso Celery y requieren que las respuestas del modelo se ajusten a esquemas Pydantic estrictos.
- El endpoint de subida escribe el PDF localmente bajo `data/raw/`; el despliegue multiinstancia necesita almacenamiento compartido y duradero con políticas de acceso/retención apropiadas.
- El procesamiento puede dejar el Markdown junto al PDF; los artefactos de entrada/salida locales se ignoran en Git. Define una política operativa de retención antes de producción.
- La Parte 3 (aprobaciones y documento final) no está implementada. El handoff `part2` conserva los resultados para esa etapa futura.
- La deduplicación de una tarea completada se apoya en el estado final e ID de tarea persistido. No hay un endpoint de reencolado ni un recuperador periódico de tickets atascados; diagnostica primero el estado y logs antes de repetir manualmente.
- `RFP_DRAFT_MAX_ITERATIONS` limita intentos de generación por sección. Los reintentos técnicos de Celery son distintos y no cuentan como intentos de evaluación.

## Operación y protección de datos

Sube únicamente PDFs cuyo uso esté autorizado y utiliza datos ficticios para ensayos repetibles. No adjuntes PDFs, Markdown extraído, contenido de OCR ni respuestas completas del modelo a incidencias o logs compartidos. Para diagnosticar, usa `ticket_id`, estado, nombre de worker, timestamps y mensajes técnicos redactados. La cola y el backend deben limitarse a redes internas; los secretos viven en variables locales protegidas y nunca en esta guía.

# Operación local de RFP Intake

Esta guía describe la recepción, procesamiento y consulta de RFPs PDF de la **Parte 1**. El flujo prepara y persiste un análisis y un handoff estructurado; no genera ni evalúa propuestas comerciales (Parte 2) ni gestiona aprobaciones o envío al cliente (Parte 3).

## Arquitectura y recorrido

1. El backoffice envía un PDF a `POST /api/rfp/tickets`. El endpoint exige extensión `.pdf`, tipo MIME permitido, firma `%PDF-` y tamaño máximo configurable; el valor predeterminado es 25 MiB (`RFP_MAX_PDF_BYTES`). Guarda el archivo bajo `data/raw/` con UUID y crea ticket y metadatos en la base de datos.
2. La API publica la tarea Celery `nexova.rfp.intake` en Redis y responde HTTP 202 con el ID y estado `analizando`. La cola específica es `nexova.rfp.intake`: `rfp-worker` la consume y `incident-analysis-worker` la excluye.
3. El worker convierte el PDF a Markdown mediante MarkItDown y guarda un `.md` junto al PDF. Antes de invocar modelos calcula señales deterministas de legibilidad: caracteres, palabras, frases, líneas y promedio de palabras por frase.
4. El clasificador decide si el documento solicita claramente al menos uno de los servicios soportados: `seleccion`, `capacitacion` o `soporte`. Conserva hechos explícitos; no debe completar campos ausentes ni inferir sede, moneda, volúmenes o fechas. Un documento que no califica queda `descartado` con una razón y no pasa a workers departamentales.
5. Para documentos válidos se ejecutan en paralelo solo los workers de los servicios detectados. Luego se genera una síntesis para Ventas, se persisten metadatos, aspectos clave, información faltante y handoff, y el ticket queda `analisis_completo`.
6. Los fallos técnicos dejan el ticket en `error` con mensaje genérico visible; los detalles técnicos se registran en logs del worker asociados al `ticket_id`.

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

La migración PostgreSQL está en `services/api/scripts/migrations/005_rfp_processing.sql`. Extiende `rfp_tickets`, `rfp_metadata` y `rfp_department_sections`, agrega unicidad por ticket/departamento y crea `rfp_handoffs`. Es idempotente mediante `IF NOT EXISTS`/`DROP ... IF EXISTS` y mantiene la validación de estados `analizando`, `descartado`, `analisis_completo` y `error`.

Configura `DATABASE_URL` en el entorno local de API de forma que apunte a la base de desarrollo correcta. No imprimas ni compartas credenciales. Aplicación explícita:

```powershell
cd services/api
uv run --env-file ..\..\.env python scripts/run_rfp_migration.py
```

El script acepta PostgreSQL y SQLite; SQLite se usa en pruebas/desarrollo aislado. No ejecutes una migración contra producción como parte de una prueba local. El esquema debe existir primero para las tablas RFP base; la migración 005 amplía el esquema existente.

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

Usa el backoffice para cargar los PDFs de prueba autorizados. No se incluyen documentos de clientes en el repositorio ni se deben copiar a un commit. Para comprobación aislada de backend, las pruebas API/modelos mockean el broker o el procesamiento; no sustituyen una prueba manual de UI.

## Pruebas y controles

Pruebas enfocadas de API RFP (desde la raíz, con la imagen y dependencias de test disponibles):

```powershell
docker compose run --rm --no-deps -v "${PWD}/services/api:/app/services/api" -v "${PWD}/packages/shared/python:/app/packages/shared/python" incident-analysis-worker sh -lc "pip install -q pytest && PYTHONPATH=/app/services/api python -m pytest tests/test_rfp_schemas.py tests/test_rfp_migration.py tests/test_rfp_processing.py tests/test_rfp_processing_metrics.py tests/test_rfp_intake_api.py -q"
```

Validación de sintaxis:

```powershell
docker compose run --rm --no-deps incident-analysis-worker python -m compileall -q /app/services/api/app/rfp /app/services/api/scripts/run_rfp_migration.py
```

La validación funcional de aceptación incluyó tres PDFs de ejemplo cargados por la persona usuaria desde el backoffice. La suite enfocada de cierre registró 18 pruebas aprobadas; `compileall` y `git diff --check` también pasaron. Las pruebas automáticas no consumen los PDFs de cliente ni hacen llamadas reales al proveedor si sus dependencias están simuladas.

## Límites conocidos

- La ubicación implementada del pipeline es `services/api/app/rfp/`, no la ubicación originalmente propuesta `data/pipelines/rfp_intake/`; se mantuvo en la ruta acordada durante la implementación.
- Las métricas llamadas de legibilidad son señales estadísticas simples, no una puntuación lingüística ni garantía de calidad de extracción.
- MarkItDown extrae texto; PDFs escaneados que requieren OCR pueden no producir texto suficiente. No se documenta OCR como capacidad implementada.
- La clasificación y extracción dependen de la salida del modelo y de su configuración. La normalización acepta variantes conocidas y rechaza formatos estructurados no reconocidos; no garantiza extracción perfecta.
- Los workers departamentales corren concurrentemente en hilos del proceso Celery y requieren que las respuestas del modelo se ajusten a esquemas Pydantic estrictos.
- El endpoint de subida escribe el PDF localmente bajo `data/raw/`; el despliegue multiinstancia necesita almacenamiento compartido y duradero con políticas de acceso/retención apropiadas.
- El procesamiento puede dejar el Markdown junto al PDF; los artefactos de entrada/salida locales se ignoran en Git. Define una política operativa de retención antes de producción.
- La Parte 2 (propuesta) y Parte 3 (aprobación/envío) no están implementadas en este alcance. El handoff persistido es el límite de Parte 1.
- La idempotencia/reintento de tareas y la recuperación automática de tickets atascados no se presentan como garantías de esta versión.

## Operación y protección de datos

Sube únicamente PDFs cuyo uso esté autorizado y utiliza datos ficticios para ensayos repetibles. No adjuntes PDFs, Markdown extraído, contenido de OCR ni respuestas completas del modelo a incidencias o logs compartidos. Para diagnosticar, usa `ticket_id`, estado, nombre de worker, timestamps y mensajes técnicos redactados. La cola y el backend deben limitarse a redes internas; los secretos viven en variables locales protegidas y nunca en esta guía.

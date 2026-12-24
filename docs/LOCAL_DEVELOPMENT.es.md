# Guía local de desarrollo y pruebas de Nexova

Esta guía reúne los comandos para arrancar el stack local, consultar servicios y probar opciones adicionales. Está pensada para desarrollo local con Docker Compose en PowerShell; **no es una guía de despliegue**. Incluye el flujo normal de Nexova Responde conectado al Incident Manager local. Para el MCP aislado con API y tickets ficticios, sigue [`LOCAL_MCP_TESTING.es.md`](./LOCAL_MCP_TESTING.es.md).

## 1. Requisitos y configuración

- Docker Desktop instalado y en ejecución (Docker Compose v2: comando `docker compose`).
- Ejecutar los comandos desde la raíz del repositorio.
- Archivo `.env` local configurado según `.env.example`. No publiques ni compartas `.env` ni sus secretos. El Compose principal requiere valores para la base de datos de reporting, red Docker y puertos de UI/API.
- Para la UI, API y servicios auxiliares, revisar los valores `WEBSITE_PORT`, `BACKOFFICE_PORT`, `BACKEND_PORT`, `PREFECT_PORT` y `DOCKER_NETWORK_NAME` del `.env`. Los puertos de UI/API no tienen valor predeterminado en el Compose: esta guía no asume que sean `3000`/`3001`/`8000` si el `.env` los cambia.
- Para Nexova Responde conectado a datos locales reales, deben existir además `.env.mcp.local` (configuración local de Keycloak) y en `.env` la configuración del agente (`MCP_KEYCLOAK_AGENT_CLIENT_SECRET`, `SUPPORT_MCP_URL`, `SUPPORT_MCP_TOKEN_URL`, `SUPPORT_MCP_CLIENT_ID`) junto con las credenciales API de servicio (`NEXOVA_API_USERNAME`, `NEXOVA_API_PASSWORD`, `NEXOVA_API_WRITER_USERNAME`, `NEXOVA_API_WRITER_PASSWORD`). No imprimas estos valores en la terminal ni los compartas. Las cuentas API deben tener los roles de mínimo privilegio `mcp_readonly` y `mcp_incident_writer`, respectivamente.

Comprueba que Docker responde y valida la configuración ya interpolada sin imprimir el contenido de `.env`:

```powershell
docker version
docker compose config --quiet
```

Si aún no tienes `.env`, crea una copia de la plantilla y completa los valores requeridos; no sobrescribas un `.env` existente:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

## 2. Arrancar el stack principal

```powershell
docker compose up -d --build
```

Esto construye y arranca los servicios del Compose principal: interfaces (web y backoffice), backend, Redis, Qdrant, base de datos de reporting, Prefect, workers y planificadores. Algunos procesos auxiliares no exponen puertos al host. Los servicios que usan conexiones externas también requieren sus variables/servicios configurados.

Ver estado y logs:

```powershell
docker compose ps
docker compose logs --tail 100 backend
docker compose logs -f backend
```

Para ver logs de otro servicio, sustituye `backend` por su nombre (por ejemplo `interfaces`, `incident-analysis-worker`, `reporting-worker`, `prefect-server`, `redis` o `qdrant`). Termina el seguimiento de logs con `Ctrl+C`.

## 3. Puertos publicados y acceso local

El Compose declara los siguientes puertos. Para los marcados como variables, el **puerto del host** se toma de `.env`; el valor tras `:` es el puerto dentro del contenedor.

| Servicio / uso | Puerto en host | Acceso / observaciones |
|---|---:|---|
| Web pública | `${WEBSITE_PORT}` | Navegador: `http://localhost:<WEBSITE_PORT>` |
| Backoffice | `${BACKOFFICE_PORT}` | Navegador: `http://localhost:<BACKOFFICE_PORT>` |
| Backend FastAPI | `${BACKEND_PORT}` | API en el puerto interno 8000; ruta/docs según configuración de la API |
| Prefect UI/API | `${PREFECT_PORT}` (por defecto 4200) | `http://localhost:<PREFECT_PORT>` |
| Flower (Celery) | 5555 | `http://localhost:5555`; enlazado solo a `127.0.0.1` |
| Redis | 6379 | Solo si se necesita conexión desde el host; Redis no debe exponerse a redes no confiables |
| Qdrant REST | 6333 | `http://localhost:6333`; enlazado solo a `127.0.0.1` |
| Qdrant gRPC | 6334 | Enlazado solo a `127.0.0.1` |

El Compose principal **no publica** la base de datos `reporting-db` ni los workers. No abras puertos en el firewall para servicios de desarrollo: son accesos locales. Redis, Flower y Qdrant tienen publicaciones ligadas a loopback en la configuración actual. Para inspeccionar los puertos efectivos tras interpolar `.env`:

```powershell
docker compose ps
```

### Puertos de flujos opcionales

| Opción | Puerto host | Cómo habilitarla |
|---|---:|---|
| PostgreSQL desechable para pruebas de integración | 55432 | `--profile integration` (solo temporal; datos en `tmpfs`) |
| Keycloak local para Nexova Responde | 8081 | Compose `docker-compose.mcp.yml`; solo loopback |
| API aislada MCP de pruebas | 8002 | Compose `docker-compose.mcp-test.yml`; solo loopback |
| Servidor MCP local (Incident Manager real) | 8080 | Proceso Python en el host, no está incluido en los Compose; mantenerlo en ejecución mientras se use Responde |

En el flujo local habitual no hace falta abrir estos puertos al exterior ni añadir reglas de firewall. La API local configurada para el MCP es `http://127.0.0.1:8000`; el backend en Docker accede al MCP/Keycloak del host mediante `host.docker.internal`.

## 4. Arrancar Nexova Responde con Incident Manager local

Este flujo utiliza los incidentes actuales de Incident Manager, no la API de pruebas de `8002`. Ejecuta los pasos desde la raíz del repositorio.

### 4.1 Iniciar el stack principal

```powershell
docker compose --env-file .env up -d --build
docker compose ps
```

### 4.2 Iniciar Keycloak local

En la misma terminal:

```powershell
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local up -d
```

No uses `--remove-orphans`: otros Compose pueden compartir el nombre de proyecto. Este comando no debe usarse para limpiar los demás contenedores.

### 4.3 Iniciar el servidor MCP en el host

Abre **otra ventana de PowerShell**, navega a la raíz del repositorio y ejecuta el bloque siguiente. El MCP corre como proceso Python independiente, no como parte del Compose. La ventana debe permanecer abierta mientras uses Nexova Responde.

```powershell
$root = (Get-Location).Path
$env:KEYCLOAK_ISSUER = "http://localhost:8081/realms/nexova-mcp"
$env:MCP_AUDIENCE = "nexova-support-mcp"
$env:MCP_PUBLIC_URL = "http://localhost:8080/mcp"
$env:NEXOVA_API_BASE_URL = "http://127.0.0.1:8000"
$env:ALLOW_INSECURE_LOCAL_OIDC = "true"
$env:PYTHONPATH = Join-Path $root "mcps/incident-inventory-mcp"

Get-Content .env | ForEach-Object {
	if ($_ -match "^(NEXOVA_API_USERNAME|NEXOVA_API_PASSWORD|NEXOVA_API_WRITER_USERNAME|NEXOVA_API_WRITER_PASSWORD)=(.*)$") {
		[Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
	}
}

& (Join-Path $root "mcps/incident-inventory-mcp/.venv/Scripts/python.exe") -m incident_inventory_mcp
```

Si no existe `mcps/incident-inventory-mcp/.venv`, consulta el README del MCP para preparar su entorno; no sustituyas `.env` por `.env.mcp.test.local` en este flujo real. Detén el proceso MCP con `Ctrl+C` cuando termines.

### 4.4 Abrir y comprobar

- Backoffice: `http://localhost:<BACKOFFICE_PORT>` (usar el valor efectivo de `.env`; suele configurarse como `3001`).
- Web: `http://localhost:<WEBSITE_PORT>`.
- Nexova Responde necesita que backend, Keycloak y MCP estén disponibles a la vez.
- Comprueba una consulta de lectura desde el backoffice. No uses herramientas de creación/cambio de estado para una prueba contra incidentes reales.

El backend Compose usa los valores MCP del `.env` (URL del MCP, URL de token, client ID y secreto) y estos deben concordar con Keycloak/MCP locales. Si cambias esa configuración, recrea solo el backend para aplicarla:

```powershell
docker compose --env-file .env up -d --force-recreate backend
```

No hace falta recrear el resto del stack para ese cambio.

## 5. Opciones y pruebas específicas

### Qdrant

Qdrant forma parte del stack principal. Para arrancar únicamente Qdrant:

```powershell
docker compose up -d qdrant
```

Comprobar disponibilidad:

```powershell
Invoke-WebRequest http://127.0.0.1:6333/readyz -UseBasicParsing
```

### Análisis de incidentes / Celery

El worker de análisis, Redis y Flower se inician con el stack principal. Consultar Flower en `http://localhost:5555` y seguir el worker:

```powershell
docker compose logs -f incident-analysis-worker
```

### Flujos de reporting / Prefect

Prefect y el worker de reporting se inician con el stack principal. Abre `http://localhost:<PREFECT_PORT>` (por defecto `4200`). Para registrar/desplegar los flujos según la configuración del proyecto:

```powershell
docker compose --profile reporting-setup run --rm reporting-deployer
```

### Pruebas de integración de job runner con PostgreSQL efímero

Esta opción usa una base desechable en `127.0.0.1:55432`, independiente de la base persistente de reporting. Desde PowerShell:

```powershell
docker compose --profile integration up -d --wait postgres-integration
$env:JOB_RUNNER_TEST_DATABASE_URL = 'postgresql://phase3_test:phase3_test_only@127.0.0.1:55432/test_job_runner'
services/api/.venv/Scripts/python.exe -m pytest services/tests/test_postgres_job_runner_integration.py -q
docker compose --profile integration down
Remove-Item Env:JOB_RUNNER_TEST_DATABASE_URL
```

La guía ampliada y las precauciones están en [`services/PHASE3_OPERATIONS.md`](../services/PHASE3_OPERATIONS.md). No apuntes las pruebas a producción, Supabase ni a la base normal de reporting.

### Nexova Responde con MCP de prueba (API ficticia aislada)

Usa [`LOCAL_MCP_TESTING.es.md`](./LOCAL_MCP_TESTING.es.md) para los pasos ordenados, variables locales requeridas, aprovisionamiento de identidades, arranque del servidor MCP, prueba con el ticket ficticio y diagnóstico. Esa guía utiliza Keycloak `8081`, API aislada `8002` y MCP `8080`; no son los puertos de un despliegue productivo.

## 6. Parar servicios

Detener contenedores sin eliminar volúmenes:

```powershell
docker compose down
```

Para detener solo un servicio (sin bajar el resto):

```powershell
docker compose stop backend
```

`docker compose down` **no borra los volúmenes nombrados**, por lo que la base de reporting, Qdrant y Redis conservan sus datos. No añadas `-v` salvo que quieras eliminar deliberadamente esos datos. Para detener Keycloak local sin borrar su volumen:

```powershell
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local stop
```

El MCP del host se detiene con `Ctrl+C` en la ventana donde está ejecutándose. El Compose aislado de pruebas se detiene siguiendo [`LOCAL_MCP_TESTING.es.md`](./LOCAL_MCP_TESTING.es.md).

## 7. Límites y mantenimiento de esta guía

El stack y los puertos pueden cambiar: confirma siempre los mapeos vigentes en `docker-compose.yml`, `docker-compose.mcp.yml` y `docker-compose.mcp-test.yml`, así como los valores no secretos del `.env` local. Esta guía cubre las opciones locales declaradas en Compose; no sustituye las instrucciones de configuración de proveedores externos, secretos, migraciones ni despliegue.

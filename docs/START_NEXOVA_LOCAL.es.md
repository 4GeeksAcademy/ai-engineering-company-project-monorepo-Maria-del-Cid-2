# Arrancar Nexova localmente (paso a paso)

Guía rápida para levantar **el stack local definido por Docker Compose** en PowerShell. Ejecuta cada paso en orden desde la raíz del repositorio. No es una guía de despliegue ni abre puertos del firewall: los servicios quedan disponibles en tu máquina local según sus mapeos.

## Antes de empezar

- Inicia Docker Desktop y espera a que esté listo.
- Debe existir un `.env` local válido, configurado a partir de `.env.example`. Si no existe, créalo y completa los valores requeridos antes de continuar. No compartas el archivo ni sus secretos.
- Comprueba que estás en la raíz del repositorio (donde está `docker-compose.yml`).

```powershell
Set-Location "RUTA\AL\REPOSITORIO"
docker version
docker compose config --quiet
```

`docker compose config --quiet` valida la configuración local; si falla, revisa los valores requeridos del `.env` antes de seguir.

## Arranque completo del stack principal

### 1. Construir y arrancar todos los servicios principales

```powershell
docker compose up -d --build
```

Espera a que terminen las imágenes y los contenedores. Este comando incluye web y backoffice, API/backend, Redis, Qdrant, base de datos de reporting, Prefect y workers/planificadores definidos en el Compose principal.

### 2. Comprobar que están en marcha

```powershell
docker compose ps
```

Los servicios deben aparecer como `Up` o `running`; espera un poco si alguno aún está inicializando. Para revisar errores del backend:

```powershell
docker compose logs --tail 100 backend
```

Para ver en vivo los logs de otro contenedor, sustituye `backend` por su nombre, por ejemplo `interfaces` o `incident-analysis-worker`. Para salir del seguimiento de logs, pulsa `Ctrl+C`.

### 3. Abrir las interfaces

Los puertos de la web, el backoffice y el backend los eliges en tu `.env`; el Compose no fija números para ellos. Para ver **solo esos valores** sin mostrar el resto de la configuración ni secretos, ejecuta:

```powershell
Select-String -Path .env -Pattern '^(WEBSITE_PORT|BACKOFFICE_PORT|BACKEND_PORT|PREFECT_PORT)='
```

Usa los números que aparezcan a la derecha de `=`:

- Web pública: `http://localhost:<valor de WEBSITE_PORT>` (contenedor: puerto `3000`)
- Backoffice: `http://localhost:<valor de BACKOFFICE_PORT>` (contenedor: puerto `3001`)
- Backend: `http://localhost:<valor de BACKEND_PORT>` (contenedor: puerto `8000`)
- Prefect: `http://localhost:<valor de PREFECT_PORT>`; si no configuraste `PREFECT_PORT`, usa `http://localhost:4200`.
- Flower/Celery: `http://localhost:5555`

Los valores de la tabla de puertos más abajo deben ser los mismos que tienes en `.env` para web, backoffice y backend. No hay un número único que pueda indicarse aquí: depende de la configuración de tu copia local.

El stack principal ya queda activo. Redis, Qdrant y los workers son componentes internos; no requieren abrir páginas web para que arranquen.

## Arrancar Nexova Responde contra Incident Manager

Este flujo consulta el **Incident Manager principal**, cuyo almacenamiento por defecto es `services/data/incidents.json`. No arranques `docker-compose.mcp-test.yml`: ese Compose usa una API y un volumen de prueba separados que no contienen los tickets del backoffice.

### Cada vez que vuelvas a levantar el proyecto

1. Arranca el stack principal según el paso 1 de arriba.
2. Arranca Keycloak local:
   ```powershell
   docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local up -d
   ```
3. Inicia el servidor MCP en una terminal PowerShell aparte con la configuración local indicada más abajo. Déjala abierta mientras uses Nexova Responde.
4. Si cambiaste el `.env` o Keycloak/MCP no responde, recrea solo el backend:
   ```powershell
   docker compose up -d --force-recreate backend
   ```

Las cuentas y los datos locales se conservan al reiniciar mientras no borres los archivos/bases ni uses `down -v`. Si el agente funcionaba anteriormente, **no crees otra vez las cuentas MCP**: el requisito es que ya exista una cuenta de lectura `mcp_readonly` y, para crear/cambiar tickets, una cuenta distinta `mcp_incident_writer`. El MCP prueba esas credenciales contra la API principal.

Usa datos locales de desarrollo; no apuntes este flujo a producción.

### 1. (Opcional) Cargar el histórico de Incident Manager

El seed histórico es explícito: no se ejecuta automáticamente al arrancar. Si esperas que tickets del CSV aparezcan en Incident Manager y aún no los has cargado, desde la raíz ejecuta:

```powershell
$env:PYTHONPATH = 'packages/shared/python/src;services/api'
uv run --project services/api python scripts/seed_incidents.py
```

Este seed carga el CSV oficial en el almacenamiento persistente principal (`services/data/incidents.json` por defecto). Ejecútalo solo en el entorno local de desarrollo; es idempotente respecto a las filas sembradas, pero escribe en la base local. No establezcas `INCIDENTS_DB_PATH` a una ubicación de producción.

Ejecuta los pasos siguientes desde la raíz del repositorio, después de haber arrancado el stack principal.

Keycloak queda disponible en `http://localhost:8081` (solo loopback). Si este es el primer arranque, el realm local importa el cliente `nexova-support-agent` y el secreto de `.env.mcp.local`.

### Configurar la conexión MCP de Nexova

En el `.env` del stack principal deben estar configurados:

```dotenv
SUPPORT_MCP_URL=http://host.docker.internal:8080/mcp
SUPPORT_MCP_TOKEN_URL=http://host.docker.internal:8081/realms/nexova-mcp/protocol/openid-connect/token
SUPPORT_MCP_CLIENT_ID=nexova-support-agent
MCP_KEYCLOAK_AGENT_CLIENT_SECRET=<el mismo secreto local del cliente en .env.mcp.local>
```

No pegues aquí ni compartas el secreto. `host.docker.internal` permite que el backend, que corre dentro de Docker, alcance Keycloak y MCP en Windows.

### Configurar la conexión del servidor MCP a la API principal

El proceso MCP corre en el host Windows. Debe usar `http://localhost:<BACKEND_PORT>` (reemplaza el marcador por el valor de `BACKEND_PORT` de `.env`) y las credenciales de servicio ya existentes de la API principal. Usa una cuenta `mcp_readonly` para lectura y una cuenta distinta `mcp_incident_writer` para escrituras. **No uses los datos de `.env.mcp.test.local` ni el puerto `8002`** en este flujo. No uses el token Keycloak como contraseña de la API.

### Arrancar el servidor MCP en una segunda terminal

Abre una segunda ventana de PowerShell en la raíz del repositorio y ejecuta el bloque completo siguiente. Mantén esa ventana abierta mientras uses Nexova Responde; el servidor atiende en el puerto `8080`. Introduce los mismos valores/cuentas de servicio que configuraste en el paso anterior; no se leen credenciales de `.env.mcp.test.local`.

```powershell
$ErrorActionPreference = 'Stop'
$env:ALLOW_INSECURE_LOCAL_OIDC = 'true'
$env:KEYCLOAK_ISSUER = 'http://localhost:8081/realms/nexova-mcp'
$env:MCP_AUDIENCE = 'nexova-support-mcp'
$env:MCP_PUBLIC_URL = 'http://localhost:8080/mcp'
$env:NEXOVA_API_BASE_URL = 'http://localhost:<BACKEND_PORT>' # Sustituye por BACKEND_PORT de .env
$env:NEXOVA_API_USERNAME = '<correo-cuenta-mcp-readonly>'
$env:NEXOVA_API_PASSWORD = '<contraseña-cuenta-mcp-readonly>'
$env:NEXOVA_API_WRITER_USERNAME = '<correo-cuenta-mcp-incident-writer>'
$env:NEXOVA_API_WRITER_PASSWORD = '<contraseña-cuenta-mcp-incident-writer>'
Set-Location mcps/incident-inventory-mcp
.\.venv\Scripts\python.exe -m incident_inventory_mcp
```

### 5. Configurar el cliente MCP del backend y probar

En el `.env` del stack principal configura `SUPPORT_MCP_URL=http://host.docker.internal:8080/mcp`, `SUPPORT_MCP_TOKEN_URL=http://host.docker.internal:8081/realms/nexova-mcp/protocol/openid-connect/token`, `SUPPORT_MCP_CLIENT_ID=nexova-support-agent` y `MCP_KEYCLOAK_AGENT_CLIENT_SECRET` con el secreto local correspondiente al cliente `nexova-support-agent` del realm. `host.docker.internal` es necesario porque el backend corre dentro de Docker y MCP/Keycloak en el host. No pongas el secreto en esta guía. Si cambias `.env`, recrea el backend:

```powershell
docker compose up -d --force-recreate backend
```

Comprueba que el backend principal responde (sustituye `<BACKEND_PORT>` por el valor de `.env`) y que el proceso MCP escucha. El primer comando comprueba la API local; el segundo, ejecútalo en otra terminal mientras MCP sigue activo:

```powershell
Invoke-WebRequest http://127.0.0.1:<BACKEND_PORT>/openapi.json -UseBasicParsing
Get-NetTCPConnection -State Listen -LocalPort 8080
```

Inicia sesión en el backoffice y pregunta por un ID que veas en **Incident Manager**. Si el agente dice que no encuentra el recurso, comprueba que ese ID existe en la API principal y que MCP apunta a `http://host.docker.internal:<BACKEND_PORT>`, no a la API de prueba. Revisa `docker compose logs --tail 100 backend` y la salida de la terminal MCP; no compartas logs que puedan contener tokens o secretos.

### Detener el flujo MCP

Detén el servidor MCP con `Ctrl+C` en su terminal. Desde la raíz del repositorio, detén Keycloak:

```powershell
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local down
```

El comando conserva el volumen de Keycloak. No añadas `-v` salvo que quieras borrar deliberadamente su estado local.

## Puertos locales publicados

Estos son los puertos que conviene tener **disponibles en tu ordenador** para los servicios que quieras utilizar. No significa que debas abrirlos al exterior ni crear reglas públicas en el firewall. Los tres primeros dependen de tu `.env`.

| Servicio | Puerto local | ¿Cuándo lo necesitas? |
|---|---:|---|
| Web pública | `WEBSITE_PORT` (valor de `.env`) | Para abrir la web |
| Backoffice | `BACKOFFICE_PORT` (valor de `.env`) | Para operar Nexova |
| Backend API | `BACKEND_PORT` (valor de `.env`; interno `8000`) | Acceso local a la API |
| Prefect UI/API | `PREFECT_PORT` (por defecto `4200`) | Para ver/administrar flujos Prefect |
| Flower | `5555` | Para monitorizar tareas Celery; solo loopback (`127.0.0.1`) |
| Redis | `6379` | Solo si una herramienta del host necesita conectarse; mantener local |
| Qdrant REST | `6333` | Solo si necesitas consultar Qdrant desde el host; loopback |
| Qdrant gRPC | `6334` | Solo si un cliente gRPC local lo necesita; loopback |
| Keycloak de desarrollo | `8081` | Solo para la opción MCP; loopback |
| Servidor MCP | `8080` | Solo para la opción MCP; proceso Python local |

La base de datos `reporting-db` y los workers **no publican puertos al host**. PostgreSQL temporal de integración (`55432`) tampoco forma parte del arranque normal: solo se inicia para esa prueba concreta. Confirma los puertos y las direcciones de enlace en `docker compose ps` y en los archivos Compose; no expongas Redis, bases de datos ni servicios de desarrollo a redes no confiables.

## Parar Nexova

Para detener el stack principal y conservar los volúmenes (datos):

```powershell
docker compose down
```

Si activaste Nexova Responde, detén el proceso MCP con `Ctrl+C` en su terminal y baja Keycloak:

```powershell
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local down
```

**No uses `docker compose down -v`** salvo que quieras borrar deliberadamente los datos persistentes.

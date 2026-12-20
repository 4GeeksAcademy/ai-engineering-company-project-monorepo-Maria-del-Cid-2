# Puesta en marcha local: Nexova Responde con MCP de pruebas

Esta guía conecta el backoffice con el servidor MCP y una API **aislada de pruebas**. No apunta a tickets ni inventario reales. El fixture incluye el ticket ficticio `1`. No uses credenciales de producción ni publiques los archivos `.env`.

## Requisitos

- Docker Desktop en ejecución.
- Archivos locales ignorados por Git ya preparados: `.env` (configuración del stack/backend), `.env.mcp.local` (Keycloak local) y `.env.mcp.test.local` (API aislada). No compartas su contenido.
- Entorno Python del MCP disponible en `mcps/incident-inventory-mcp/.venv`.
- El cliente `nexova-support-agent` y su secreto deben coincidir entre el realm local y el `.env` que carga el backend. La URL MCP del backend debe ser `http://host.docker.internal:8080/mcp`; su URL de token debe ser `http://host.docker.internal:8081/realms/nexova-mcp/protocol/openid-connect/token`.

> El flujo de abajo usa HTTP solo para desarrollo local. No es una configuración de despliegue.

## Arranque (PowerShell)

Ejecuta los comandos desde la raíz del repositorio, en el orden indicado.

### 1. Stack principal

```powershell
docker compose up -d --build
```

Backoffice: `http://localhost:3000`. Backend: puerto `8000`.

### 2. Keycloak de desarrollo

```powershell
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local up -d
```

Keycloak se publica solo en loopback, puerto `8081`. Que la consola web abra no valida por sí solo la configuración OAuth del backend.

### 3. API MCP aislada

```powershell
docker compose --env-file .env.mcp.test.local -f docker-compose.mcp-test.yml --profile mcp-test up -d
```

La API se publica en `127.0.0.1:8002` (puerto interno `8000`). No añadas `--remove-orphans`: los otros archivos Compose describen servicios distintos.

### 4. Provisionar/verificar identidades de servicio de prueba

Ejecuta una vez tras crear o recrear el volumen de la API de pruebas; es seguro repetirlo para verificar/actualizar las cuentas:

```powershell
.\scripts\provision_mcp_test_accounts.ps1
```

Debe confirmar `mcp_readonly` y `mcp_incident_writer`. El script usa los secretos de `.env.mcp.test.local` sin imprimirlos.

### 5. Servidor MCP

El MCP no está incluido en los Compose anteriores: se ejecuta como proceso Python independiente en el host. Abre una nueva terminal PowerShell en la raíz, carga las cuentas de API aislada y arráncalo:

```powershell
$ErrorActionPreference = 'Stop'
Get-Content .env.mcp.test.local | ForEach-Object {
    if ($_ -match '^\s*([^#=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2], 'Process')
    }
}
$env:ALLOW_INSECURE_LOCAL_OIDC = 'true'
$env:KEYCLOAK_ISSUER = 'http://localhost:8081/realms/nexova-mcp'
$env:MCP_AUDIENCE = 'nexova-support-mcp'
$env:MCP_PUBLIC_URL = 'http://localhost:8080/mcp'
$env:NEXOVA_API_BASE_URL = 'http://localhost:8002'
$env:NEXOVA_API_USERNAME = $env:MCP_TEST_READ_EMAIL
$env:NEXOVA_API_PASSWORD = $env:MCP_TEST_READ_PASSWORD
$env:NEXOVA_API_WRITER_USERNAME = $env:MCP_TEST_WRITER_EMAIL
$env:NEXOVA_API_WRITER_PASSWORD = $env:MCP_TEST_WRITER_PASSWORD
if (-not $env:NEXOVA_API_USERNAME -or -not $env:NEXOVA_API_WRITER_USERNAME) {
    throw 'No se encontraron las cuentas de prueba en .env.mcp.test.local'
}
Set-Location mcps/incident-inventory-mcp
.\.venv\Scripts\python.exe -m incident_inventory_mcp
```

Deja esta terminal abierta mientras uses Nexova Responde. El proceso debe permanecer en ejecución y atender el puerto `8080`. Deténlo con `Ctrl+C`.

### 6. Backend y prueba

El backend debe tener configurados en su `.env` local `SUPPORT_MCP_URL`, `SUPPORT_MCP_TOKEN_URL`, `SUPPORT_MCP_CLIENT_ID=nexova-support-agent` y el secreto `MCP_KEYCLOAK_AGENT_CLIENT_SECRET` correspondiente al cliente del realm local. No copies secretos a esta guía. Si cambias el `.env`, recrea el backend para que Docker Compose recoja las variables:

```powershell
docker compose up -d --force-recreate backend
```

Inicia sesión en el backoffice y pregunta por el ticket ficticio `1`.

## Comprobaciones y diagnóstico

Comprueba los contenedores activos:

```powershell
docker compose ps
```

Comprueba la API aislada desde el host:

```powershell
Invoke-WebRequest http://127.0.0.1:8002/openapi.json -UseBasicParsing
```

Comprueba el proceso MCP en otra terminal:

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8080
```

Si la respuesta falla, revisa el log del backend mientras repites la consulta:

```powershell
docker compose logs --tail 100 backend
```

Busca `support_mcp_lookup` y su `outcome`: `access_denied` suele indicar credenciales/scopes; `timeout` o `unavailable`, conectividad o servicio caído; `invalid_response`, configuración o respuesta inesperada. Revisa también la salida de la terminal MCP. No compartas logs que incluyan tokens, contraseñas u otros secretos.

## Parada

Detén el proceso MCP con `Ctrl+C`. Para detener los contenedores (los volúmenes de datos se conservan):

```powershell
docker compose --env-file .env.mcp.test.local -f docker-compose.mcp-test.yml --profile mcp-test down
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local down
docker compose down
```

No añadas `-v` salvo que quieras borrar deliberadamente los volúmenes, incluido el fixture de pruebas. Para volver a usar la aplicación, repite el arranque desde el paso 1; el paso 4 solo es necesario si se creó/recreó el volumen de la API de pruebas o se deben reparar las cuentas.

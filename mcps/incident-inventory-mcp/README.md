# Nexova Incident and Inventory MCP

Para el procedimiento completo de arranque local de Nexova Responde con la API MCP aislada de pruebas (incluidos Keycloak, credenciales locales, diagnóstico y parada), consulta la [guía de puesta en marcha local](../../docs/LOCAL_MCP_TESTING.es.md).

Servicio Python independiente que publica herramientas de Incident Manager y
lectura de stock por Streamable HTTP en `/mcp`. Todas las rutas MCP requieren
un access token JWT de Keycloak. El servicio publica Protected Resource
Metadata y usa `mcpauth`; no activa la autenticación integrada de FastMCP.

## Configuración requerida

Copiar `.env.example` a un fichero local excluido de Git y sustituir todos los
valores ficticios. El repositorio incluye un realm Keycloak local de desarrollo
en `mcps/keycloak-dev/realm`; no es configuración de producción. Para otros
entornos, `KEYCLOAK_ISSUER` debe ser el issuer exacto del realm (incluido
`/realms/<realm>`), y `MCP_PUBLIC_URL` la URL HTTPS completa terminada en
`/mcp`. En local solo se permite HTTP con `ALLOW_INSECURE_LOCAL_OIDC=true`;
OAuth sigue siendo obligatorio.

## Keycloak local

Keycloak se ejecuta por separado para no modificar el compose normal del
backoffice. Copiar `.env.mcp.example` a `.env.mcp.local`, sustituir cada
placeholder por un valor aleatorio distinto y arrancarlo:

```powershell
docker compose -f docker-compose.mcp.yml --env-file .env.mcp.local up -d
```

El puerto `8081` queda ligado solo a `127.0.0.1`. El primer arranque importa el
realm `nexova-mcp`; no habilita auto-registro de usuarios. Abrir
`http://localhost:8081/admin` y revisa los tres clientes (`nexova-support-agent`,
`mcp-playground-test` y `mcp-wrong-audience-test`). Los secretos se insertan
desde `.env.mcp.local` al importar el realm y no forman parte del JSON
versionado. El volumen `mcp_keycloak_dev_data` conserva el realm y los secretos
entre reinicios. `docker compose -f docker-compose.mcp.yml down` lo conserva;
`down -v` elimina ese estado y obliga a importar de nuevo el realm.

Para MCP Playground, Keycloak también debe ser alcanzable desde fuera. Publica
temporalmente el puerto 8081 y arranca/recrea Keycloak con el origen HTTPS exacto
del túnel para que los tokens anuncien ese issuer, en vez de `localhost`:

```powershell
$env:MCP_KEYCLOAK_PUBLIC_URL = 'https://<host-publico-del-puerto-8081>'
docker compose --env-file .env.mcp.local -f docker-compose.mcp.yml up -d --force-recreate keycloak-mcp-dev
```

Configura `KEYCLOAK_ISSUER` del servicio MCP con ese mismo origen y
`/realms/nexova-mcp`. Comprueba `issuer`, `token_endpoint` y `jwks_uri` en
`/.well-known/openid-configuration` antes de emitir tokens. Para volver al modo
local, elimina `MCP_KEYCLOAK_PUBLIC_URL` del entorno y recrea el contenedor. No
mantengas públicos los túneles después de la validación.

## API aislada para pruebas MCP

No uses las cuentas ni el almacenamiento del backoffice para Playground. La
API de prueba usa un volumen TinyDB propio para autenticación/incidentes y
SQLite para inventario; solo escucha en `127.0.0.1:8002`. El fixture crea un
administrador temporal, el ticket ficticio `1` y tres productos `NXV-MCP-TEST-*`
(incluye stock cero y dos nombres ambiguos). No carga datos de Nexova.

Después de tener la imagen backend local construida, prepara credenciales
aleatorias locales y levanta el contenedor aislado:

```powershell
.\scripts\new_mcp_test_env.ps1
docker compose --project-name nexova-mcp-test --env-file .env.mcp.test.local -f docker-compose.mcp-test.yml --profile mcp-test up -d
.\scripts\provision_mcp_test_accounts.ps1
```

Los dos scripts no imprimen contraseñas ni tokens. La cuenta administrativa
existe solo dentro del volumen de prueba; las cuentas de lectura/escritura se
crean por `POST /api/users` y reciben sus roles con `PUT /api/users/{id}`. El
servicio MCP debe apuntar a `http://localhost:8002` y usar los emails/passwords
de lectura y escritura guardados en `.env.mcp.test.local`. Ese fichero está
ignorado por Git. Al terminar la validación, detén el contenedor; eliminar el
volumen borra el fixture y obliga a generarlo de nuevo.

El cliente del agente puede solicitar lectura de tickets, creacion y cambio de estado de tickets, ademas de lectura de inventario. El cliente de Playground conserva scopes de lectura y escritura de tickets para pruebas. El tercer cliente firma un token con audiencia distinta para comprobar que MCP lo rechaza. Todos estan separados; no se usa el token de Keycloak para llamar a la API Nexova.

El Playground web permite añadir un header Bearer. Para probarlo, obtener un
token de `mcp-playground-test` desde
`http://localhost:8081/realms/nexova-mcp/protocol/openid-connect/token` con el
grant `client_credentials` y pedir los scopes necesarios. Pegar únicamente ese
token temporal en Playground; no introducir allí el secreto del cliente.
Playground guarda los headers en `sessionStorage` durante la sesión y conecta
desde su servidor. Por tanto, no podrá alcanzar Keycloak en `localhost` para
emitir tokens: la emisión debe hacerse en tu equipo antes de pegar el Bearer.
Para herramientas de solo lectura pedir `incidents:read inventory:read`; para
el flujo de escritura autorizado, pedir además `incidents:create` y
`incidents:status`. La documentación del Playground describe este flujo de
headers, no un registro OAuth propio; Keycloak emite el token antes de conectar.

### Matriz de autorización local

La matriz corresponde a los clientes del realm versionado de desarrollo. Los
scopes son los que cada cliente puede solicitar; la lista real de tools se
filtra por los scopes presentes en cada token.

| Cliente local | Audience | Scopes solicitables | Tools visibles e invocables |
| --- | --- | --- | --- |
| `nexova-support-agent` | `nexova-support-mcp` | `incidents:read`, `inventory:read`, `incidents:create`, `incidents:status` | `get_incident`, `get_inventory_stock`, `create_incident`, `update_incident_status` |
| `mcp-playground-test` | `nexova-support-mcp` | Los cuatro scopes de la tabla de tools | Las cuatro tools; escritura solo para pruebas aisladas |
| `mcp-wrong-audience-test` | `nexova-other-api` | `incidents:read` | Ninguna: MCP rechaza el token con HTTP 401 antes de listar o invocar |

`tools/list` y `tools/call` se validan de forma independiente. La lista filtra
las tools no cubiertas por el scope, y cada llamada vuelve a comprobarlo aunque
el cliente intente invocar directamente una tool oculta. La audiencia inválida
se rechaza en la autenticación HTTP, antes de llegar a esa política por tool.

Registrar clientes distintos para MCP Playground y para el agente. Ambos han
de solicitar audience MCP_AUDIENCE; el cliente del agente recibe
incidents:read, incidents:create, incidents:status e inventory:read.
Los dos scopes de escritura solo autorizan operaciones sobre tickets; el
agente no solicita ningun scope de escritura de inventario. La integracion
concreta debe emitir dichos scopes en la claim JWT scope y la audiencia
configurada en `aud`.

Las personas usuarias siguen entrando al agente desde el backoffice Nexova.
No necesitan un cliente MCP ni una cuenta de Keycloak individual para esa
interacción. El cliente OAuth del agente es el proceso backend que llama al
servidor MCP; Playground es otro cliente, usado para validar el servicio.

`NEXOVA_API_USERNAME` y `NEXOVA_API_PASSWORD` son credenciales internas de
lectura, separadas del token MCP. Crear para ellas una cuenta Nexova dedicada
con rol `mcp_readonly`. Las operaciones de escritura usan las variables
separadas `NEXOVA_API_WRITER_USERNAME` y `NEXOVA_API_WRITER_PASSWORD` y una
cuenta con rol `mcp_incident_writer`, limitada a creación y cambio de estado de
tickets. No reenviar el token del cliente Keycloak a la API. Un administrador
debe asignar los roles con `PUT /api/users/{id}`; el formulario de administración
del backoffice no ofrece cuentas de servicio. Los roles `user`, `manager` y
`admin` no son adecuados. Mantener la API en una red privada accesible solo por el
backoffice y este servicio, y proteger ambas credenciales con el gestor de
secretos del despliegue. Los scopes MCP autorizan el acceso a cada tool; el rol
API correspondiente impone el límite en cada petición interna. **No desplegar**
hasta verificar las dos cuentas reales y el aislamiento de red.

## Ejecutar

```powershell
$env:KEYCLOAK_ISSUER = 'https://<host>/realms/<realm>'
$env:MCP_PUBLIC_URL = 'https://<host-mcp>/mcp'
$env:MCP_AUDIENCE = '<audience-registrada>'
$env:NEXOVA_API_BASE_URL = 'http://<api-interna>:8000'
$env:NEXOVA_API_USERNAME = '<cuenta-servicio>'
$env:NEXOVA_API_PASSWORD = '<secreto>'
$env:NEXOVA_API_WRITER_USERNAME = '<cuenta-escritura-incidentes>'
$env:NEXOVA_API_WRITER_PASSWORD = '<secreto-distinto>'
python -m incident_inventory_mcp
```

Para el realm local, cambia issuer y MCP URL por
`http://localhost:8081/realms/nexova-mcp` y `http://localhost:8080/mcp`, y
establece `$env:ALLOW_INSECURE_LOCAL_OIDC = 'true'` solo durante desarrollo.

Para desarrollo local puede usarse el mismo transporte HTTP con OAuth, con
issuer/MCP en localhost y `ALLOW_INSECURE_LOCAL_OIDC=true`. No se ofrece stdio
ni un modo sin autenticación. Para Codespaces, publicar temporalmente solo el
puerto MCP y mantener privada la API interna.

## Tools

| Tool | Scope | Efecto |
| --- | --- | --- |
| `get_incident` | `incidents:read` | GET por ID numérico. Solo lectura. |
| `create_incident` | `incidents:create` | Crea un ticket; `status` por defecto `open`. |
| `update_incident_status` | `incidents:status` | PATCH del único campo `status`; la API valida transición. |
| `get_inventory_stock` | `inventory:read` | GET por ID, SKU o nombre; devuelve `found`, `NOT_FOUND` o candidatos `ambiguous`, sin elegir uno automáticamente. |

La respuesta `found` incluye `asset_id`, `sku`, `name` y `current_stock`; cero es
un resultado válido. Una búsqueda ambigua devuelve únicamente la lista de
candidatos con ID, SKU y nombre. El servicio valida los campos requeridos de
cada respuesta de la API, rechaza stock negativo o no finito y trata más de diez
coincidencias como `INVALID_UPSTREAM_RESPONSE`, de acuerdo con el máximo del
endpoint de lookup.

Los argumentos se validan en el límite MCP: título hasta 120 caracteres,
descripción hasta 4.000, SKU hasta 128 y nombre de producto hasta 200. El
cuerpo JSON-RPC HTTP se limita a 64 KiB; una petición mayor recibe HTTP 413
antes de llegar a una tool o a la API Nexova. Los contratos MCP también
rechazan campos no declarados. La API sigue siendo la autoridad para validar
transiciones de estado.

`tools/list` no incluye herramientas fuera de los scopes del token. Cada llamada
vuelve a comprobar el scope. Un intento de escritura de inventario se rechaza
con `INVENTORY_READ_ONLY` antes de llamar a la API; el guardado no es una ruta
alternativa a ninguna tool. Las escrituras de incidentes no se reintentan.

Los errores de autenticación son HTTP 401 (token ausente/inválido) y HTTP 403
con `insufficient_scope` (permiso insuficiente). Errores funcionales de tools
incluyen `INVALID_ARGUMENTS`, `INVENTORY_READ_ONLY`, `NOT_FOUND`,
`INVALID_STATUS_TRANSITION` y `TIMEOUT`.

Cada intento de invocación se registra con tool, cliente verificado, resultado
y UUID de correlación. No se registran tokens, argumentos ni resultados de
negocio. No se reintentan operaciones de escritura.

## Validación

La fase MCP Playground exige un Keycloak de pruebas, clientes/scopes emitidos,
una cuenta Nexova aislada y datos de prueba aislados. No se deben ejecutar las
escrituras de extremo a extremo contra tickets o existencias reales. Comprobar
401, audiencia/expiración, scopes, lookup por las tres claves, transición
prohibida y rechazo de inventario con evidencia sin secretos antes de migrar el
grafo.

La API incorpora el rol `mcp_readonly` para limitar esa identidad a las rutas
GET de detalle de incidente y consulta de productos. El control requiere
asignar dicho rol a la cuenta interna; el despliegue y las pruebas con una
cuenta real siguen pendientes.

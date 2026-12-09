# Nexova Incident and Inventory MCP

Servicio Python independiente que publica herramientas de Incident Manager y
lectura de stock por Streamable HTTP en `/mcp`. Todas las rutas MCP requieren
un access token JWT de Keycloak. El servicio publica Protected Resource
Metadata y usa `mcpauth`; no activa la autenticación integrada de FastMCP.

## Configuración requerida

Copiar `.env.example` a un fichero local excluido de Git y sustituir todos los
valores ficticios. El repositorio no define el realm, host, audiencia ni los
clientes Keycloak reales. `KEYCLOAK_ISSUER` debe ser el issuer exacto del realm
(incluido `/realms/<realm>`), y `MCP_PUBLIC_URL` la URL HTTPS completa que se
entregará a Playground y terminará en `/mcp`. En local solo se permite HTTP con
`ALLOW_INSECURE_LOCAL_OIDC=true`; OAuth sigue siendo obligatorio.

Registrar clientes distintos para MCP Playground y para el agente. Ambos han
de solicitar audience `MCP_AUDIENCE`; conceder al cliente del agente solo los
scopes `incidents:read` e `inventory:read`. Asignar `incidents:create` y
`incidents:status` únicamente a clientes aprobados para escrituras. La
integración concreta debe emitir dichos scopes en la claim JWT `scope` y la
audiencia configurada en `aud`. No activar escritura de inventario.

Las personas usuarias siguen entrando al agente desde el backoffice Nexova.
No necesitan un cliente MCP ni una cuenta de Keycloak individual para esa
interacción. El cliente OAuth del agente es el proceso backend que llama al
servidor MCP; Playground es otro cliente, usado para validar el servicio.

`NEXOVA_API_USERNAME` y `NEXOVA_API_PASSWORD` son credenciales internas
separadas del token MCP. Crear para ellas una cuenta Nexova dedicada con rol
`mcp_readonly`; no reenviar el token del cliente Keycloak a la API. Ese rol se
limita en la dependencia común de la API a los tres endpoints GET indicados en
el README de `services/api`. Los roles `user`, `manager` y `admin` no son
adecuados para esta credencial. Mantener la API en una red privada accesible
solo por el backoffice y este servicio, y proteger la credencial con el gestor
de secretos del despliegue. El control de scopes por tool se aplica además en
este servicio. **No desplegar** hasta verificar la cuenta real y el aislamiento
de red con el responsable del entorno.

## Ejecutar

```powershell
$env:KEYCLOAK_ISSUER = 'https://<host>/realms/<realm>'
$env:MCP_PUBLIC_URL = 'https://<host-mcp>/mcp'
$env:MCP_AUDIENCE = '<audience-registrada>'
$env:NEXOVA_API_BASE_URL = 'http://<api-interna>:8000'
$env:NEXOVA_API_USERNAME = '<cuenta-servicio>'
$env:NEXOVA_API_PASSWORD = '<secreto>'
python -m incident_inventory_mcp
```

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
| `get_inventory_stock` | `inventory:read` | GET por ID, SKU o nombre; reporta cero, ausencia o ambigüedad. |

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

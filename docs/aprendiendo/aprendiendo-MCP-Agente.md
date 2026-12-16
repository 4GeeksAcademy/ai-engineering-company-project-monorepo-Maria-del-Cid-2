# Aprendiendo MCP: agente de soporte

Esta guía registra la migración del acceso a Incident Manager e Inventory desde
el grafo LangGraph a un servicio MCP independiente. Se actualiza por fases y
distingue lo comprobado de lo pendiente. Los ejemplos usan IDs ficticios.

## Glosario inicial

- **MCP:** protocolo para que un cliente descubra y llame herramientas de un
  servidor.
- **Servidor MCP:** servicio que publica herramientas con sus esquemas y
  controla quién puede verlas y ejecutarlas.
- **Tool:** operación MCP con nombre, argumentos validados y resultado.
- **Streamable HTTP:** transporte MCP por HTTP, apropiado para un servidor
  remoto. El endpoint de este proyecto se prevé como `/mcp`.
- **OAuth/OIDC:** mecanismos de autorización e identidad. El servidor MCP debe
  validar el token que recibe; el token destinado al MCP no se debe reenviar a
  la API interna.
- **Scope:** permiso acotado que un token concede, por ejemplo
  `incidents:read`.
- **Protected Resource Metadata:** documento que permite a un cliente descubrir
  qué autorización protege el servidor MCP.
- **RAG:** recuperación de fragmentos documentales para redactar respuestas.
  Las políticas y programas comerciales seguirán esta ruta.
- **Identidad delegada:** credencial que conserva la identidad y los permisos
  del usuario original al llamar a otro servicio.
- **Identidad de servicio:** credencial propia de un servicio. Debe limitarse a
  las operaciones que necesita y no ser una cuenta administradora compartida.

## Fase 1: investigación y línea base

### Recorrido comprobado

1. El backoffice usa `POST /api/knowledge/query` para enviar una pregunta.
2. `app.knowledge_base.router` valida la sesión Nexova y entrega el Bearer al
   grafo mediante `aquery`.
3. `plan_sources` separa preguntas documentales, tickets e inventario.
4. RAG busca en Qdrant los Markdown de `docs/company/knowledge-base`.
5. Los nodos de tickets e inventario llaman hoy a
   `app.knowledge_base.live_tools`, que hace GET a la API Nexova con el Bearer
   del usuario. Ticket consulta `/api/incidents/{id}`; stock consulta
   `/api/inventory/products/{asset_id}` o `/api/inventory/products/lookup`.
6. El grafo compone resultados verificados. En consultas mixtas, los fallos de
   una fuente pasan por recuperación y las demás fuentes pueden continuar.

Los contratos actuales de lectura están en
`app.knowledge_base.tool_contracts`. Los modelos autoritativos de escritura
están en `app.incidents.manager_models`; el stock se representa con
`app.inventory.schemas.AssetWithStockResponse`. El lookup devuelve coincidencias
exactas, puede devolver varias y no usa la caché del listado. Cero es un stock
válido.

### Autenticación que existe en el repositorio

La API Nexova emite JWT local HS256 de duración configurada y valida su firma,
caducidad y usuario activo. No se encontraron claims configurados de `iss`,
`aud` o scopes ni un servidor OAuth/OIDC con metadatos de descubrimiento,
JWKS, registro de Playground o cliente MCP. Por tanto, el JWT actual no es por
sí solo un token OAuth MCP compatible ni debe tratarse como tal.

Los GET de tickets e inventario exigen un usuario autenticado. El router no
aplica permisos por incidente o producto. El endpoint de inventario protege
escrituras administrativas con rol `admin`; Incident Manager permite crear y
cambiar estado a cualquier usuario autenticado. Este es el comportamiento
observado en el código, no una confirmación de políticas adicionales fuera del
repositorio.

### Línea base ejecutada

En un contenedor Docker temporal se ejecutaron las pruebas enfocadas de grafo,
enrutamiento, herramientas HTTP y endpoints/modelos de Incident Manager e
Inventory: **35 pasaron, 1 se omitió y 19 subtests pasaron**. Las escrituras
cubiertas usan bases SQLite/TinyDB temporales de las propias pruebas; no se
ejecutaron seeds ni se modificaron las bases de datos del entorno.

Las pruebas offline usan transporte HTTP simulado. No son una validación manual
en el backoffice ni una prueba contra tickets o stock reales. La sesión actual
no dispone de una identidad OAuth MCP ni de credenciales de Playground, por lo
que las pruebas vivas se harán cuando exista ese proveedor y el entorno de
prueba correspondiente.

Comando usado dentro del contenedor efímero:

```bash
python -m pytest -q tests/pipelines/test_support_tool_http.py tests/pipelines/test_langgraph_evals.py tests/test_knowledge_query_api.py tests/test_incident_manager.py tests/test_inventory_api.py
```

## Decisión de proveedor OAuth/OIDC

La usuaria aprobó Keycloak como proveedor OIDC autogestionado. Se preparó un
realm local `nexova-mcp` en Docker, ligado solo a `127.0.0.1:8081`. Sus clientes
de prueba separan el agente (lectura), Playground (lectura y escritura de
tickets) y audience incorrecta. Esto es únicamente configuración de desarrollo;
no son valores ni registros de producción. Los secretos locales están en
`.env.mcp.local`, excluido de Git.

La API actual solo confía en sus JWT HS256 locales y no acepta directamente un
token OIDC de Keycloak. Tampoco se encontró un mecanismo de delegación de
identidad hacia ella. Por tanto, el token MCP no se reenvía. Se implementaron
dos roles de API acotados: `mcp_readonly` para GET de lectura y
`mcp_incident_writer` solo para crear incidentes y cambiar su estado. El
servicio requiere credenciales distintas para ambas identidades. Las pruebas
unitarias verifican las allowlists; las cuentas reales en la API siguen sin
crearse ni probarse.

## Compatibilidad de bibliotecas: investigación inicial

- El repositorio de `langchain-mcp-adapters` está archivado. El proyecto exige
  conservar `MultiServerMCPClient`; por eso se fijará una versión compatible y
  se probará en un entorno aislado antes de incorporarla al lockfile.
- `mcpauth` es el nombre de un SDK Python publicado por `mcp-auth`; no debe
  confundirse con otros proyectos que usan nombres parecidos. Su repositorio
  indica que conecta con un proveedor OAuth/OIDC existente.
- FastMCP tiene autenticación integrada, pero el requisito del proyecto pide
  utilizar `mcpauth` y no esa autenticación integrada. La integración concreta
  aún requiere una prueba de compatibilidad; no se debe asumir por la
  documentación de cada paquete.
- En una resolución aislada de dependencias, `fastmcp==2.14.7`,
  `mcpauth==0.2.0b1` y `langchain-mcp-adapters==0.3.0` resolvieron junto con
  `mcp==1.30.0`. Esto solo demuestra compatibilidad declarada de dependencias;
  aún falta comprobar imports, montaje ASGI, validación OAuth y llamadas reales
  entre cliente y servidor. El adaptador se mantiene porque el plan lo exige.

## Fuentes

- [README del servicio API](../../services/api/README.md)
- [Herramientas del agente de soporte](./aprendiendo-LangGraph-Herramientas.md)
- [Especificación de autorización MCP](https://modelcontextprotocol.io/specification/latest/basic/authorization)
- [MCP Auth Python SDK](https://github.com/mcp-auth/python)
- [LangChain MCP Adapters](https://github.com/langchain-ai/langchain-mcp-adapters)

## Comprobaciones de OAuth local

- Keycloak 26.8.2 importó el realm y publica issuer
  `http://localhost:8081/realms/nexova-mcp`. Token de agente validado con
  audience `nexova-support-mcp` y scopes `incidents:read inventory:read`; al
  pedir scopes de escritura, Keycloak lo rechaza.
- Token de Playground validado con los cuatro scopes. El cliente de audiencia
  incorrecta emite `nexova-other-api`.
- El servidor MCP local aceptó el token del agente (`200`), rechazó el token de
  otra audiencia (`401` con `WWW-Authenticate`) y rechazó la petición sin token
  (`401` con metadatos de recurso). El intento de crear incidente con el token
  de solo lectura devolvió `403`; no se llamó a la API Nexova.
- `mcpauth` aplica por defecto una tolerancia de 60 segundos al claim `exp`.
  Se configuró `leeway=0` en el middleware JWT y una prueba con un token local
  de vida corta recibió `401` tras caducar. Keycloak volvió a su duración normal
  de 300 segundos al terminar.
- MCP Playground no emite tokens OAuth: requiere que el cliente proporcione un
  Bearer. Su servidor remoto tampoco puede alcanzar Keycloak en `localhost`.
  Para validarlo contra MCP hace falta una URL HTTPS pública temporal del
  servicio; no se ha abierto ningún puerto público.
- FastMCP + mcpauth se montan localmente con Streamable HTTP. La suite del
  servicio pasa en Windows con seis pruebas; la prueba real de cliente/servidor
  anterior completa el chequeo de issuer, audience y scopes. La versión fijada
  de `langchain-mcp-adapters` ya se probó para descubrir tools; su integración
  con el grafo sigue pendiente de superar MCP Playground.

## Avance de implementación: servidor y contratos

Se creó `mcps/incident-inventory-mcp/` con un servicio Streamable HTTP en
`/mcp`, FastMCP 2.14.7 y `mcpauth` 0.2.0b1. El servidor publica Protected
Resource Metadata; sus rutas MCP exigen Bearer y las tools se filtran por scope
al listar y se vuelven a autorizar al invocar. La configuración requiere issuer,
audience, URL pública y credenciales internas explícitas; no se han inventado
datos de entorno. No se ofrece transporte stdio.

Las tools implementadas son `get_incident`, `create_incident`,
`update_incident_status` y `get_inventory_stock`. Los payloads se validan con
modelos estrictos y los lookups de inventario construyen solo las dos rutas GET
permitidas. El rechazo `INVENTORY_READ_ONLY` existe antes de hacer cualquier
llamada a la API. El cliente interno obtiene un JWT Nexova separado, aplica
timeout y no reintenta escrituras. La telemetría registra tool, cliente
verificado, resultado y correlación, sin argumentos ni tokens.

La compilación Python, las seis pruebas del servicio, y las cuatro pruebas de
roles de API pasan. Se comprobó el issuer, la audience y los scopes de tokens
Keycloak locales, además de la petición MCP con token ausente, audience
incorrecta, scope insuficiente y token caducado. No se probó conexión a una API
Nexova real ni Playground web; no se publicó el puerto MCP. La cuenta de
lectura y la cuenta de escritura de la API aún deben aprovisionarse en un
entorno aislado.

Durante la revisión se confirmó que `user` puede crear y cambiar tickets y
acceder a otras rutas autenticadas. Se añadió a la API el rol `mcp_readonly`,
que la dependencia común limita a los GET de detalle de incidente y consulta de
productos. Solo un administrador puede asignar ese rol. La prueba local cubre
la matriz de rutas permitidas y denegadas. Falta crear/verificar una cuenta con
ese rol y comprobar el comportamiento mediante la API ejecutándose; el control
en MCP no sustituye esta comprobación.

Las personas usuarias seguirán usando el backoffice; OAuth de MCP identifica al
cliente backend del agente y al cliente separado de Playground. No se requiere
que las personas usuarias abran una conexión MCP.

## Identidades MCP y Keycloak de desarrollo

El archivo `docker-compose.mcp.yml` mantiene Keycloak separado del compose del
backoffice. `.env.mcp.example` muestra las variables esperadas; copiarlo a
`.env.mcp.local` e introducir secretos distintos antes de arrancar. La
configuración local comprobada escucha solo en loopback. `mcp-playground-test`
es un cliente de pruebas, no se debe registrar ese secreto en un servicio
remoto. Para emitir tokens localmente se usa el grant `client_credentials` y se
pide el scope separado por espacios; no imprimir ni guardar el token en el
repositorio.

En la prueba de transporte se usó el SDK MCP de cliente con Streamable HTTP.
`tools/list` devolvió solo las herramientas cubiertas por el scope, y cada
`tools/call` vuelve a comprobarlo. Una lectura MCP correcta no demuestra que la
cuenta de servicio pueda acceder a la API: son dos validaciones independientes.

## Compatibilidad del adaptador LangChain

Se comprobó `langchain-mcp-adapters==0.3.0` en un entorno temporal con
`mcp==1.30.0`, sin instalar ni cambiar dependencias del repositorio. La
solicitud OAuth de `client_credentials` debe incluir los scopes opcionales
`incidents:read inventory:read`; si se omiten, Keycloak emite un token sin esos
scopes y el servidor correctamente devuelve una lista vacía. Con ambos scopes,
`MultiServerMCPClient` por Streamable HTTP descubre exactamente
`get_incident` y `get_inventory_stock`. No se invocaron tools ni se modificó el
grafo. La integración con los nodos LangGraph sigue pendiente de superar la
validación en MCP Playground.

## Contrato de salida de stock

El servicio MCP comprueba la respuesta de inventario antes de entregarla al
cliente. Un producto con cero unidades sigue siendo un resultado encontrado:

```json
{
  "outcome": "found",
  "asset_id": 812,
  "sku": "DEMO-CHAIR",
  "name": "Silla de demostración",
  "current_stock": 0
}
```

Si una búsqueda por SKU o nombre devuelve varios productos, la tool responde
`outcome: ambiguous` y presenta sus IDs, SKU y nombres para que el cliente pida
una precisión. No elige el primer resultado. Una lista vacía se convierte en
`NOT_FOUND`. Si la API devuelve un registro incompleto, stock negativo/no finito
o más de las diez coincidencias que permite el endpoint, el MCP informa
`INVALID_UPSTREAM_RESPONSE` en vez de adivinar el significado.

Esta normalización quedó cubierta por pruebas de contrato para stock cero,
ausencia, ambigüedad y respuestas upstream inválidas. La suite del servicio
ejecutada localmente pasó: **8 pruebas**. Esto valida el contrato aislado; no
prueba datos reales ni el flujo de MCP Playground.

## Fase 4: límites de entrada y confianza

La usuaria aprobó estos máximos para el límite MCP: título 120 caracteres
(coincide con la API), descripción 4.000, SKU 128 y nombre de producto 200. El
cuerpo de una petición JSON-RPC por HTTP queda limitado a 64 KiB. Las tools
publican los máximos en sus esquemas y los validan también con sus modelos; el
servidor devuelve HTTP 413 para un cuerpo superior y no lo entrega a las tools.
Los campos desconocidos siguen prohibidos. `update_incident_status` solo acepta
`status`; la API mantiene la validación definitiva de transiciones.

Prueba local: un cuerpo de 64 KiB + 1 byte se rechaza con 413 antes de invocar
la aplicación MCP. Las validaciones de longitud y el contrato de stock están
cubiertos por la suite: **9 pruebas pasaron**. No son pruebas en Playground ni
contra una API de prueba. La API interna no se ha cambiado para imponer los
límites de texto adicionales; los impone el servicio MCP según la decisión de
alcance aprobada.

## Fase 2: matriz de permisos comprobable

El realm local asigna al cliente backend `nexova-support-agent` los scopes
`incidents:read`, `incidents:create`, `incidents:status` e `inventory:read`;
`mcp-playground-test` puede solicitar los cuatro scopes; el cliente
negativo `mcp-wrong-audience-test` recibe una audiencia distinta y debe ser
rechazado antes del descubrimiento de tools. La matriz completa con las tools
permitidas está en el README del servicio.

Se añadieron pruebas de middleware para comprobar por separado `tools/list` y
`tools/call` en perfiles de agente y Playground. El agente ve y puede invocar
solo `get_incident` y `get_inventory_stock`; el cliente Playground puede
invocar las cuatro tools con sus scopes concedidos. Una llamada directa a una
tool no autorizada se deniega aunque no aparezca en la lista. La prueba también
confirma que `write_inventory` se rechaza aun con scopes privilegiados, antes
de llegar al handler.

## Fase 5: auditoría sin contenido sensible

Cada intento de invocación usa un UUID de correlación y registra el nombre de
la tool, el cliente verificado, el resultado y, si hay error, su código. Una
prueba de regresión confirma que un intento permitido no escribe en el log el
token, el subject ni el contenido devuelto por la API. La suite del servicio
pasó: **12 pruebas**.

Esta prueba inyecta una identidad ya autenticada para aislar el comportamiento
del log. No prueba la firma ni el issuer de un JWT real. La verificación local
anterior cubrió token ausente, audience incorrecta, scopes insuficientes y
expiración; issuer/firma inválidos y la evidencia del flujo Playground siguen
pendientes antes de migrar el grafo.

## Fase 6: preparación del issuer público

Playground no puede usar un issuer que anuncie `localhost`. Para el túnel
temporal de Keycloak, `docker-compose.mcp.yml` acepta
`MCP_KEYCLOAK_PUBLIC_URL`; su valor local por defecto sigue siendo
`http://localhost:8081`. Se configuró el hostname público compartido para el
puerto 8081 y se comprobó que los metadatos OIDC respondan tanto desde el
proceso local como desde el túnel, con issuer, token endpoint y JWKS bajo el
mismo origen HTTPS. El puerto MCP 8080 aún no está escuchando y Playground no
se ha probado.

En esta fase se había identificado que las cuentas con roles MCP requieren
asignación administrativa y que no debían crearse en el almacén compartido.
El API y las cuentas temporales aisladas ya están preparados; el estado
actualizado está registrado al final de esta guía.
## Estado de la comprobación en MCP Playground — 2026-12-10

El API de prueba ahora está aislado en Docker, ligado solo a localhost, y sus
dos cuentas de servicio se han creado y comprobado con las rutas del API. El
servidor MCP está levantado en el puerto 8080 y el issuer de Keycloak responde
por el túnel HTTPS temporal. La suite local del servicio pasó 12 pruebas.

Todavía no se ha completado MCP Playground: la herramienta de automatización
del navegador de esta sesión falla al inicializar sus recursos. Las pruebas
locales y la suite no sustituyen esa comprobación manual/remota. Por tanto, la
migración de los nodos LangGraph sigue bloqueada por la puerta de Playground.
## Intento adicional de conexión a Playground — 2026-12-10

La ruta de inspección server-side de MCP Playground respondió HTTP 402 a una
conexión sin token. El test se detuvo antes de pedir o transmitir un token. No
hubo llamadas a tools ni cambios de datos; la respuesta 402 no demuestra que
OAuth esté aprobado o rechazado.

## Validación MCP local mientras Playground no responde — 2026-12-10

El servidor MCP ya estaba escuchando en IPv4 en el puerto 8080. Con un access
token temporal de Keycloak y el cliente Streamable HTTP del SDK MCP ejecuté el
flujo completo contra la API aislada: `tools/list` mostró las cuatro tools
autorizadas; `get_incident` consultó el fixture; `get_inventory_stock`
respondió por ID y SKU, conservó stock cero, devolvió dos candidatos para un
nombre ambiguo y reportó `NOT_FOUND` para un SKU inexistente. `create_incident`
creó el ticket aislado 2; la transición directa de `open` a `resolved` fue
rechazada y no cambió su estado; luego las transiciones a `in_progress` y
`resolved` funcionaron y se verificó la lectura final. La invocación directa de
`write_inventory` devolvió `INVENTORY_READ_ONLY` y una consulta posterior
confirmó que el stock seguía en 7. El token no se guardó ni se imprimió.

Esto comprueba el protocolo MCP local y las tools contra datos aislados; no se
presenta como una prueba de Playground. Desde este equipo, la página
`https://www.mcpplayground.tech/connect`, la API pública `/api/v1/health` y la
ruta `/api/mcp/inspect` devolvieron HTTP 402. Los dos túneles públicos de MCP y
Keycloak sí respondieron HTTP 200 a sus metadatos. No se hicieron llamadas de
tools desde Playground, por lo que la puerta externa sigue pendiente y no se
migra LangGraph.


## Comprobaciones previas a Playground — 2026-12-14

Comprobé el entorno de nuevo antes de iniciar la validación en Playground. Keycloak publica HTTP 200 en el túnel 8081 y anuncia como issuer, endpoint de tokens y JWKS el origen HTTPS del túnel. La Protected Resource Metadata del MCP respondió HTTP 200 en el túnel 8080 y anunció el recurso `/mcp` y ese mismo issuer. Una petición pública `tools/list` sin token recibió HTTP 401 con `WWW-Authenticate` y la URL de metadata correcta.

En el servicio MCP, un token real del cliente agente mostró únicamente `get_incident` y `get_inventory_stock`; intentar llamar a `create_incident` con ese token recibió HTTP 403. Un token de audiencia incorrecta y otro con la firma alterada recibieron HTTP 401. Estas comprobaciones no crearon ni modificaron tickets. La cuenta de lectura y la cuenta de escritura de la API aislada pudieron iniciar sesión con sus roles esperados; la cuenta de lectura consultó el fixture de incidente y producto. La API aislada respondió HTTP 200 en `127.0.0.1:8002`.

La suite enfocada del servicio MCP pasó: 12 pruebas. La expiración ya se había verificado en la validación local anterior; en esta repetición no se volvió a probar. También se probó un token emitido por Keycloak con firma verificable mediante su JWKS real contra un validador temporal configurado con issuer esperado distinto. `mcpauth` lo rechazó con HTTP 401 y el diagnóstico indicó que el issuer no coincidía. El token y la clave no se guardaron. El túnel MCP respondió de forma intermitente durante algunas peticiones; los metadatos públicos y la respuesta pública sin token sí se comprobaron. Estas pruebas preparatorias no equivalen al flujo de cuatro tools en MCP Playground, que sigue pendiente; tampoco se ha migrado LangGraph.

## Intento de fase 3 en MCP Playground — 2026-12-14

Tras cambiar de Wi-Fi, Docker confirmó que Keycloak y la API aislada seguían activos. La comprobación preparada contra el endpoint de MCP Playground volvió a recibir HTTP 402 en la inspección anónima inicial. El flujo se detuvo antes de pedir o enviar tokens; no se listaron ni invocaron tools y no se crearon ni modificaron datos. La puerta de Playground continúa sin superar, por lo que no se inicia la fase siguiente. El navegador integrado no pudo inicializarse en esta sesión, y no hay evidencia de que cambiar de Wi-Fi haya resuelto el HTTP 402.

## Reintento con Playground autoalojado y URL pública — 2026-12-14

Como la instancia alojada de MCP Playground seguía respondiendo HTTP 402, se usó una copia temporal del proyecto oficial en localhost. El flujo completo de las cuatro tools pasó contra `http://127.0.0.1:8080/mcp`; la evidencia está en `docs/aprendiendo/evidencia-playground-mcp.json`. Esa ejecución valida el protocolo mediante Playground, pero no la URL reenviada pública.

Desde el hotspot, Keycloak respondió HTTP 200 a OIDC discovery y el MCP público devolvió HTTP 401 al GET sin token. Un cliente MCP TypeScript directo completó una vez la inicialización y listó las dos tools de lectura, cero recursos y cero prompts. Otra inicialización pública terminó con HTTP 504. Al apuntar el Playground autoalojado al MCP público, su inspección terminó con HTTP 408 después de 95 segundos; no llegó a tools/list ni a tools/call y no hubo escrituras. El timeout de conexión y el de protocolo se ampliaron solo en la copia temporal para diagnosticar; no se cambió el servidor Nexova.

La respuesta HTTP 200/401 en GET no basta para validar Streamable HTTP: el flujo también necesita POST JSON-RPC estable. La validación pública de Playground sigue pendiente; no se migra LangGraph hasta completarla.

## Comparación final de inspección local y pública — 2026-12-14

Con el mismo cliente de inspección del Playground autoalojado y un token válido de solo lectura, ejecuté cinco inspecciones contra el MCP local y cinco contra la URL reenviada pública. En local, las cinco devolvieron HTTP 200 y listaron `get_incident` y `get_inventory_stock`, entre 7,57 y 12,72 segundos. Por la URL pública, dos de cinco devolvieron HTTP 200 (12,03 y 15,53 segundos); las otras tres fueron interrumpidas por el cliente de prueba al alcanzar su límite configurado de 40 segundos, sin respuesta HTTP observada.

El resultado confirma que la ruta pública fue intermitente durante esta comparación y que algunas peticiones tardaron más de 40 segundos. No demuestra por sí solo que el límite propio de MCP Playground sea la causa: el límite de 40 segundos era del cliente de prueba y no se identificó qué componente retuvo las otras peticiones. Esta prueba solo inspeccionó/listó las tools de lectura; no ejecutó sus flujos públicos. Por tanto, el requisito de completar un flujo por tool en Playground con la URL pública sigue sin verificarse.

## Migración del grafo de LangGraph — 2026-12-14

Por decisión de la responsable del proyecto, la implementación del grafo continúa aunque la puerta formal de MCP Playground no se haya superado. Esta decisión permite avanzar, pero no convierte en verificada la prueba pública: el cliente web alojado respondió HTTP 402 y la comparación pública anterior solo inspeccionó tools, sin ejecutar sus flujos.

El grafo obtiene un token OAuth de cliente para `nexova-support-agent` y pide `incidents:read incidents:create incidents:status inventory:read`. Descubre e invoca `get_incident`, `create_incident`, `update_incident_status` y `get_inventory_stock` con `MultiServerMCPClient` por Streamable HTTP. Puede consultar y crear tickets y cambiar su estado; el inventario sigue siendo de solo lectura. No envía el JWT de sesión de Nexova al MCP y mantiene RAG independiente: si MCP falla, las partes RAG u otras fuentes conservan su respuesta. En Docker Desktop local se usan URLs `host.docker.internal`; los entornos compartidos deben configurar endpoints privados con HTTPS.

La capa de adaptación valida las respuestas con los contratos existentes y conserva estados de error, resultados ambiguos y stock cero. Las pruebas enfocadas simulan el cliente MCP; no sustituyen la validación integrada contra el servicio en ejecución ni el flujo requerido por MCP Playground. La verificación y el estado final de la migración se registrarán en Memory Bank cuando terminen las comprobaciones.

Validación de la fase de migración (2026-12-14): pasaron 17 pruebas enfocadas de MCP, enrutamiento y endpoint; `docker compose config --quiet` y `git diff --check` también pasaron. No se ha ejecutado todavía una llamada del agente al MCP en vivo. El secreto de `nexova-support-agent` está en `.env.mcp.local`, pero Compose backend lee `MCP_KEYCLOAK_AGENT_CLIENT_SECRET` desde el `.env` local; no se inyecta todo `.env.mcp.local` para no compartir otros secretos con el backend. Para la validación local, configura solo esa variable en el `.env` del backend y reinícialo. La validación pública de MCP Playground sigue pendiente y no se considera aprobada.
## Validación local del agente MCP — 2026-12-14

El cliente OAuth del agente obtuvo un token y descubrió las dos tools de lectura. La primera invocación de ticket y la de inventario acabaron en timeout con el valor predeterminado de 3 segundos. Con un plazo temporal mayor, la tool de ticket devolvió el resultado esperado para el fixture aislado y la búsqueda del SKU ficticio `NXV-MCP-TEST-2` devolvió stock `0`. Las mediciones completas fueron de unos 18 y 20 segundos respectivamente, incluido el discovery MCP en procesos nuevos. Por ello se elevó el timeout configurable de invocación a 30 segundos; el timeout de adquisición del token sigue siendo 3 segundos y el discovery tiene su propio plazo de 30 segundos.

La caché evita repetir `tools/list` para cada consulta mientras no cambien la URL del servidor ni el token. Las pruebas enfocadas del agente, routing y endpoint pasan (18 pruebas). Esta comprobación local no completa el flujo público de Playground; ese requisito permanece pendiente.
## Último intento de validación pública en MCP Playground — 2026-12-14

Se volvió a ejecutar `scripts/check_mcp_playground_gate.ps1`, configurado con la URL HTTPS pública reenviada de Codespaces (`https://1zz7vvzg-8080.uks1.devtunnels.ms/mcp`). La solicitud anónima inicial a la API de MCP Playground (`/api/mcp/inspect`) devolvió HTTP 402. El comprobador se detuvo antes de obtener o enviar tokens, inspeccionar/listar tools o invocarlas. No se crearon ni modificaron tickets y no se ejecutó la prueba de escritura de inventario. Por tanto, esta última validación no pasó y el flujo requerido por Playground sigue pendiente; la respuesta 402 de Playground es el bloqueo observado, sin evidencia de que el servidor MCP haya rechazado esta solicitud.

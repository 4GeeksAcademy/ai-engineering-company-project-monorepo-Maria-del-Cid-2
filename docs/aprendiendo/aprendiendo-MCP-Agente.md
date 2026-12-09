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

La usuaria aprobó Keycloak como proveedor OIDC autogestionado. La propuesta
separa los clientes de Playground y del agente, y reserva scopes de escritura
para clientes autorizados. Es una decisión de arquitectura; el repositorio no
contiene todavía el issuer, realm, audience, URL desplegada, credenciales ni
registro efectivo de esos clientes. Se configurarán por entorno y no se
inventarán valores de despliegue.

La API actual solo confía en sus JWT HS256 locales y no acepta directamente un
token OIDC de Keycloak. Tampoco se encontró un mecanismo de delegación de
identidad hacia ella. Por tanto, el token MCP no se reenviará. La estrategia
propuesta para el agente es una identidad de API separada, no administradora,
con acceso de lectura; aún hay que verificar cómo se emite y limita esa
credencial. La API hoy no filtra lecturas por usuario/recurso y permite a todo
usuario autenticado crear/cambiar tickets. Los scopes del MCP serán una barrera
efectiva solo si el servicio interno no queda expuesto a otros clientes y sus
credenciales se limitan como está previsto. No se desplegará hasta verificar
esa frontera de permisos.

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

## Próximas comprobaciones

- Configurar Keycloak por variables de entorno e identificar en el entorno de
  prueba su issuer, audience, scopes y clientes reales, sin guardar secretos.
- Demostrar la estrategia de identidad de API sin reenviar el token MCP ni
  conceder al agente permisos de escritura.
- Instalar versiones fijadas en un entorno temporal y comprobar
  `FastMCP` + `mcpauth` + `langchain-mcp-adapters` sin activar la autenticación
  integrada de FastMCP.
- Después de cerrar estos puntos, terminar la matriz de permisos y avanzar a
  la fase de transporte.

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

Las comprobaciones locales disponibles (compilación/import y pruebas ASGI con
token ausente y scope insuficiente simulado) no validan todavía JWT emitidos por
Keycloak, caducidad, audiencia incorrecta, Playground ni llamadas a una API
Nexova real. El proveedor y los clientes aún no están configurados.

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

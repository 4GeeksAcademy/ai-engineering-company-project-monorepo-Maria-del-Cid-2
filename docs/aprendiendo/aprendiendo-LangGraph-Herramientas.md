# Aprendiendo LangGraph: herramientas para consultar tickets e inventario

Esta guía acompaña la rama `feature/langgraph-external-tools`. Continúa
[Aprendiendo LangGraph](./aprendiendo-langGraph.md) y explica, con palabras
sencillas, cómo el agente consulta el conocimiento de Nexova y los servicios
reales de incidentes e inventario. No hace falta saber programar más allá de
lo básico.

## El problema que queríamos resolver

El agente ya respondía preguntas sobre documentos relativamente estables:
políticas, procedimientos y tarifas. Pero esos documentos no sirven para saber
si **ahora** un ticket está resuelto o cuántas unidades quedan de un producto.
Esos datos viven en otras partes del sistema y pueden cambiar.

Por eso el agente distingue dos clases de pregunta:

- **Conocimiento:** «¿Cuál es la política para atender una incidencia?». Se
  buscan documentos en RAG.
- **Estado operativo:** «¿En qué estado está el ticket 42?» o «¿Cuánto stock
  tiene el SKU NXV-IT-001?». Se consulta el gestor correspondiente en ese
  momento.

Los tickets y el inventario **no se copian al buscador RAG**. Almacenar allí
una copia podría hacer que el agente respondiera con un estado o una cantidad
que ya ha cambiado.

## Palabras importantes

- **Grafo:** una serie de pasos conectados. Como un diagrama de flujo que decide
  dónde buscar y qué hacer después.
- **Nodo:** uno de esos pasos; puede decidir la ruta, consultar una fuente o
  preparar la respuesta.
- **Herramienta:** una operación concreta que el agente puede pedir, como
  consultar un ticket. No es un asistente aparte.
- **Contrato tipado:** las reglas que indican qué dato acepta una herramienta
  y qué tipo de resultado devuelve. Sirve para detectar datos incorrectos.
- **JWT o Bearer:** credencial temporal que demuestra quién inició sesión. Las
  lecturas operativas la reutilizan para respetar los permisos del servicio.
- **Fallback o recuperación:** un camino alternativo cuando la fuente no
  responde o no encuentra el registro. Informa del problema; no se inventa el
  dato.
- **Traza:** el registro ordenado de los pasos de una consulta.
- **Evaluación:** una prueba que comprueba si el agente eligió la fuente
  correcta y manejó el resultado esperado.

## El recorrido de una pregunta

El punto de entrada sigue siendo `POST /api/knowledge/query`. La API recibe la
pregunta autenticada y sigue devolviendo el mismo formato:
`{"answer": "..."}`. El cambio está dentro del agente, no en la forma que usa
el chat del backoffice.

1. El nodo `route` examina la pregunta con reglas locales en español. No envía
   la pregunta a un modelo para que adivine qué servicio debe usar.
2. Si es una pregunta documental, usa la ruta RAG que ya existía: recupera
   fragmentos de documentos y el modelo redacta la respuesta usando esos
   fragmentos.
3. Si pregunta por un ticket, llama a la lectura de Incident Manager.
4. Si pregunta por existencias, llama a la lectura de inventario.
5. Si la pregunta mezcla fuentes, las consulta en el orden mencionado y reúne
   los resultados verificados.
6. Si una consulta no se puede resolver, pasa por `recover`. Puede explicar
   qué dato falta o qué servicio falló y seguir con las otras fuentes.
7. El nodo `compose` reúne las respuestas. El resultado solo contiene hechos
   recuperados o una explicación clara de lo que no se pudo comprobar.

Por ejemplo, «¿Cuál es la política de incidencias?» va a los documentos. Que
la palabra *incidencias* aparezca en la pregunta no significa que se consulte
un ticket. En cambio, «¿En qué estado está el ticket 42?» sí se refiere a un
ticket concreto y consulta Incident Manager.

El enrutamiento se basa en patrones de texto, no en una comprensión infalible
del lenguaje. Si la pregunta es ambigua, no incluye el identificador necesario
o tiene más de cinco partes, el agente pide aclaración en lugar de escoger un
registro al azar.

## Fase 1: definir los contratos

Antes de conectar servicios, se definieron las entradas y salidas permitidas.
El contrato inicial de tickets devolvía el ID y el estado. Después se amplió
para poder responder preguntas sobre los otros campos del registro:

- La herramienta de tickets recibe un ID numérico positivo. Devuelve campos
  del ticket procedentes del servicio: estado, título, descripción, fecha de
  creación, fecha de última actualización, origen y categoría.
- La herramienta de inventario acepta un ID de producto, un SKU o un nombre.
  Devuelve identidad del producto y stock calculado por el backend.
- Las respuestas distinguen un recurso no encontrado de un error de acceso,
  timeout, servicio no disponible o respuesta incorrecta.
- En inventario, cero unidades significa **producto encontrado sin stock**.
  No significa que el producto no exista.
- Si un nombre coincide con más de un producto, el agente presenta las
  coincidencias y pide elegir. No escoge una de ellas automáticamente.

Esto conserva una regla importante: cada herramienta tiene una tarea. La de
tickets no consulta inventario y la de inventario no consulta tickets.

**Comprobación:** se probaron los contratos con entradas válidas, ID inválido,
selector vacío y selectores contradictorios.

## Fase 2: conectar con datos reales

Las herramientas leen los endpoints autenticados existentes. No crean, editan
ni eliminan registros, y no añaden un conjunto de tickets o productos de
demostración.

### Tickets

La lectura llama a `GET /api/incidents/{incident_id}` y valida la respuesta con
el modelo real `Incident`. Si el ID devuelto por el backend no coincide con el
solicitado o la respuesta no tiene el formato esperado, no se presenta como un
resultado válido.

### Inventario

La lectura por ID usa `GET /api/inventory/products/{asset_id}`. Para SKU o
nombre usa `GET /api/inventory/products/lookup`. Esta última ruta compara el
texto completo sin distinguir mayúsculas y quitando espacios de los extremos;
no busca «parecidos».

**Decisión importante:** el listado normal de productos conserva una caché de
30 segundos para la interfaz. No se usa para resolver la pregunta al agente:
se agregó una búsqueda aparte, sin esa caché. El stock sigue calculándose con
los movimientos del inventario, mediante las consultas que ya tenía el
servicio.

Ambas herramientas hacen solo `GET`, envían el Bearer de la persona que hizo
la pregunta y tienen un plazo total de **3 segundos**. La llamada asíncrona
puede cancelarse si se agota ese plazo; no se deja una petición lenta ejecutándose
en segundo plano.

**Comprobación:** con una base temporal se verificaron coincidencias exactas
por nombre y SKU, el stock cero, varias coincidencias y que la búsqueda no
devuelve resultados aproximados. No se escribieron movimientos ni tickets.

## Fase 3: conectar las herramientas al grafo

El nodo de decisión elige entre `rag`, `ticket` e `inventory`. Las herramientas
se ejecutan en el mismo servicio de API que el grafo, mediante sus endpoints
HTTP autenticados. El JWT se pasa durante la petición y no se añade al estado
del grafo.

Una consulta mixta, por ejemplo «¿En qué estado está el ticket 42 y hay stock
del SKU NXV-IT-001?», sigue el orden en que se mencionan las fuentes. Si el
servicio de tickets falla, el agente dice que no pudo verificar ese ticket y
todavía puede devolver las unidades que sí confirmó en inventario. No completa
la respuesta consultando RAG para adivinar datos operativos.

Si falta el ID del ticket, se pide. Para inventario, se puede indicar ID, SKU
o nombre. Si falta el selector o el nombre es ambiguo, se pide que se concrete.
La salida HTTP del chat sigue teniendo solo `answer`.

### Ampliación: más información del ticket

Además del estado, se pueden pedir el título, la descripción, la fecha de
creación, la última actualización, el origen y la categoría:

- «¿De qué trata el ticket 42?» → título y descripción.
- «¿Cuándo se creó el ticket 42 y cuál es su origen y categoría?» → esos
  campos, sin confundir creación con última actualización.
- «Ficha del ticket 42» → todos los campos disponibles.

Si solo se pregunta por el estado, la respuesta sigue siendo breve. Las fechas,
el origen y la categoría se presentan directamente a partir del registro del
gestor, no se delega su interpretación al modelo.

El backoffice muestra también **Ticket ID** junto al título de cada incidencia.
Ese es el número que la persona puede usar en su pregunta al agente.

## Fase 4: dejar visible el recorrido

Los eventos se guardan en la lista `events` de la traza, con un número de
secuencia. Así se puede entender el camino sin inspeccionar el código:

- `source` con `phase: started` indica que se inició una consulta a `rag`,
  `ticket` o `inventory`.
- Su evento final muestra `found`, `timeout`, `not_found` u otro resultado.
- `skipped` indica que no se hizo la consulta; por ejemplo, porque falta un
  identificador.
- `transition` muestra la conexión real entre nodos. Una lectura fallida puede
  aparecer como `ticket → recover → inventory`.
- El último evento `run` puede indicar `success`, `partial`, `recovered` o
  `failed`.

Las nuevas señales reutilizan `events` y no requieren una migración adicional.
Las trazas antiguas siguen pudiéndose leer, aunque solo muestran los eventos
que existían cuando se crearon. El almacenamiento conserva el aislamiento por
usuario.

**Privacidad:** los eventos no registran el JWT, el cuerpo de la respuesta HTTP
ni los mensajes de excepción. Sin embargo, la traza completa sí guarda la
pregunta y la respuesta final; estas pueden mencionar un ID de ticket o incluir
la descripción solicitada. Las trazas expiran a los 30 días. No compartas una
traza con información interna fuera del entorno autorizado.

Si PostgreSQL falla al guardar, se registra una advertencia sin el contenido
de la consulta y se conserva la respuesta o el error original del agente. Una
respuesta del chat, por sí sola, no garantiza que exista una traza.

## Fase 5: probar que pregunta y fuente corresponden

Las pruebas offline usan transporte HTTP simulado o una base de datos temporal.
Eso permite probar respuestas y errores sin alterar los servicios reales; no
significa que el agente use datos simulados al atender preguntas de usuarios.

Las pruebas focalizadas comprobaron:

- que una política sobre incidencias va a RAG, no a un ticket;
- que un ticket concreto llama al endpoint de incidentes;
- que SKU y producto van a inventario;
- que una pregunta mixta respeta el orden, preserva los resultados parciales y
  no llama a RAG si no se pidió conocimiento documental;
- que cero unidades, producto no encontrado y producto ambiguo son resultados
  diferentes;
- respuestas de acceso denegado (`401`/`403`), ausencia (`404`), servicio no
  disponible (`503` o conexión rechazada), respuesta inválida y timeout;
- que una lectura lenta se cancela aproximadamente a los **3 segundos**;
- que la traza registra el orden y resultado, sin el Bearer ni datos completos
  del ticket dentro de `events`.

En una comprobación manual, se consultaron registros existentes desde el
backoffice y Swagger. Se confirmó que la respuesta del agente coincidía con los
valores operativos consultados y que quedaba visible en la traza. La guía para
revisar las fuentes y eventos está en
[README de la API](../../services/api/README.md), bajo «Cómo leer el recorrido
del agente» y «Verificación del agente: offline y en vivo».

## Problemas encontrados y cómo se abordaron

### El listado de inventario podía estar desactualizado

La pantalla normal de productos usa una caché breve. Si el agente la hubiera
usado para contestar, podría haber respondido con una cantidad anterior. Se
añadió una ruta de búsqueda exacta sin caché que usa el cálculo de stock del
propio inventario. La búsqueda por SKU o nombre ya no depende del listado
cacheado.

### El agente necesitaba autenticarse como quien pregunta

Saber que el usuario inició sesión en el chat no bastaba para que los GET
internos se autorizaran. El endpoint protegido entrega el mismo Bearer a la
herramienta solo durante esa consulta. No se crea una contraseña de servicio ni
se reutiliza un token entre usuarios; las pruebas también verifican que el
token no se escriba en los eventos de la traza.

### Un servicio podía fallar mientras otra fuente aún tenía información

Antes del enrutamiento no existían pasos diferenciados para cada fuente. El
grafo ahora tiene una ruta `recover`: informa de la fuente fallida y continúa
con las otras consultas solicitadas. Así no se pierde, por ejemplo, una
respuesta de inventario porque Incident Manager no respondió. Los estados o
cantidades que no se pudieron consultar nunca se sustituyen con una suposición.

### Reiniciar solo el backend no actualizaba el ID visible en pantalla

El número de Ticket ID pertenece al frontend. Se observó que el archivo fuente
del componente tenía el cambio, pero el contenedor `interfaces` aún servía un
bundle antiguo. Reiniciar `backend` no reconstruye ese bundle. Para aplicar
cambios de interfaz se debe actualizar/reiniciar `interfaces` y recargar la
página completamente. No es necesario bajar todo Docker Compose.

## Límites que conviene conocer

- La pregunta sobre un ticket necesita su **ID**; el agente no busca ni lista
  todos los tickets por título.
- La consulta de un producto admite ID, SKU o nombre. Los nombres se buscan
  exactamente; una coincidencia parcial no se trata como segura.
- Las respuestas de inventario reflejan el instante de la lectura; el stock
  puede cambiar justo después.
- Las reglas de enrutamiento conocen patrones concretos de preguntas en
  español. Una formulación ambigua puede pedir una aclaración.
- Las evaluaciones offline no sustituyen una comprobación en el entorno real.
  Esta rama se contrastó también manualmente en backoffice, Swagger y trazas,
  pero cada despliegue puede tener distintas credenciales o disponibilidad.

## Código y pruebas principales

- [Contratos de las herramientas](../../services/api/app/knowledge_base/tool_contracts.py)
- [Lecturas HTTP autenticadas](../../services/api/app/knowledge_base/live_tools.py)
- [Enrutamiento de preguntas](../../services/api/app/knowledge_base/routing.py)
- [Grafo, respuestas y eventos](../../services/api/app/knowledge_base/pipeline.py)
- [Almacenamiento de trazas](../../services/api/app/knowledge_base/traces.py)
- [Búsqueda actual de productos](../../services/api/app/inventory/router.py)
- [Cálculo y búsqueda de stock](../../services/api/app/inventory/queries.py)
- [Pruebas HTTP y de recuperación](../../services/api/tests/pipelines/test_support_tool_http.py)
- [Evaluaciones de enrutamiento y tracing](../../services/api/tests/pipelines/test_langgraph_evals.py)
- [Regresión de la API de inventario](../../services/api/tests/test_inventory_api.py)
- [Tarjeta de incidente con Ticket ID](../../uis/backoffice/talent-pipeline-tracker/components/incidents/IncidentManagerPanel.tsx)

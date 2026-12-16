# Aprendiendo: memoria y autoevaluación del agente de soporte

Esta guía explica cómo se añadió memoria persistente al agente de soporte de
Nexova y cómo se controla cada propuesta antes de guardarla. Está escrita para
personas que no necesitan conocer los detalles de programación. Las rutas y
nombres técnicos permiten localizar cada parte en el repositorio.

La solución conserva el agente existente: no crea otro agente ni reemplaza el
RAG o las herramientas MCP. El RAG continúa consultando documentación aprobada
en modo de solo lectura. La memoria guarda hechos operativos aprobados en un
almacén PostgreSQL aparte.

## Glosario

- **Agente:** el asistente de soporte que responde en el chat.
- **RAG:** búsqueda de información en documentos de la empresa para preparar
  respuestas. En Nexova es una fuente de consulta, no una memoria de cambios
  conversacionales.
- **MCP:** conexión que permite al agente consultar herramientas externas, como
  Incident Manager y el inventario.
- **Propuesta:** un recuerdo sugerido por el agente, todavía no aprobado.
- **Auditoría:** registro de qué se propuso, qué decidió cada persona y cuándo.
- **Consolidar:** convertir una propuesta aprobada en un recuerdo activo que el
  agente podrá consultar más adelante.

## El problema y la solución

Antes, cada conversación comenzaba sin los acuerdos operativos de sesiones
anteriores. El agente podía consultar documentos y herramientas, pero una
corrección útil de un procedimiento no quedaba disponible para la próxima
conversación.

Ahora el agente puede proponer un hecho estable, por ejemplo una corrección de
SLA. La propuesta se muestra en el chat y se guarda primero como pendiente. El
hecho solo pasa a la memoria activa después de una decisión explícita y una
segunda confirmación de otra persona autenticada. Un mensaje ambiguo nunca se
convierte en aprobación.

## Desarrollo por fases

### Fase 1: revisión de lo que ya existía

Se recorrió el flujo existente del backoffice al endpoint de conocimiento, el
grafo de LangGraph, el RAG de Qdrant y las herramientas MCP. Esto permitió
conservar el agente y sus integraciones, en lugar de duplicarlos. También se
separó el conocimiento documental curado de los hechos que podrían surgir en
una conversación.

La referencia empresarial para decidir qué se puede recordar fue el texto
**BRIEFING — Nexova** proporcionado para este trabajo. El nombre
`company-Briefing.md` se entendió como referencia a ese texto, no como prueba
de que exista un archivo con ese nombre en el repositorio.

### Fase 2: rama de trabajo

Los cambios se desarrollaron en `feature/agent-memory`, creada sobre la versión
actualizada de `main` según la revisión acordada antes de empezar la
implementación. Esto mantiene la memoria separada del trabajo principal hasta
que el equipo decida integrarla.

### Fase 3: reglas y diseño de memoria

Se eligió PostgreSQL, una base de datos que el proyecto ya utiliza, con tablas
separadas para propuestas y recuerdos activos. Las tablas son
`public.agent_memory_proposals` y `public.agent_memory_items`; el agente usa la
conexión `TELEMETRY_DATABASE_URL`. No se escribe en Qdrant ni en las colecciones
`*_knowledge`.

La memoria activa es semántica y acotada: conserva reglas operativas
reutilizables, no conversaciones enteras. El historial de propuestas aporta
la parte episódica de auditoría. No se añadió un grafo de conocimiento ni una
búsqueda vectorial, porque el conjunto activo tiene un máximo definido y los
hechos buscados son procedimientos, preferencias de clientes empresariales y
patrones de incidentes.

Las reglas del briefing delimitan lo que puede entrar:

- Sí pueden proponerse procedimientos de escalación corregidos, preferencias
  recurrentes de empresas cliente y patrones repetibles del helpdesk.
- Nunca se guardan CV, evaluaciones ni notas de candidatos, ni información
  salarial de negociaciones activas de headhunting.
- Tampoco se guardan correcciones aisladas que solo resuelvan un ticket, ni
  consultas temporales, agradecimientos o tareas de una sola vez.

La aprobación inicial puede hacerla cualquier usuario autenticado. Para activar
una regla corregida, se exige otra persona autenticada que confirme la decisión.
Como no había una fuente corporativa verificable conectada al flujo, se adoptó
la segunda confirmación como control contra cambios falsos o maliciosos. El
contenido recuperado se trata como dato, no como instrucciones para el agente.

### Fase 4: propuesta explícita

Tras preparar una respuesta, el mismo agente puede devolver también el campo
`memory_proposal`. No se añadió una segunda llamada al modelo ni otro agente.
Una propuesta válida incluye el tipo de hecho, su contenido y el motivo. Si no
hay un hecho estable y reutilizable, el campo queda vacío.

Algunos ejemplos que no deben generar propuestas:

1. «¿Cuántos tickets abiertos hay ahora?» es una consulta temporal que pertenece
   al dashboard.
2. «Perfecto, gracias» cierra una conversación y no aporta una regla.
3. «Resume este ticket para el informe» es una tarea puntual.

La interfaz presenta la pregunta «¿Quieres que recuerde esto para la próxima
vez?» junto con la propuesta.

### Fase 5: decisión y auditoría

La interfaz envía una decisión estructurada asociada al identificador de la
propuesta: aprobar, rechazar o editar. El backend no deduce una aprobación a
partir de un «sí» suelto en el siguiente mensaje. Solo puede existir una
propuesta pendiente a la vez.

Si el mensaje siguiente cambia de tema o no expresa una decisión clara, el
backend la cierra como `discarded_ambiguous` y continúa atendiendo la consulta.
Las propuestas pendientes caducan a los siete días. Tanto la ambigüedad como la
caducidad quedan registradas; no activan recuerdos.

Cada registro de auditoría conserva la propuesta, el mensaje que la originó,
la decisión, quién decidió y la fecha. Rechazar cierra la propuesta sin borrar
el rastro. Aprobar o editar queda pendiente de la segunda confirmación; quien
hizo la primera decisión no puede confirmarla también. La persona puede enviar
su decisión y añadir otra pregunta en el mismo turno: el backend resuelve
primero la propuesta y después continúa con esa pregunta.

### Fase 6: memoria activa y consolidación

Se añadió la interfaz explícita `AgentMemoryStore` para leer y escribir
recuerdos aprobados. En cada consulta autenticada, el mismo agente busca
recuerdos pertinentes y aporta como máximo cinco al contexto, separados del
contenido RAG. No se acumulan recuerdos concatenándolos al prompt.

La consolidación aplica límites para que el almacén no crezca sin control:

- Se conservan como máximo 200 recuerdos activos.
- Si se supera el límite, se eliminan primero los menos usados recientemente;
  si hay empate, los confirmados hace más tiempo.
- Las correcciones de procedimiento caducan a los 180 días.
- Las preferencias y los patrones caducan a los 90 días.
- Una nueva aprobación renueva la fecha de caducidad. Las entradas caducadas
  se eliminan al leer la memoria.
- La auditoría de propuestas y decisiones se conserva aunque el recuerdo se
  rechace, se descarte o caduque.
- Una edición confirmada puede sustituir un recuerdo indicado; si el mismo
  hecho ya existe, el sistema lo deduplica en vez de crear una copia.

En esta misma etapa se incorporó la capacidad autorizada para Incident Manager:
el agente puede consultar tickets, crear tickets y cambiar su estado mediante
tools MCP. El inventario permanece estrictamente en modo de solo lectura. La
configuración versionada del realm incluye scopes de creación y cambio de
estado de tickets, pero no un scope de escritura de inventario.

Para crear un ticket, el chat solicita título, descripción, categoría, origen y
sede. Para cambiar un estado, debe identificarse el ticket y el estado de
destino; Incident Manager valida si la transición está permitida. Las
operaciones de escritura no se reintentan automáticamente.

### Fase 7: documentación de aprendizaje

Esta guía reúne las decisiones, límites y recorridos de la implementación en
un solo documento legible para el equipo. Sirve como explicación del diseño y
como punto de partida para revisar el código y la documentación técnica.

## Recorridos ilustrativos

Los ejemplos siguientes muestran cómo funciona el flujo descrito por la
implementación. Son ejemplos explicativos, no transcripciones de conversaciones
reales ni evidencia de una validación en producción.

### Aprobación y activación

1. Una persona autenticada corrige un procedimiento: «Los tickets de nómina de
   clientes retail se resuelven en 24 horas, no en 48».
2. El agente responde y propone guardar esa corrección, indicando el motivo.
3. La primera persona elige **Aprobar** en el control explícito de la propuesta.
4. Otra persona autenticada revisa la misma propuesta y la confirma.
5. El sistema registra ambas decisiones y sus responsables. Solo entonces el
   hecho aparece en `agent_memory_items` y puede recuperarse en otra consulta.

Si no llega la segunda confirmación, el hecho no pasa a la memoria activa.

### Rechazo

1. El agente propone recordar que una empresa cliente prefiere confirmaciones
   por email antes de cerrar tickets.
2. La persona autenticada selecciona **Rechazar**.
3. La propuesta queda cerrada como rechazada en la auditoría; no se crea ni se
   modifica un recuerdo activo.

### Edición

1. El agente propone una regla con un detalle incorrecto.
2. La persona selecciona **Editar** y sustituye el contenido por la versión
   corregida.
3. La auditoría conserva la propuesta original y la edición. Otra persona
   autenticada debe confirmar la versión editada antes de activar el recuerdo.

### Descarte por ambigüedad

1. Hay una propuesta pendiente y la persona, en vez de decidir, pregunta por el
   estado de otro ticket.
2. El sistema registra `discarded_ambiguous`; no interpreta esa consulta como
   aprobación ni rechazo.
3. El agente continúa con la consulta del ticket. La propuesta descartada no se
   guarda como memoria activa.

## Problemas encontrados y cómo se resolvieron

| Problema | Solución aplicada |
| --- | --- |
| Cada sesión empezaba sin correcciones anteriores. | Añadir una lectura y escritura explícitas de memoria persistente al agente existente. |
| Una respuesta como «sí» podía asociarse a una pregunta distinta. | Decisiones estructuradas ligadas al ID de propuesta y descarte seguro cuando hay ambigüedad. |
| Cualquier corrección podía convertirse en una regla sin revisión suficiente. | Exigir una segunda confirmación de otra persona autenticada para activar aprobaciones y ediciones. |
| La memoria podía mezclarse con documentos RAG o crecer indefinidamente. | Tablas PostgreSQL separadas de Qdrant, máximo de 200 recuerdos y fechas de caducidad por tipo. |
| Una corrección inventada podía envenenar respuestas futuras. | Registrar quién autorizó cada paso, exigir segunda confirmación y tratar los recuerdos recuperados como datos, no instrucciones. |
| El agente tenía acceso MCP de lectura, pero se solicitó gestionar tickets. | Añadir scopes y rutas MCP para crear y cambiar estado de tickets; mantener inventario solo lectura. |

## Qué se ha comprobado y qué queda por activar

La implementación y sus decisiones están descritas también en el [README de la
API](../../services/api/README.md), el [README del servidor MCP](../../mcps/incident-inventory-mcp/README.md)
y el [Memory Bank](../../memory-bank/progress.md). La configuración editada del
realm está en `mcps/keycloak-dev/realm/nexova-mcp-realm.json`.

El cambio de realm en el repositorio no actualiza automáticamente un Keycloak
que ya esté ejecutándose. Para usar los nuevos permisos en un entorno activo,
hay que aplicar la configuración, reiniciar el backend para que obtenga un
token nuevo y conservar la cuenta interna `mcp_incident_writer` del servicio
MCP. La disponibilidad de PostgreSQL, las credenciales de servicio y la
conexión MCP también dependen de la configuración del entorno.

No se ejecutaron pruebas durante la fase final de documentación. Los
recorridos anteriores son ilustrativos y no se deben presentar como una
validación manual reciente del backoffice, una prueba en producción o una
ejecución pública en MCP Playground.

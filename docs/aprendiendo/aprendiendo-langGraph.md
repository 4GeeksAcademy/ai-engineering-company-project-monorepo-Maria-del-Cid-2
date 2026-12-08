# Aprendiendo LangGraph en el agente de Soporte

Este documento acompaña el desarrollo de la rama `feature/langgraph-agent-base`. La idea es explicar el cambio con palabras sencillas, para que se pueda seguir aunque solo se conozcan conceptos básicos de programación.

## ¿Qué problema estamos resolviendo?

Antes, el agente recibía una pregunta y devolvía una respuesta como una caja negra. El proceso RAG ya sabe buscar fragmentos y generar una contestación; no queremos reemplazarlo. LangGraph organiza esos pasos como un flujo visible.

## El grafo y su estado

Un grafo es un conjunto de pasos (nodos) conectados por transiciones. El flujo actual es `START → retrieve_context → generate_response → END`. El estado es una pequeña ficha que viaja entre los pasos: contiene la pregunta, los fragmentos recuperados y la respuesta. No hace falta pasar todo el historial de conversación.

El grafo se compila al cargar `pipeline.py`. Así se detectan errores en la estructura antes de procesar una consulta.

### Qué hace cada paso

- `retrieve_context` llama a la recuperación existente y añade los fragmentos relevantes al estado.
- `generate_response` recibe la pregunta y esos fragmentos, llama a la generación existente y añade la respuesta.
- Las conexiones son directas: primero recuperación, después generación y finalmente termina la corrida. No se pasa el historial completo de conversación.

La API mantiene su contrato público: `POST /api/knowledge/query` recibe una pregunta y devuelve una respuesta. La integración del grafo no cambia ese formato.

## ¿Qué es una traza?

Una traza es el registro de una ejecución concreta. En esta fase guardamos un identificador, la fecha, la pregunta, los fragmentos usados y la respuesta. Esto permite revisar qué información acompañó a una contestación, sin alterar el formato público de la respuesta del agente.

## Dónde se guardan y quién puede consultarlas

Las trazas se guardan en `public.knowledge_graph_traces`, una tabla independiente de `telemetry_events`, usando `TELEMETRY_DATABASE_URL`. Solo usuarios autenticados pueden consultar `/api/knowledge/traces`; cada usuario solo obtiene sus propias trazas. El endpoint acepta `limit` entre 1 y 100.

Cada registro expira a los 30 días. La consulta elimina registros expirados y filtra los caducados, por lo que la limpieza se realiza al consultar trazas; no hay aún un proceso programado de limpieza.

El endpoint de consulta es `GET /api/knowledge/traces`. Requiere autenticación; cada usuario solo consulta sus propios registros y puede pedir entre 1 y 100 trazas (50 por defecto). La traza guarda la pregunta, los fragmentos recuperados, la respuesta y eventos ordenados de la corrida: inicio y resultado de cada nodo, transición seguida y finalización o error. El identificador y la fecha se generan al guardar. No guarda el historial completo de conversación. Si el almacenamiento de trazas no está disponible, la consulta del agente sigue pudiendo devolver su respuesta; el endpoint de trazas informa que el almacenamiento está temporalmente no disponible.

### Pruebas y límites de lo verificado

Las pruebas focalizadas del agente, la evaluación offline y la API de conocimiento pasaron: **17 tests**. La evaluación emplea generación simulada; verifica el flujo y el contexto que se entrega, pero no mide la calidad de un modelo generativo real ni valida una integración viva con servicios externos.

En la suite completa de `services/api` quedó un fallo de concurrencia en el restablecimiento de contraseñas con TinyDB, independiente de este grafo. Por tanto, no debe describirse la suite completa como totalmente verde. La ejecución de la migración contra una base PostgreSQL real y la disponibilidad del almacenamiento de trazas en el despliegue dependen de la configuración del entorno; no se afirman aquí como verificadas.

## Preparación de la tabla

La migración está en `services/api/scripts/migrations/004_create_knowledge_graph_traces.sql`. Se aplica únicamente cuando se ejecuta de forma explícita:

```sh
TELEMETRY_DATABASE_URL=postgresql://... python scripts/run_knowledge_trace_migration.py
```

Configura la URL de una base de datos autorizada antes de ejecutar el comando. La migración no se ejecuta automáticamente al arrancar el backend.

## Archivos principales

- `services/api/app/knowledge_base/pipeline.py`: nodos, estado, compilación e invocación del grafo.
- `services/api/app/knowledge_base/traces.py`: almacenamiento y lectura de trazas.
- `services/api/app/knowledge_base/router.py`: endpoints de consulta y trazas, protegidos por autenticación.
- `services/api/scripts/migrations/004_create_knowledge_graph_traces.sql`: estructura PostgreSQL separada.
- `services/api/scripts/run_knowledge_trace_migration.py`: aplicación explícita de esa migración.

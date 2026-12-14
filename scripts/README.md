# `scripts` folder

This folder contains **helper scripts** for the monorepo: development automation, maintenance utilities, repetitive tasks (setup, lint, migrations, data generation, etc.), and internal tooling.

- **Main purpose**: group support tools that do not belong to a specific app, agent, or pipeline but make the team’s work easier.
- **Recommendation**: document each script (what it does, parameters, requirements, usage examples) and keep them reproducible (and safe) across environments.

> _Spanish version: [README.es.md](./README.es.md)._

## Incident Manager

`seed_incidents.py` carga el histórico oficial de `incidents-nexova.csv` en el
gestor persistente. El script no genera ni sustituye el CSV y debe ejecutarse
con `INCIDENTS_DB_PATH` apuntando a una base aislada cuando se está validando.

## MCP Playground

`new_mcp_test_env.ps1` crea `.env.mcp.test.local` con credenciales aleatorias
locales para la API de prueba. `prepare_mcp_test_api.py` inicializa únicamente
el volumen nombrado del compose MCP de pruebas con un administrador de test, un
ticket y productos ficticios. `provision_mcp_test_accounts.ps1` usa el API
aislado para crear las identidades de lectura/escritura y asignarles los roles
MCP mediante las rutas normales. El API solo se publica en `127.0.0.1:8002`;
no reutiliza `services/data/auth.json` ni la base de inventario del backoffice.

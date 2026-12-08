# `agents/tools` folder

This folder groups **reusable tools** that agents in the monorepo can use (for example: connectors to internal APIs, database wrappers, scraping utilities, validators, service clients, etc.).

- **Main purpose**: avoid duplicated code across agents and standardize how agents interact with company systems.
- **Recommendation**: document each tool you add (what it does, inputs/outputs, permissions/security, limits, and usage examples) and link to it from the agents that use it.

> _Spanish version: [README.es.md](./README.es.md)._

The support agent's authenticated, read-only ticket and inventory tools run
inside the [Nexova API](../../services/api/README.md). Its support tools section
documents their inputs, permissions, timeout, fallback and live verification.

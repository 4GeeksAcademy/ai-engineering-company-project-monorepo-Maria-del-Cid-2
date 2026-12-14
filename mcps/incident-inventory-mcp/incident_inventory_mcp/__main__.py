"""Run the MCP service as a Streamable HTTP server."""

import uvicorn

from .server import create_app


def main() -> None:
    uvicorn.run(create_app(), host="0.0.0.0", port=8080, proxy_headers=False)


if __name__ == "__main__":
    main()

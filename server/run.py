"""Starts the server: python -m server.run"""

import logging
import os

import uvicorn


def run() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.settings")
    from connector.parts import make
    from server.asgi import build
    from server.settings import VALUES

    logging.basicConfig(level=VALUES.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # These print full addresses, which can hold customer emails and one-time codes.
    for name in ("httpx", "httpcore", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)
    uvicorn.run(
        build(make(VALUES)),
        host=VALUES.host,
        port=VALUES.port,
        access_log=False,
        log_config=None,
        server_header=False,
        proxy_headers=True,
        forwarded_allow_ips=VALUES.trusted_proxy,
        timeout_graceful_shutdown=30,
    )


if __name__ == "__main__":
    run()

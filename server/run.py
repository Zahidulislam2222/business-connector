"""Starts the server: python -m server.run"""

import os

import django
import uvicorn


def run() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.settings")
    django.setup()  # the imports below need it
    from connector.parts import make
    from server.asgi import build
    from server.logs import set_up
    from server.settings import VALUES

    set_up(VALUES.log_level)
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

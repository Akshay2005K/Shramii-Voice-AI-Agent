"""Reserve a loopback port for the combined Vite and FastAPI launcher."""

import errno
import socket
import sys

import uvicorn


def serve(preferred: int) -> None:
    # Keep the socket bound through startup so another process cannot take it
    # between a port check and Uvicorn starting.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
        except OSError as exc:
            if exc.errno not in (errno.EADDRINUSE, errno.EACCES) and getattr(
                exc, "winerror", None
            ) not in (10048, 10013):
                raise
            sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        print(f"SHRAMII_PORT={port}", flush=True)
        config = uvicorn.Config("backend.main:app", host="127.0.0.1", port=port)
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    serve(int(sys.argv[1]))

"""A loopback PostgreSQL relay that can discard server replies after authentication."""

import select
import socket
from contextlib import contextmanager
from socketserver import BaseRequestHandler, ThreadingTCPServer
from threading import Event, Thread


@contextmanager
def withholding_postgres_replies(upstream):
    assert upstream.host in ("127.0.0.1", "localhost", "::1")
    withhold = Event()
    discarded = Event()

    class Relay(BaseRequestHandler):
        def handle(self):
            with socket.create_connection((upstream.host, upstream.port or 5432), timeout=5) as database:
                database.settimeout(None)
                try:
                    while True:
                        readable, _, _ = select.select([self.request, database], [], [], 5)
                        if not readable:
                            return
                        for source in readable:
                            data = source.recv(65536)
                            if not data:
                                return
                            if source is database and withhold.is_set():
                                discarded.set()
                            else:
                                (self.request if source is database else database).sendall(data)
                except (ConnectionError, OSError):
                    return

    with ThreadingTCPServer(("127.0.0.1", 0), Relay) as proxy:
        serving = Thread(target=proxy.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        serving.start()
        try:
            yield upstream.set(host="127.0.0.1", port=proxy.server_address[1]), withhold, discarded
        finally:
            proxy.shutdown()
            serving.join()

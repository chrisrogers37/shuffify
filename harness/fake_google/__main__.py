"""Serve the fake Google: ``python -m harness.fake_google --port 8901``.

It listens on 127.0.0.1 only.
"""

import argparse
import sys

from werkzeug.serving import make_server

from .app import create_app

HOST = "127.0.0.1"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Serve the fake Google on 127.0.0.1.")
    parser.add_argument("--port", type=int, default=8901)
    parser.add_argument(
        "--redirect-uri", action="append", default=[], dest="redirect_uris",
        help="an OAuth redirect URI to accept, as registered with a real Google OAuth client (repeatable)",
    )
    args = parser.parse_args(argv)

    server = make_server(HOST, args.port, create_app(redirect_uris=args.redirect_uris), threaded=True)
    print(f"fake Google on http://{HOST}:{args.port}", flush=True)
    server.serve_forever()  # returns on Ctrl-C
    return 0


if __name__ == "__main__":
    sys.exit(main())

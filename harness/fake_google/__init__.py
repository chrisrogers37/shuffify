"""A local fake of Google's OpenID Connect sign-in, for the harness.

    python -m harness.fake_google --port 8901 --redirect-uri http://127.0.0.1:8000/auth/google/callback

scripts/harness.sh starts it, and the app reaches it through GOOGLE_BASE_URL.
See documentation/guides/testing-harness.md.
"""

from .app import create_app, id_token, load_people

__all__ = ["create_app", "id_token", "load_people"]
